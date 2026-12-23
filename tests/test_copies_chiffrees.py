"""Copies d'un profil chiffré (D-168) : export qui garde ses enveloppes, restauration par mot de
passe ou clé de secours, copie vers un autre dossier, diagnostic, ménage des anciennes copies.

Données fictives uniquement ; tout se passe dans des dossiers temporaires, jamais dans data/.
"""

import json
import os
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app import backup, datadir, db, diagnostic, menage, profiles
from app.main import app

PEA = {"name": "PEA fictif", "kind": "pea"}
MOT_DE_PASSE = "cheval agrafe batterie"  # fictif, plus de 12 caractères
NOUVEAU = "correct horse staple"


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("PATRIMOINE_DB", raising=False)
    monkeypatch.setattr(profiles, "DATA_DIR", tmp_path)
    monkeypatch.setattr(profiles, "PASSWORD_SCRYPT", {"n": 2**14, "r": 8, "p": 1})
    monkeypatch.setattr(backup, "backup_copy_dir", lambda: None)
    profiles.reset_sessions()
    yield tmp_path
    profiles.reset_sessions()


@pytest.fixture
def client(data_dir):
    """Navigateur ouvert sur le profil « Marie », qui a un compte fictif."""
    with TestClient(app) as c:
        c.post("/api/profiles", json={"name": "Principal bis"})  # crée Principal, ouvert
        c.post("/api/profiles", json={"name": "Marie"})
        assert c.post("/api/profiles/marie/open", json={}).status_code == 200
        assert c.post("/api/accounts", json=PEA).status_code == 201
        yield c


def chiffrer(client, password=MOT_DE_PASSE) -> str:
    res = client.post("/api/profiles/marie/encrypt", json={"password": password})
    assert res.status_code == 200, res.text
    return res.json()["recovery_key"]


def base(data_dir):
    return data_dir / "profils" / "marie.db"


def restaurer(client, contenu: bytes, nom="Marie copie", secret=None, nouveau=None):
    headers = {"Content-Type": "application/octet-stream"}
    if secret is not None:
        headers["X-Restore-Secret"] = quote(secret)
    if nouveau is not None:
        headers["X-Restore-New-Password"] = quote(nouveau)
    return client.post(f"/api/profiles/restore?name={quote(nom)}", content=contenu, headers=headers)


def comptes_de(client, pid, secret) -> list[str]:
    assert client.post(f"/api/profiles/{pid}/open", json={"code": secret}).status_code == 200
    return [a["name"] for a in client.get("/api/accounts").json()]


# --- Export et restauration --------------------------------------------------------------------


def test_export_chiffre_garde_ses_enveloppes_et_se_restaure(client, data_dir):
    chiffrer(client)
    res = client.get("/api/profiles/marie/export")
    assert res.status_code == 200
    assert res.headers["content-disposition"].endswith('.patrimoine"')
    assert res.content.startswith(profiles.EXPORT_MAGIC)
    assert db.SQLITE_HEADER not in res.content  # rien en clair, ni base ni montant
    assert b"PEA fictif" not in res.content
    restored = restaurer(client, res.content, secret=MOT_DE_PASSE)
    assert restored.status_code == 201, restored.text
    assert restored.json()["encrypted"] is True
    pid = restored.json()["id"]
    assert db.is_encrypted(data_dir / "profils" / f"{pid}.db")
    assert comptes_de(client, pid, MOT_DE_PASSE) == ["PEA fictif"]


def test_restauration_d_un_fichier_chiffre_demande_ce_qui_manque(client):
    cle = chiffrer(client)
    contenu = client.get("/api/profiles/marie/export").content
    sans = restaurer(client, contenu)
    assert sans.status_code == 400 and sans.headers["x-restore"] == "secret"
    faux = restaurer(client, contenu, secret="pas le bon mot de passe")
    assert faux.status_code == 400 and "incorrect" in faux.json()["detail"]
    secours = restaurer(client, contenu, secret=cle.lower())
    assert secours.status_code == 400 and secours.headers["x-restore"] == "new-password"
    court = restaurer(client, contenu, secret=cle, nouveau="court")
    assert court.status_code == 400
    ok = restaurer(client, contenu, secret=cle, nouveau=NOUVEAU)
    assert ok.status_code == 201, ok.text
    pid = ok.json()["id"]
    client.post("/api/profiles/lock")
    assert client.post(f"/api/profiles/{pid}/open", json={"code": MOT_DE_PASSE}).status_code == 400
    assert comptes_de(client, pid, NOUVEAU) == ["PEA fictif"]


def test_mot_de_passe_accentue_transmis_dans_l_en_tete(client):
    accentue = "élan fréquent à l'été"
    chiffrer(client, accentue)
    contenu = client.get("/api/profiles/marie/export").content
    assert restaurer(client, contenu, secret=accentue).status_code == 201


def test_essais_rates_de_restauration_limites(client):
    chiffrer(client)
    contenu = client.get("/api/profiles/marie/export").content
    codes = [restaurer(client, contenu, secret=f"mauvais essai {i}").status_code for i in range(6)]
    assert codes[:4] == [400] * 4 and 429 in codes[4:]


def test_export_chiffre_abime_refuse(client):
    chiffrer(client)
    contenu = client.get("/api/profiles/marie/export").content
    debut = len(profiles.EXPORT_MAGIC)
    abime = contenu[:debut] + (10**6).to_bytes(4, "big") + contenu[debut + 4 :]
    res = restaurer(client, abime, secret=MOT_DE_PASSE)
    assert res.status_code == 400 and "abîmé" in res.json()["detail"]


def test_sauvegarde_chiffree_restauree_avec_les_enveloppes_de_l_ordinateur(client, data_dir):
    """Une copie de sauvegarde n'a pas ses enveloppes : celles de la liste des profils et de
    ses copies quotidiennes sont essayées, y compris d'avant une nouvelle clé de secours."""
    chiffrer(client)
    copie = backup.backup(base(data_dir))
    assert backup.registry_backup() is not None  # copie du jour de profils.json
    res = client.post("/api/profiles/marie/recovery-key", json={"password": MOT_DE_PASSE})
    assert res.status_code == 200  # base rechiffrée : l'ancienne copie a l'ancienne clé
    restored = restaurer(client, copie.read_bytes(), secret=MOT_DE_PASSE)
    assert restored.status_code == 201, restored.text
    # Enveloppes d'avant la nouvelle clé de secours (peut-être fuitée) : copie rechiffrée avec
    # une nouvelle clé, nouvelle clé de secours rendue une fois.
    nouvelle = restored.json()["recovery_key"]
    pid = restored.json()["id"]
    assert profiles.get(pid).encryption["recovery"] != profiles.get("marie").encryption["recovery"]
    assert comptes_de(client, pid, MOT_DE_PASSE) == ["PEA fictif"]
    client.post("/api/profiles/lock")
    res = client.post(
        f"/api/profiles/{pid}/open", json={"recovery_key": nouvelle, "new_code": NOUVEAU}
    )
    assert res.status_code == 200


def test_sauvegarde_chiffree_de_la_cle_actuelle_garde_ses_enveloppes(client, data_dir):
    chiffrer(client)
    copie = backup.backup(base(data_dir))
    restored = restaurer(client, copie.read_bytes(), secret=MOT_DE_PASSE)
    assert restored.status_code == 201 and "recovery_key" not in restored.json()


def test_en_tete_d_export_reduit_aux_enveloppes(client):
    chiffrer(client)
    contenu = client.get("/api/profiles/marie/export").content
    encryption, base_seule = profiles.unpack_export(contenu)
    trafique = profiles.pack_export({**encryption, "intrus": "x" * 1000}, base_seule)
    restored = restaurer(client, trafique, secret=MOT_DE_PASSE)
    assert restored.status_code == 201, restored.text
    enregistre = profiles.get(restored.json()["id"]).encryption
    assert set(enregistre) == {"version", "cipher", "password", "recovery"}


def test_mot_de_passe_qui_ressemble_a_une_cle_de_secours(client):
    ressemble = "ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567"  # fictif : 32 signes base32
    chiffrer(client, ressemble)
    contenu = client.get("/api/profiles/marie/export").content
    assert restaurer(client, contenu, secret=ressemble).status_code == 201


def test_export_chiffre_d_une_version_ancienne_mis_a_jour(client, data_dir):
    chiffrer(client)
    with db.connection(base(data_dir)) as conn:  # base ramenée en version 24 (fictif)
        conn.execute("DROP TABLE split")
        conn.execute("PRAGMA user_version = 24")
    contenu = client.get("/api/profiles/marie/export").content
    restored = restaurer(client, contenu, secret=MOT_DE_PASSE)
    assert restored.status_code == 201, restored.text
    pid = restored.json()["id"]
    assert comptes_de(client, pid, MOT_DE_PASSE) == ["PEA fictif"]
    with db.connection(data_dir / "profils" / f"{pid}.db") as conn:
        assert db.schema_version(conn) == db.SCHEMA_VERSION


def test_copie_chiffree_inconnue_refusee(client):
    """Aucun profil chiffré sur cet ordinateur : rien pour ouvrir une copie chiffrée."""
    res = restaurer(client, b"\x01" * 4096, secret=MOT_DE_PASSE)
    assert res.status_code == 400 and "pas sur cet ordinateur" in res.json()["detail"]


def test_base_en_clair_toujours_restauree_sans_secret(client):
    contenu = client.get("/api/profiles/marie/export").content
    assert contenu.startswith(db.SQLITE_HEADER)
    assert restaurer(client, contenu).status_code == 201


# --- Dossier des données (D-119) ---------------------------------------------------------------


def test_choisir_un_dossier_copie_un_profil_chiffre_tel_quel(client, data_dir, tmp_path_factory):
    chiffrer(client)
    profiles.reset_sessions()
    cible = tmp_path_factory.mktemp("nouveau")
    assert datadir.copy_data(data_dir, cible) > 0
    assert (cible / "profils" / "marie.db").read_bytes() == base(data_dir).read_bytes()


def test_profil_chiffre_avec_ecriture_coupee_pas_copie(client, data_dir, tmp_path_factory):
    chiffrer(client)
    profiles.reset_sessions()
    base(data_dir).with_name("marie.db-journal").write_bytes(b"\x00" * 512)
    cible = tmp_path_factory.mktemp("nouveau")
    with pytest.raises(datadir.DataDirError, match="écriture a été coupée"):
        datadir.copy_data(data_dir, cible)
    assert not (cible / "profils").exists()


def test_version_mise_de_cote_jamais_recopiee(client, data_dir, tmp_path_factory):
    chiffrer(client)
    profiles.reset_sessions()
    (data_dir / "profils" / f".avant-conversion-marie-{'0' * 16}.db").write_bytes(b"vieux")
    cible = tmp_path_factory.mktemp("nouveau")
    datadir.copy_data(data_dir, cible)
    assert not list((cible / "profils").glob(".avant-conversion-*"))


# --- Diagnostic (D-132) -------------------------------------------------------------------------


def test_diagnostic_compte_les_profils_chiffres_sans_les_ouvrir(client, data_dir):
    backup.backup(base(data_dir))  # copie en clair, d'avant le chiffrement
    chiffrer(client)
    profiles.reset_sessions()
    texte = diagnostic.report(None, running=False)
    attendu = "Chiffrement : 1 profil(s) chiffré(s) sur 3, module chargé ; copies à ranger : 1"
    assert attendu in texte
    assert "chiffrée" in texte and "Marie" not in texte and "marie" not in texte


def test_diagnostic_du_profil_chiffre_ouvert(client, data_dir):
    chiffrer(client)
    assert "Profil ouvert : comptes 1 à 9" in diagnostic.report(base(data_dir), running=False)


# --- Ménage des anciennes copies ----------------------------------------------------------------


def copies(client, pid="marie") -> list[dict]:
    res = client.get(f"/api/profiles/{pid}/copies")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def ranger(client, ids, action, pid="marie", code="") -> dict:
    corps = {"ids": ids, "action": action, "code": code}
    res = client.post(f"/api/profiles/{pid}/copies", json=corps)
    assert res.status_code == 200, res.text
    return res.json()


def test_copie_en_clair_rechiffree_avec_la_cle_du_profil(client, data_dir):
    ancienne = backup.backup(base(data_dir))
    chiffrer(client)
    (item,) = copies(client)
    assert item["kind"] == "en-clair" and item["actions"] == ["rechiffrer", "supprimer"]
    assert item["name"] == ancienne.name and str(data_dir) not in str(item)
    assert ranger(client, [item["id"]], "rechiffrer")["done"] == [item["id"]]
    assert db.is_encrypted(ancienne)
    backup.verify(ancienne, key=db.key_for(base(data_dir)))
    assert copies(client) == []


def test_copie_en_clair_sur_l_autre_disque(client, data_dir, tmp_path_factory, monkeypatch):
    autre = tmp_path_factory.mktemp("autre-disque")
    backup.auto_backup(base(data_dir))
    backup.copy_out(autre, env_file=data_dir / "absent.env")
    monkeypatch.setattr(backup, "backup_copy_dir", lambda: autre)
    chiffrer(client)
    items = copies(client)
    assert sorted(i["place"] for i in items) == ["autre-disque", "sauvegardes"]
    ranger(client, [i["id"] for i in items], "rechiffrer")
    (loin,) = autre.glob("marie-auto-*.db")
    assert db.is_encrypted(loin) and copies(client) == []


def test_copie_en_clair_supprimee(client, data_dir):
    ancienne = backup.backup(base(data_dir), label="avant-suppression")
    chiffrer(client)
    (item,) = copies(client)
    result = ranger(client, [item["id"]], "supprimer")
    assert result["done"] == [item["id"]] and result["items"] == []
    assert not ancienne.exists()


def test_copies_d_un_autre_profil_jamais_montrees_ni_touchees(client, data_dir):
    ancienne = backup.backup(base(data_dir))
    chiffrer(client)
    item_id = copies(client)[0]["id"]
    client.post("/api/profiles/principal/open", json={})
    assert copies(client, "principal") == []
    assert client.get("/api/profiles/marie/copies").status_code == 403
    result = ranger(client, [item_id, "../../etc/passwd"], "supprimer", pid="principal")
    assert result["done"] == [] and len(result["errors"]) == 2
    assert ancienne.exists()


def test_copies_d_une_ancienne_cle_apres_une_nouvelle_cle_de_secours(client, data_dir):
    chiffrer(client)
    avant = backup.backup(base(data_dir))
    assert copies(client) == []  # même clé que la base : rien à ranger
    client.post("/api/profiles/marie/recovery-key", json={"password": MOT_DE_PASSE})
    (item,) = copies(client)
    assert item["kind"] == "ancienne-cle" and item["actions"] == ["supprimer"]
    assert ranger(client, [item["id"]], "rechiffrer")["errors"]  # impossible sans l'ancienne clé
    ranger(client, [item["id"]], "supprimer")
    assert not avant.exists()


def test_corbeille_en_clair_proposee_quand_des_profils_sont_chiffres(client, data_dir):
    client.post("/api/profiles", json={"name": "Paul"})
    client.request("DELETE", "/api/profiles/paul", json={"confirm": "Paul"})
    assert copies(client) == []  # aucun profil chiffré : la corbeille reste un filet
    chiffrer(client)
    (item,) = [i for i in copies(client) if i["kind"] == "corbeille"]
    res = client.post(
        "/api/profiles/marie/copies", json={"ids": [item["id"]], "action": "supprimer"}
    )
    assert res.status_code == 400  # à tout l'ordinateur : mot de passe redemandé
    assert list((data_dir / "corbeille").glob("paul-*.db"))
    ranger(client, [item["id"]], "supprimer", code=MOT_DE_PASSE)
    assert not list((data_dir / "corbeille").glob("paul-*.db"))


def test_profil_sans_code_ne_range_pas_ce_qui_est_a_tous(client, data_dir):
    client.post("/api/profiles", json={"name": "Paul"})
    client.request("DELETE", "/api/profiles/paul", json={"confirm": "Paul"})
    chiffrer(client)
    client.post("/api/profiles/principal/open", json={})  # sans code, d'autres profils existent
    assert copies(client, "principal") == []


def vieillir(path, secondes=3600):
    t = path.stat().st_mtime - secondes
    os.utime(path, (t, t))


def test_version_mise_de_cote_proposee_seulement_si_tout_est_en_ordre(client, data_dir):
    chiffrer(client)
    cote = data_dir / "profils" / f".avant-conversion-marie-{'a' * 16}.db"
    cote.write_bytes(b"ancienne version")
    assert copies(client) == []  # trop récente : peut-être une conversion en cours
    vieillir(cote)
    assert [i["kind"] for i in copies(client)] == ["mise-de-cote"]
    client.post("/api/profiles/principal/open", json={})
    assert copies(client, "principal") == []  # version d'un autre profil
    client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE})
    ranger(client, [f"profils/{cote.name}"], "supprimer")
    assert not cote.exists()


def test_version_mise_de_cote_seule_bonne_jamais_proposee(client, data_dir):
    """Coupure pendant une nouvelle clé de secours : la base a la nouvelle clé, la liste les
    anciennes enveloppes. La version mise de côté est la seule lisible : jamais proposée."""
    chiffrer(client)
    cote = data_dir / "profils" / f".avant-conversion-marie-{'b' * 16}.db"
    cote.write_bytes(base(data_dir).read_bytes())
    vieillir(cote)
    autre = data_dir / "autre.db"
    db.convert(base(data_dir), autre, source_key=db.key_for(base(data_dir)), target_key="1" * 64)
    autre.replace(base(data_dir))
    assert copies(client) == []
    base(data_dir).unlink()  # coupure entre les deux remplacements : base absente
    assert copies(client) == []


@pytest.mark.parametrize("nom", ["Marie auto", "Marie avant migration", "Marie avant suppression"])
def test_profil_au_nom_d_une_copie_recoit_un_autre_identifiant(client, data_dir, nom):
    """D-181 : ses copies ne se confondent jamais avec celles de « Marie »."""
    chiffrer(client)
    pid = client.post("/api/profiles", json={"name": nom}).json()["id"]
    assert pid.startswith("marie-") and pid.endswith("-2")
    de_marie = backup.backup_dir() / f"{pid.removesuffix('-2')}-2026-12-01-101010.db"
    de_marie.parent.mkdir(exist_ok=True)
    de_marie.write_bytes(db.SQLITE_HEADER + bytes(100))
    (backup.backup_dir() / f"{pid}-2026-12-01-101010.db").write_bytes(b"copie de l'autre")
    assert [i["name"] for i in copies(client)] == [de_marie.name]
    client.post(f"/api/profiles/{pid}/open", json={})
    client.post(f"/api/profiles/{pid}/encrypt", json={"password": MOT_DE_PASSE})
    assert de_marie.name not in [i["name"] for i in copies(client, pid)]


def test_copie_au_nom_ambigu_laissee_en_place(client, data_dir):
    """Deux profils d'avant D-181 aux noms qui se confondent : aucun ne range cette copie."""
    client.post("/api/profiles", json={"name": "Autre"})
    liste = json.loads((data_dir / "profils.json").read_text(encoding="utf-8"))
    autre = next(p for p in liste["profiles"] if p["id"] == "autre")
    autre.update(id="marie-auto", file="profils/marie-auto.db")
    (data_dir / "profils" / "autre.db").rename(data_dir / "profils" / "marie-auto.db")
    (data_dir / "profils.json").write_text(json.dumps(liste), encoding="utf-8")
    copie = backup.backup_dir() / "marie-auto-2026-12-01-101010.db"
    copie.parent.mkdir(exist_ok=True)
    copie.write_bytes(db.SQLITE_HEADER + bytes(100))
    chiffrer(client)
    assert copies(client) == []
    client.post("/api/profiles/marie-auto/open", json={})
    client.post("/api/profiles/marie-auto/encrypt", json={"password": MOT_DE_PASSE})
    assert copies(client, "marie-auto") == []


def test_identifiant_refuse_dans_les_deux_sens():
    assert profiles._unique_id("marie", {"marie-auto"}) == "marie-2"
    assert profiles._unique_id("marie-auto", {"marie"}) == "marie-auto-2"
    assert profiles._unique_id("paul", {"marie-auto"}) == "paul"


def test_demo_ne_reprend_pas_les_copies_d_un_vrai_profil(client, data_dir):
    """Un vrai profil à l'identifiant de la démo, supprimé : la rotation des copies de la démo
    ne touche pas les siennes."""
    dossier = backup.backup_dir()
    dossier.mkdir(exist_ok=True)
    (dossier / f"{profiles.DEMO_ID}-auto-2026-12-01-101010.db").write_bytes(b"copie fictive")
    assert profiles.create_demo().id == f"{profiles.DEMO_ID}-2"


def test_dossier_de_copie_en_erreur_n_empeche_pas_d_ajouter_un_profil(client, monkeypatch):
    class EnErreur:
        def is_dir(self):
            raise OSError("disque de copie en erreur")

    monkeypatch.setattr(backup, "backup_copy_dir", EnErreur)
    assert client.post("/api/profiles", json={"name": "Paul"}).status_code == 201


def test_identifiant_d_un_profil_supprime_jamais_repris(client, data_dir):
    """Ses copies restent dans sauvegardes/ et la corbeille : un nouveau « Marie » ne les a pas."""
    client.post("/api/profiles/principal/open", json={})
    client.request("DELETE", "/api/profiles/marie", json={"confirm": "Marie"})
    assert client.post("/api/profiles", json={"name": "Marie"}).json()["id"] == "marie-2"
    chez_elle = backup.backup_dir() / "marie-auto-2026-12-01-101010.db"
    chez_elle.write_bytes(db.SQLITE_HEADER + bytes(100))
    client.post("/api/profiles/marie-2/open", json={})
    client.post("/api/profiles/marie-2/encrypt", json={"password": MOT_DE_PASSE})
    assert not [i for i in copies(client, "marie-2") if i["place"] == "sauvegardes"]


def test_ancien_dossier_data_supprime_sauf_la_demo(client, data_dir, tmp_path_factory, monkeypatch):
    ancien = tmp_path_factory.mktemp("code") / "data"
    (ancien / "profils").mkdir(parents=True)
    (ancien / "sauvegardes").mkdir()
    for rel in ("profils.json", "profils/marie.db"):
        (ancien / rel).write_bytes(b"copie en clair fictive")
        vieillir(ancien / rel)  # plus ancienne que la copie du dossier actuel
    (ancien / "profils" / "jamais-recopie.db").write_bytes(b"fictif")
    (data_dir / "sauvegardes").mkdir(exist_ok=True)
    for contenu, dossier in ((b"meme", data_dir), (b"autre", None)):
        (ancien / "sauvegardes" / f"x-{contenu.decode()}.db").write_bytes(b"meme")
        if dossier is not None:
            (dossier / "sauvegardes" / f"x-{contenu.decode()}.db").write_bytes(contenu)
    (ancien / "demo.db").write_bytes(b"demo fictive")
    (ancien / "notes.txt").write_text("fichier du développeur", encoding="utf-8")
    monkeypatch.setattr(datadir, "LEGACY_DIR", ancien)
    chiffrer(client)
    # Copie faite avant D-181 : rien ne prouve que les bases ont été recopiées, elles restent.
    (sans_preuve,) = copies(client)
    assert sans_preuve["files"] == 1 and sans_preuve["kept"] == 4
    empreintes = {r: datadir.sha256(ancien / r) for r in ("profils.json", "profils/marie.db")}
    (data_dir / datadir.COPIED_NAME).write_text(json.dumps({"files": empreintes}), encoding="utf-8")
    (item,) = copies(client)
    assert item["kind"] == "ancien-dossier" and item["files"] == 3 and item["kept"] == 2
    assert item["name"] == "data"
    journal = ancien / "profils" / "marie.db-wal"
    journal.write_bytes(b"ecritures en attente")  # l'ancienne base a servi depuis la copie
    assert copies(client)[0]["files"] == 2
    journal.unlink()
    ranger(client, ["ancien-dossier"], "supprimer", code=MOT_DE_PASSE)
    restants = sorted(p.relative_to(ancien).as_posix() for p in ancien.rglob("*") if p.is_file())
    assert restants == [
        "demo.db",
        "notes.txt",
        "profils/jamais-recopie.db",
        "sauvegardes/x-autre.db",
    ]


def test_rappel_time_machine_sur_mac(client):
    assert menage.reminders("darwin") == []
    chiffrer(client)
    assert [r["id"] for r in menage.reminders("darwin")] == ["time-machine"]
    assert menage.reminders("win32") == []


def test_commande_du_terminal_liste_sans_rien_supprimer(client, data_dir, capsys):
    ancienne = backup.backup(base(data_dir))
    chiffrer(client)
    menage.main()
    assert "en-clair" in capsys.readouterr().out
    assert ancienne.exists()
