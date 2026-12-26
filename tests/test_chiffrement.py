"""Profils chiffrés par SQLCipher (D-166) : clé de données enveloppée par le mot de passe et par
une clé de secours, déverrouillage, verrouillage qui oublie la clé, mise à jour au déverrouillage.

Données fictives uniquement ; tout se passe dans un dossier temporaire, jamais dans data/.
"""

import hashlib
import json
import sqlite3
import unicodedata
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import backup, db, migrate, profiles
from app.main import app

PEA = {"name": "PEA fictif", "kind": "pea"}
MOT_DE_PASSE = "cheval agrafe batterie"  # fictif, plus de 12 caractères
AUTRE = "correct horse staple"


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Dossier des données jetable, profils actifs ; scrypt allégé pour que les tests restent
    rapides (le vrai réglage est vérifié à part)."""
    monkeypatch.delenv("PATRIMOINE_DB", raising=False)
    monkeypatch.setattr(profiles, "DATA_DIR", tmp_path)
    monkeypatch.setattr(profiles, "PASSWORD_SCRYPT", {"n": 2**14, "r": 8, "p": 1})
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


def comptes(client) -> list[str]:
    return [a["name"] for a in client.get("/api/accounts").json()]


def base(data_dir):
    return data_dir / "profils" / "marie.db"


# --- Enveloppes et clé de secours (fonctions pures) -------------------------------------------


def test_enveloppe_rend_la_cle_avec_le_bon_secret_seulement():
    cle = bytes(range(32))
    params = {"n": 2**14, "r": 8, "p": 1}
    env = profiles._wrap(cle, b"secret fictif", params)
    assert profiles._unwrap(env, b"secret fictif") == cle
    assert profiles._unwrap(env, b"autre secret") is None
    assert cle.hex() not in json.dumps(env)
    # Deux enveloppes du même secret : sels différents, masques jamais réutilisés.
    assert profiles._wrap(cle, b"secret fictif", params)["key"] != env["key"]


@pytest.mark.parametrize(
    "change",
    [
        {"tag": "00" * 32},
        {"key": "00" * 32},
        {"n": 2**30},  # coût démesuré écrit à la main : refusé sans lancer scrypt
        {"kdf": "md5"},
        {"salt": "pas de l'hexadécimal"},
    ],
)
def test_enveloppe_modifiee_refusee(change):
    env = profiles._wrap(bytes(32), b"secret", {"n": 2**14, "r": 8, "p": 1})
    assert profiles._unwrap({**env, **change}, b"secret") is None


def test_cle_de_secours_lisible_et_tolerante():
    brut = bytes(range(20))
    texte = profiles.format_recovery_key(brut)
    groupes = texte.split("-")
    assert len(groupes) == 8 and all(len(g) == 4 for g in groupes)
    assert profiles._recovery_secret(texte) == brut
    assert profiles._recovery_secret(texte.lower().replace("-", " ")) == brut
    tapee = texte.replace("O", "0").replace("I", "1")  # 0 et 1 tapés pour O et I
    assert profiles._recovery_secret(tapee) == brut
    assert profiles._recovery_secret("ABCD-EFGH") is None
    assert profiles._recovery_secret("8" * 32) is None  # hors de l'alphabet


def test_reglage_scrypt_du_mot_de_passe_suit_l_owasp():
    assert profiles.PASSWORD_SCRYPT == {"n": 2**17, "r": 8, "p": 1}
    assert profiles.RECOVERY_SCRYPT == {"n": 2**14, "r": 8, "p": 1}
    assert profiles.PASSWORD_MIN == 12


# --- Chiffrer, verrouiller, déverrouiller ----------------------------------------------------


def test_chiffrer_rend_la_base_illisible_hors_de_l_app(client, data_dir):
    recovery = chiffrer(client)
    assert len(recovery.split("-")) == 8
    with base(data_dir).open("rb") as f:
        assert f.read(16) != db.SQLITE_HEADER
    with pytest.raises(sqlite3.DatabaseError):  # n'importe quel outil SQLite : illisible
        sqlite3.connect(base(data_dir)).execute("SELECT * FROM account").fetchall()
    assert comptes(client) == ["PEA fictif"]  # dans l'app, rien ne change
    marie = client.get("/api/profiles").json()["current"]
    assert marie["encrypted"] is True and marie["has_code"] is True
    registre = (data_dir / "profils.json").read_text(encoding="utf-8")
    entree = next(p for p in json.loads(registre)["profiles"] if p["id"] == "marie")
    assert entree["code"] is None
    assert set(entree["encryption"]) == {"version", "cipher", "password", "recovery"}
    assert MOT_DE_PASSE not in registre and recovery not in registre
    assert db.key_for(base(data_dir)) not in registre


def test_verrouiller_oublie_la_cle_puis_mot_de_passe(client, data_dir):
    chiffrer(client)
    assert db.key_for(base(data_dir)) is not None
    client.post("/api/profiles/lock")
    assert db.key_for(base(data_dir)) is None
    with pytest.raises(db.DatabaseLocked):
        db.connect(base(data_dir))
    assert client.post("/api/profiles/marie/open", json={}).status_code == 400
    faux = client.post("/api/profiles/marie/open", json={"code": "mauvais mot de passe"})
    assert faux.status_code == 400
    assert client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE}).status_code == 200
    assert comptes(client) == ["PEA fictif"]


def test_essais_rates_bloquent_aussi_un_profil_chiffre(client):
    chiffrer(client)
    client.post("/api/profiles/lock")
    for _ in range(profiles.MAX_FAILURES - 1):
        assert client.post("/api/profiles/marie/open", json={"code": "x" * 12}).status_code == 400
    res = client.post("/api/profiles/marie/open", json={"code": "x" * 12})
    assert res.status_code == 400 and res.json()["detail"] == "Mot de passe incorrect."
    bloque = client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE})
    assert bloque.status_code == 429


def test_inactivite_efface_la_cle_de_la_memoire(client, data_dir, monkeypatch):
    chiffrer(client)
    plus_tard = profiles._now() + profiles.idle_limit() + timedelta(seconds=1)
    monkeypatch.setattr(profiles, "_now", lambda: plus_tard)
    profiles._sweep()  # ce que fait le balayage toutes les 30 s, même sans requête
    assert db.key_for(base(data_dir)) is None
    assert client.get("/api/accounts").status_code == 401


def test_mot_de_passe_trop_court_ou_profil_demo(client):
    res = client.post("/api/profiles/marie/encrypt", json={"password": "court"})
    assert res.status_code == 400 and "12" in res.json()["detail"]
    client.post("/api/profiles/demo")
    demo = client.post(f"/api/profiles/{profiles.DEMO_ID}/open", json={})
    assert demo.status_code == 200
    res = client.post(f"/api/profiles/{profiles.DEMO_ID}/encrypt", json={"password": AUTRE})
    assert res.status_code == 400 and "Démo" in res.json()["detail"]


def test_seul_le_profil_ouvert_se_chiffre(client):
    res = client.post("/api/profiles/principal/encrypt", json={"password": MOT_DE_PASSE})
    assert res.status_code == 403


def test_chaque_changement_de_protection_ferme_les_autres_sessions(client):
    """D-180 : chiffrer, changer le mot de passe, refaire la clé de secours, récupérer le profil
    ou ne plus le chiffrer ferme les sessions ouvertes ailleurs, jamais celle qui le demande."""
    nouveau = "un autre mot de passe fictif"

    def ferme(action, ouvrir="") -> dict:
        ailleurs = profiles.open_session("marie", ouvrir)
        assert profiles.session_profile(ailleurs)
        res = action()
        assert res.status_code == 200, res.text
        assert profiles.session_profile(ailleurs) is None
        assert comptes(client) == [PEA["name"]]
        return res.json()

    url = "/api/profiles/marie"
    ferme(lambda: client.post(f"{url}/encrypt", json={"password": MOT_DE_PASSE}))
    ferme(
        lambda: client.put(f"{url}/code", json={"current": MOT_DE_PASSE, "new": nouveau}),
        MOT_DE_PASSE,
    )
    secours = ferme(
        lambda: client.post(f"{url}/recovery-key", json={"password": nouveau}), nouveau
    )["recovery_key"]
    ferme(
        lambda: client.post(
            f"{url}/open", json={"recovery_key": secours, "new_code": MOT_DE_PASSE}
        ),
        nouveau,
    )
    ferme(lambda: client.post(f"{url}/decrypt", json={"password": MOT_DE_PASSE}), MOT_DE_PASSE)


def test_cle_de_secours_refaite_pendant_une_ouverture(client, monkeypatch):
    """Session créée juste avant le changement, clé rangée juste après : l'ancienne clé ne
    remplace pas la nouvelle, la page déjà ouverte lit toujours sa base (D-180)."""
    chiffrer(client)
    ranger_cle = profiles._unlock

    def tardif(profile, key):
        monkeypatch.setattr(profiles, "_unlock", ranger_cle)
        res = client.post("/api/profiles/marie/recovery-key", json={"password": MOT_DE_PASSE})
        assert res.status_code == 200
        ranger_cle(profile, key)

    monkeypatch.setattr(profiles, "_unlock", tardif)
    with pytest.raises(profiles.ProfileError, match="entre-temps"):
        profiles.open_session("marie", MOT_DE_PASSE)
    assert comptes(client) == [PEA["name"]]


def test_code_actuel_demande_avant_de_chiffrer(client):
    client.put("/api/profiles/marie/code", json={"new": "1234"})
    res = client.post("/api/profiles/marie/encrypt", json={"password": MOT_DE_PASSE})
    assert res.status_code == 400
    res = client.post(
        "/api/profiles/marie/encrypt", json={"password": MOT_DE_PASSE, "current": "1234"}
    )
    assert res.status_code == 200


def test_mot_de_passe_avec_accent_tape_sous_mac_ou_windows(client):
    compose = "café crème au lait"
    chiffrer(client, unicodedata.normalize("NFC", compose))
    client.post("/api/profiles/lock")
    decompose = unicodedata.normalize("NFD", compose)
    assert client.post("/api/profiles/marie/open", json={"code": decompose}).status_code == 200


# --- Changer de mot de passe, clé de secours, déchiffrer ---------------------------------------


def test_changer_de_mot_de_passe_ne_rechiffre_pas_la_base(client, data_dir):
    chiffrer(client)
    avant = hashlib.sha256(base(data_dir).read_bytes()).hexdigest()
    res = client.put("/api/profiles/marie/code", json={"current": MOT_DE_PASSE, "new": AUTRE})
    assert res.status_code == 200
    assert hashlib.sha256(base(data_dir).read_bytes()).hexdigest() == avant
    trop_court = client.put("/api/profiles/marie/code", json={"current": AUTRE, "new": "1234"})
    assert trop_court.status_code == 400
    sans = client.put("/api/profiles/marie/code", json={"current": AUTRE, "new": None})
    assert sans.status_code == 400  # un profil chiffré garde un mot de passe
    client.post("/api/profiles/lock")
    assert client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE}).status_code == 400
    assert client.post("/api/profiles/marie/open", json={"code": AUTRE}).status_code == 200


def test_mot_de_passe_oublie_cle_de_secours(client):
    recovery = chiffrer(client)
    client.post("/api/profiles/lock")
    mauvaise = profiles.format_recovery_key(bytes(20))
    body = {"recovery_key": mauvaise, "new_code": AUTRE}
    assert client.post("/api/profiles/marie/open", json=body).status_code == 400
    body = {"recovery_key": recovery.lower(), "new_code": AUTRE}
    assert client.post("/api/profiles/marie/open", json=body).status_code == 200
    assert comptes(client) == ["PEA fictif"]
    client.post("/api/profiles/lock")
    assert client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE}).status_code == 400
    assert client.post("/api/profiles/marie/open", json={"code": AUTRE}).status_code == 200


def test_nouvelle_cle_de_secours_remplace_l_ancienne(client, data_dir):
    ancienne = chiffrer(client)
    cle_avant = db.key_for(base(data_dir))
    res = client.post("/api/profiles/marie/recovery-key", json={"password": MOT_DE_PASSE})
    nouvelle = res.json()["recovery_key"]
    assert nouvelle != ancienne
    # La base est rechiffrée : l'ancienne clé de données (celle des anciennes enveloppes,
    # gardées dans les copies de profils.json) ne l'ouvre plus.
    assert db.key_for(base(data_dir)) != cle_avant
    with pytest.raises(db.DatabaseError):
        db.connect(base(data_dir), key=cle_avant).execute("SELECT 1 FROM account").fetchall()
    assert comptes(client) == ["PEA fictif"]
    client.post("/api/profiles/lock")
    body = {"recovery_key": ancienne, "new_code": AUTRE}
    assert client.post("/api/profiles/marie/open", json=body).status_code == 400
    body = {"recovery_key": nouvelle, "new_code": AUTRE}
    assert client.post("/api/profiles/marie/open", json=body).status_code == 200


def test_ne_plus_chiffrer(client, data_dir):
    chiffrer(client)
    res = client.post("/api/profiles/marie/decrypt", json={"password": "faux mot de passe"})
    assert res.status_code == 400
    res = client.post("/api/profiles/marie/decrypt", json={"password": MOT_DE_PASSE})
    assert res.status_code == 200
    assert res.json()["encrypted"] is False and res.json()["has_code"] is True
    with base(data_dir).open("rb") as f:
        assert f.read(16) == db.SQLITE_HEADER
    assert comptes(client) == ["PEA fictif"]
    assert db.key_for(base(data_dir)) is None
    client.post("/api/profiles/lock")  # le mot de passe reste le code du profil
    assert client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE}).status_code == 200


def test_sans_code_du_terminal_refuse_pour_un_profil_chiffre(client):
    chiffrer(client)
    with pytest.raises(profiles.ProfileError, match="clé de secours"):
        profiles.remove_code("marie")


def test_echec_d_ecriture_de_la_liste_remet_la_base_d_origine(client, data_dir, monkeypatch):
    """Base chiffrée sans ses enveloppes = données perdues : les deux changent ensemble."""
    avant = base(data_dir).read_bytes()

    def disque_plein(_profiles):
        raise OSError("No space left on device")

    monkeypatch.setattr(profiles, "_save", disque_plein)
    res = client.post("/api/profiles/marie/encrypt", json={"password": MOT_DE_PASSE})
    assert res.status_code == 400 and "pas changé" in res.json()["detail"]
    assert base(data_dir).read_bytes() == avant
    assert not list(base(data_dir).parent.glob(".*conversion*"))
    assert comptes(client) == ["PEA fictif"]


# --- Création, lancement, mise à jour, copies -----------------------------------------------


def test_creer_un_profil_chiffre(client, data_dir):
    court = client.post("/api/profiles", json={"name": "Paul", "code": "1234", "encrypt": True})
    assert court.status_code == 400
    assert profiles.get("paul") is None
    res = client.post("/api/profiles", json={"name": "Paul", "code": AUTRE, "encrypt": True})
    assert res.status_code == 201
    assert res.json()["encrypted"] is True and len(res.json()["recovery_key"]) == 39
    paul = data_dir / "profils" / "paul.db"
    assert db.is_encrypted(paul)
    assert db.key_for(paul) is None  # personne ne l'a encore ouvert
    assert client.post("/api/profiles/paul/open", json={"code": AUTRE}).status_code == 200
    assert comptes(client) == []


def test_lancement_avec_un_profil_chiffre_verrouille(client, data_dir):
    chiffrer(client)
    profiles.reset_sessions()
    assert migrate.pending(profiles.databases()) == []  # sauté, pas refusé
    with TestClient(app) as nouveau:  # lifespan : init_db ne lit pas la base chiffrée
        assert nouveau.get("/api/profiles").json()["enabled"] is True
    assert "chiffrée" in db.describe(base(data_dir))


def test_mise_a_jour_du_schema_au_deverrouillage(client, data_dir):
    chiffrer(client)
    with db.connection(base(data_dir)) as conn:  # base ramenée en version 24 (fictif)
        conn.execute("DROP TABLE split")
        conn.execute("PRAGMA user_version = 24")
    profiles.reset_sessions()
    assert migrate.pending(profiles.databases()) == []
    res = client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE})
    assert res.status_code == 200, res.text
    with db.connection(base(data_dir)) as conn:
        assert db.schema_version(conn) == db.SCHEMA_VERSION
    copies = list((data_dir / "sauvegardes").glob("marie-avant-migration-*.db"))
    assert len(copies) == 1 and db.is_encrypted(copies[0])


def test_sauvegardes_d_un_profil_chiffre_restent_chiffrees(client, data_dir):
    chiffrer(client)
    ouvert = backup.backup(base(data_dir), data_dir / "copies", label="ouvert")
    assert db.is_encrypted(ouvert)
    backup.verify(ouvert, key=db.key_for(base(data_dir)))
    profiles.reset_sessions()  # verrouillé : copie du fichier tel quel
    messages = backup.daily([base(data_dir)], data_dir / "auto")
    assert any("Sauvegarde du jour" in m for m in messages), messages
    (auto,) = (data_dir / "auto").glob("marie-auto-*.db")
    assert auto.read_bytes() == base(data_dir).read_bytes()
    assert "chiffrée" in backup.describe_copy(auto)


def test_copie_sans_en_tete_refusee_si_la_base_n_est_pas_chiffree(tmp_path):
    abimee = tmp_path / "copie.db"
    abimee.write_bytes(b"x" * 4096)
    with pytest.raises(backup.BackupError):
        backup.verify(abimee)


def test_export_et_corbeille_d_un_profil_chiffre(client, data_dir):
    chiffrer(client)
    export = client.get("/api/profiles/marie/export")
    assert export.status_code == 200 and not export.content.startswith(db.SQLITE_HEADER)
    client.post("/api/profiles/principal/open", json={})
    res = client.request(
        "DELETE", "/api/profiles/marie", json={"confirm": "Marie", "code": MOT_DE_PASSE}
    )
    assert res.status_code == 204
    (jetee,) = (data_dir / "corbeille").glob("marie-*.db")
    assert db.is_encrypted(jetee)
    (copie,) = (data_dir / "sauvegardes").glob("marie-avant-suppression-*.db")
    assert db.is_encrypted(copie)


def test_conflit_sur_une_base_chiffree_reste_un_409(client):
    """Les erreurs de sqlcipher3 ne dérivent pas de celles de sqlite3 : db.IntegrityError
    attrape les deux, sinon un doublon deviendrait une erreur 500."""
    chiffrer(client)
    assert client.post("/api/watchlists", json={"name": "Liste fictive"}).status_code == 201
    assert client.post("/api/watchlists", json={"name": "Liste fictive"}).status_code == 409


def test_enveloppes_jamais_ecrasees_par_un_calcul_parti_avant(client):
    """Deux onglets : un changement calculé sur d'anciennes enveloppes est refusé, il n'écrase
    pas un « Ne plus chiffrer » ou un autre changement arrivé pendant le calcul."""
    chiffrer(client)
    perime = profiles.get("marie")
    res = client.put("/api/profiles/marie/code", json={"current": MOT_DE_PASSE, "new": AUTRE})
    assert res.status_code == 200
    with pytest.raises(profiles.ProfileError, match="changé entre-temps"):
        profiles._commit_encryption(perime, {**perime.encryption})
    client.post("/api/profiles/lock")
    assert client.post("/api/profiles/marie/open", json={"code": AUTRE}).status_code == 200


def test_le_balayage_n_oublie_pas_la_cle_pendant_la_mise_a_jour(client, data_dir, monkeypatch):
    chiffrer(client)
    profiles.reset_sessions()
    vraie = migrate.upgrade
    vues = []

    def upgrade_avec_balayage(paths):
        profiles._sweep()  # une autre requête arrive pendant la mise à jour
        vues.append(db.key_for(base(data_dir)))
        return vraie(paths)

    monkeypatch.setattr(migrate, "upgrade", upgrade_avec_balayage)
    assert client.post("/api/profiles/marie/open", json={"code": MOT_DE_PASSE}).status_code == 200
    assert vues and vues[0] is not None
    assert comptes(client) == ["PEA fictif"]


def test_enveloppe_au_cout_demesure_refusee_sans_erreur():
    env = profiles._wrap(bytes(32), b"secret", {"n": 2**14, "r": 8, "p": 1})
    assert profiles._unwrap({**env, "n": 2**18, "r": 16}, b"secret") is None
