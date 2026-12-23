"""Traces en clair d'un profil chiffré (D-183) : anciennes sauvegardes, droits des fichiers,
réglages de la page et colonnes d'import rangés dans la base, champs que le navigateur ne
retient pas. Données fictives, dossiers temporaires.
"""

import re
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import backup, datadir, db, import_maps, menage, preferences, private, profiles, settings
from app.main import app

MOT_DE_PASSE = "cheval agrafe batterie"  # fictif
WEB = Path(__file__).parent.parent / "web"
posix = pytest.mark.skipif(sys.platform == "win32", reason="droits Unix")


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Page ouverte sur « Marie », qui a un compte fictif ; « Principal » existe à côté."""
    monkeypatch.delenv("PATRIMOINE_DB", raising=False)
    monkeypatch.delenv("BACKUP_COPY_DIR", raising=False)
    monkeypatch.setattr(profiles, "DATA_DIR", tmp_path / "donnees")
    monkeypatch.setattr(profiles, "PASSWORD_SCRYPT", {"n": 2**14, "r": 8, "p": 1})
    monkeypatch.setattr(backup, "ENV_FILE", tmp_path / "absent.env")
    (tmp_path / "donnees").mkdir()
    profiles.reset_sessions()
    with TestClient(app) as c:
        c.post("/api/profiles", json={"name": "Principal bis"})
        c.post("/api/profiles", json={"name": "Marie"})
        c.post("/api/profiles/marie/open", json={})
        assert c.post("/api/accounts", json={"name": "PEA fictif", "kind": "pea"}).is_success
        yield c
    profiles.reset_sessions()


def chiffrer(client):
    assert client.post("/api/profiles/marie/encrypt", json={"password": MOT_DE_PASSE}).is_success


def marie() -> Path:
    return profiles.DATA_DIR / "profils" / "marie.db"


def rappels(client) -> list[dict]:
    reponse = client.get("/api/profiles/marie/copies").json()["reminders"]
    return [r for r in reponse if r["id"].startswith("dossier-")]


# --- Sauvegardes ------------------------------------------------------------------------------


def test_copie_en_clair_jamais_recopiee_apres_le_chiffrement(client, tmp_path):
    ailleurs = tmp_path / "autre-disque"
    principal = profiles.DATA_DIR / profiles.LEGACY_FILE
    backup.auto_backup(marie())
    backup.auto_backup(principal)
    chiffrer(client)
    (chiffree,) = [
        backup.backup(marie(), label="auto", now=backup.datetime(2030, 1, 1)),
    ]
    settings.save({"backup_copy_dir": str(ailleurs)})
    messages = backup.daily([])
    assert sorted(p.name for p in ailleurs.glob("marie-*")) == [chiffree.name]
    assert list(ailleurs.glob("patrimoine-auto-*.db"))  # profil en clair : copié comme avant
    assert any("1 ancienne(s) sauvegarde(s) en clair" in m for m in messages)
    # Profil supprimé ensuite : absent de la liste, ses copies en clair ne repartent pas.
    client.post("/api/profiles/principal/open", json={})
    corps = {"confirm": "Marie", "code": MOT_DE_PASSE}
    assert client.request("DELETE", "/api/profiles/marie", json=corps).is_success
    backup.daily([])
    assert sorted(p.name for p in ailleurs.glob("marie-*")) == [chiffree.name]


def test_dossier_retenu_meme_si_la_copie_s_arrete(client, tmp_path):
    ailleurs = tmp_path / "autre-disque"
    backup.auto_backup(marie())
    (backup.backup_dir() / "patrimoine-auto-2030-01-01-000000.db").write_bytes(b"abime")
    with pytest.raises(backup.BackupError):
        backup.copy_out(ailleurs)
    assert settings.known_copy_dirs() == [str(ailleurs)]


def test_ancien_dossier_de_copie_encore_verifie(client, tmp_path):
    ancien, nouveau = tmp_path / "ancien-disque", tmp_path / "nouveau-disque"
    ancien.mkdir()
    nouveau.mkdir()
    backup.auto_backup(marie())
    client.put("/api/settings", json={"backup_copy_dir": str(ancien)})
    client.put("/api/settings", json={"backup_copy_dir": str(nouveau)})
    chiffrer(client)
    items = client.get("/api/profiles/marie/copies").json()["items"]
    assert sorted(i["place"] for i in items) == ["autre-disque", "autre-disque", "sauvegardes"]
    assert len({i["id"] for i in items}) == 3  # même nom de fichier, identifiants distincts
    assert str(tmp_path) not in str(items)
    corps = {"ids": [i["id"] for i in items], "action": "rechiffrer"}
    assert len(client.post("/api/profiles/marie/copies", json=corps).json()["done"]) == 3
    assert all(db.is_encrypted(p) for d in (ancien, nouveau) for p in d.glob("marie-*.db"))


def test_dossier_debranche_signale_puis_oublie(client, tmp_path):
    ancien, actuel = tmp_path / "ancien-disque", tmp_path / "disque-actuel"
    for dossier in (ancien, actuel):
        dossier.mkdir()
        assert client.put("/api/settings", json={"backup_copy_dir": str(dossier)}).is_success
        for fichier in dossier.iterdir():
            fichier.unlink()
        dossier.rmdir()
    assert rappels(client) == []  # profil en clair : rien à protéger
    chiffrer(client)
    actuel_, ancien_ = rappels(client)
    assert str(actuel) in actuel_["text"] and actuel_["forget"] is False
    assert str(ancien) in ancien_["text"] and ancien_["forget"] is True
    oublier = "/api/profiles/marie/copies/forget"
    assert client.post(oublier, json={"id": actuel_["id"]}).status_code == 400
    assert client.post(oublier, json={"id": ancien_["id"]}).is_success
    assert [r["id"] for r in rappels(client)] == [actuel_["id"]]
    client.post("/api/profiles/principal/open", json={})
    assert client.post(oublier, json={"id": actuel_["id"]}).status_code == 403
    chez_lui = "/api/profiles/principal/copies/forget"  # en clair : ne décide pas pour Marie
    assert client.post(chez_lui, json={"id": actuel_["id"]}).status_code == 403


def test_dossier_de_copie_refuse_signale(client, tmp_path):
    settings.save({"backup_copy_dir": str(profiles.DATA_DIR / "dedans")})  # dossier des données
    chiffrer(client)
    (rappel,) = rappels(client)
    assert "non vérifié" in rappel["text"]


# --- Droits des fichiers ----------------------------------------------------------------------


def droits(path: Path) -> int:
    return path.stat().st_mode & 0o777


@posix
def test_fichiers_neufs_reserves_au_compte(client, tmp_path):
    chiffrer(client)
    copie = backup.backup(marie())
    liste = backup.registry_backup()
    clair = tmp_path / "clair.db"
    db.convert(marie(), clair, source_key=db.key_for(marie()), target_key=None)
    principal = profiles.DATA_DIR / profiles.LEGACY_FILE
    for path in (marie(), principal, copie, liste, clair, backup.backup(principal)):
        assert droits(path) == 0o600, path.name


@posix
def test_copie_vers_un_autre_dossier_reservee(client, tmp_path):
    (profiles.DATA_DIR / profiles.LEGACY_FILE).chmod(0o644)
    cible = tmp_path / "choisi"
    cible.mkdir()
    datadir.copy_data(profiles.DATA_DIR, cible)
    fichiers = [p for p in cible.rglob("*") if p.is_file()]
    assert fichiers and all(droits(p) == 0o600 for p in fichiers)


@posix
def test_dossier_choisi_deja_ouvert_aux_autres_resserre(client, monkeypatch):
    dossier = profiles.DATA_DIR
    for path in (dossier / "profils", dossier):
        path.chmod(0o755)
    (dossier / "patrimoine.db").chmod(0o644)
    (dossier / "a-moi.txt").write_text("fichier du propriétaire", encoding="utf-8")
    (dossier / "a-moi.txt").chmod(0o644)
    assert datadir.protect(dossier) == []
    assert droits(dossier / "profils") == 0o700 and droits(dossier / "patrimoine.db") == 0o600
    assert droits(dossier) == 0o755 and droits(dossier / "a-moi.txt") == 0o644
    # Disque qui ne connaît pas ces droits (exFAT) : signalé, jamais bloquant.
    (dossier / "patrimoine.db").chmod(0o644)
    monkeypatch.setattr(Path, "chmod", lambda *a, **k: None)
    (message,) = datadir.protect(dossier)
    assert "peuvent lire" in message


@posix
def test_copie_resserre_un_fichier_deja_la(tmp_path):
    source, cible = tmp_path / "a", tmp_path / "b"
    source.write_bytes(b"neuf")
    cible.write_bytes(b"ancien")
    cible.chmod(0o644)
    private.copy(source, cible)
    assert cible.read_bytes() == b"neuf" and droits(cible) == 0o600


# --- Réglages de la page ----------------------------------------------------------------------


def test_reglages_de_la_page_dans_la_base_du_profil(client):
    projection = {"projection": {"monthly": "123456", "target": "654321"}}
    assert client.get("/api/preferences").json()["values"] == {}
    assert client.put("/api/preferences", json={"values": projection}).status_code == 204
    chiffrer(client)
    assert client.get("/api/preferences").json()["values"] == projection
    for path in profiles.DATA_DIR.rglob("*"):  # nulle part en clair
        if path.is_file():
            assert b"654321" not in path.read_bytes(), path.name
    client.post("/api/profiles/principal/open", json={})
    assert client.get("/api/preferences").json()["values"] == {}  # propres à chaque profil


def test_reglage_inconnu_ou_trop_long_refuse(client):
    for valeurs in ({"inconnu": {}}, {"tri": {"a": "x" * preferences.MAX_VALUE}}, {"tri": "texte"}):
        assert client.put("/api/preferences", json={"values": valeurs}).status_code == 422
    # Le nom des colonnes d'import retenues n'est pas un réglage de la page.
    refus = client.put("/api/preferences", json={"values": {import_maps.SECTION: {}}})
    assert refus.status_code == 422


def test_reglages_lus_meme_si_la_reprise_echoue(client, monkeypatch):
    def refus():
        raise PermissionError("reglages.json en lecture seule")

    monkeypatch.setattr(import_maps, "adopt_shared", refus)
    assert client.get("/api/preferences").json()["adopt"] is True


def test_base_forcee_laisse_les_reglages_du_navigateur(db_file):
    """Ils appartiennent aux vrais profils : la démo ne les reprend ni ne les retire."""
    with TestClient(app) as c:
        assert c.get("/api/preferences").json()["adopt"] is False


def test_reglage_abime_ignore(client):
    with db.connection(marie()) as conn:
        conn.execute("INSERT INTO preference VALUES ('tri', 'pas du JSON'), ('cible', '[1]')")
    assert client.get("/api/preferences").json()["values"] == {}


def test_noms_des_reglages_connus_du_serveur():
    """Un réglage ajouté dans la page sans l'être dans PAGE_KEYS ne serait pas retenu."""
    page = "".join(p.read_text(encoding="utf-8") for p in [WEB / "app.js", *WEB.glob("app/*.js")])
    noms = set(re.findall(r"(?:loadPref|savePref)\((\w+)", page)) - {"key"}
    valeurs = dict(re.findall(r'const (\w+_KEY) = "([^"]+)"', page))
    assert {valeurs[nom] for nom in noms} == set(preferences.PAGE_KEYS)
    assert "localStorage" not in page


# --- Colonnes d'import retenues ---------------------------------------------------------------


def _entree(nom: str) -> dict:
    return {"name": nom, "mapping": {"date": 0}}


def test_colonnes_communes_reprises_par_leur_profil(client):
    settings.write_section(
        import_maps.SECTION, {"jour|a": _entree("PEA fictif"), "jour|b": _entree("CTO de Paul")}
    )
    client.get("/api/preferences")
    (reprise,) = client.get("/api/import/mappings").json()
    assert reprise["name"] == "PEA fictif"
    # Celle d'un autre compte n'est pas montrée ici, et attend son profil.
    assert list(settings.read_file()[import_maps.SECTION]) == ["jour|b"]
    client.post("/api/profiles/principal/open", json={})
    client.get("/api/preferences")
    assert client.get("/api/import/mappings").json() == []
    assert list(settings.read_file()[import_maps.SECTION]) == ["jour|b"]  # un profil manque
    client.post("/api/profiles/principal-bis/open", json={})
    client.get("/api/preferences")
    # Tous les profils sont passés : plus personne ne réclamera le reste, effacé.
    assert settings.read_file()[import_maps.SECTION] == {}


def test_colonnes_communes_reprises_en_entier_par_le_seul_profil(db_file, monkeypatch):
    monkeypatch.delenv("PATRIMOINE_DB")
    settings.write_section(import_maps.SECTION, {"jour|b": _entree("Compte renommé")})
    with TestClient(app) as c:
        c.get("/api/preferences")
        assert [m["name"] for m in c.get("/api/import/mappings").json()] == ["Compte renommé"]
    assert settings.read_file()[import_maps.SECTION] == {}


def test_base_forcee_ne_prend_pas_les_colonnes_communes(db_file):
    settings.write_section(import_maps.SECTION, {"jour|b": _entree("PEA fictif")})
    with TestClient(app) as c:
        c.get("/api/preferences")
        assert c.get("/api/import/mappings").json() == []
    assert settings.read_file()[import_maps.SECTION]


# --- Champs que le navigateur ne retient pas --------------------------------------------------


def test_champs_sans_historique_du_navigateur():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert [f for f in re.findall(r"<form\b[^>]*>", html) if 'autocomplete="off"' not in f] == []
    hors_formulaire = re.sub(r"<form\b.*?</form>", "", html, flags=re.S)
    for champ in re.findall(r"<(?:input|textarea)\b[^>]*>", hors_formulaire):
        if not re.search(r'type="(?:checkbox|radio|file|range|date)"|readonly', champ):
            assert "autocomplete=" in champ, champ
    for path in [*WEB.glob("*.js"), *WEB.glob("app/*.js")]:
        lignes = path.read_text(encoding="utf-8").splitlines()
        for i, ligne in enumerate(lignes):
            if 'createElement("input")' in ligne:
                suite = "\n".join(lignes[i : i + 3])
                assert re.search(r'autocomplete|type = "checkbox"', suite), f"{path.name}:{i + 1}"


# --- Migration --------------------------------------------------------------------------------


def test_migration_v27_garde_les_donnees(tmp_path):
    path = tmp_path / "ancienne.db"
    db.init_db(path)
    conn = sqlite3.connect(path)
    conn.executescript(
        "DROP TABLE preference;"
        "INSERT INTO account (id, name, kind) VALUES (1, 'PEA fictif', 'pea');"
        "PRAGMA user_version = 26;"
    )
    conn.close()
    assert db.migrate(path) == (26, db.SCHEMA_VERSION)
    with db.connection(path) as conn:
        assert conn.execute("SELECT name FROM account").fetchone()[0] == "PEA fictif"
        preferences.put(conn, "tri", {"a": "é"})
        assert preferences.get(conn, "tri") == {"a": "é"}


def test_menage_sans_profil_chiffre_ne_rappelle_rien(client):
    assert menage.reminders(platform="linux") == []
