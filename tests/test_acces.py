"""Jeton de lancement (D-167) : seule la page ouverte par l'app, ou le lanceur suivant, parlent
au serveur local. Une autre session de l'ordinateur ou un programme local reçoit un refus."""

import sys
import threading
import time
import urllib.error
import urllib.request

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import acces, launcher
from app.main import app

NOM = acces.cookie_name(None)  # TestClient : pas de port dans l'adresse


@pytest.fixture
def ferme():
    """Accès fermé, comme dans l'app lancée (conftest l'ouvre pour les autres tests)."""
    secret = acces.start()
    yield secret
    acces.disable()


@pytest.fixture
def client(ferme, db_file):
    with TestClient(app, follow_redirects=False) as c:
        yield c


def test_ferme_par_defaut_a_l_import():
    """Sans lanceur (`uvicorn app.main:app`, import nu), un secret existe : rien n'est ouvert."""
    import subprocess

    code = "from app import acces; print(acces.enabled())"
    sortie = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert sortie.stdout.strip() == "True"


def test_api_et_page_refusees_sans_le_secret(client):
    refus = client.get("/api/profiles")
    assert refus.status_code == 403
    assert refus.headers["x-acces"] == "required"
    for chemin in ("/api/portfolio", "/api/diagnostic", "/api/start", "/api/start/image"):
        assert client.get(chemin).status_code == 403, chemin
    assert client.post("/api/profiles/principal/open", json={}).status_code == 403
    assert client.post("/api/window/focus").status_code == 403
    page = client.get("/")
    assert page.status_code == 403
    assert "Ouvre Patrimoine depuis son icône" in page.text
    assert client.get("/index.html").status_code == 403


def test_ce_qui_reste_libre(client):
    """Le lanceur reconnaît l'app ; les fichiers du front ne contiennent aucune donnée."""
    sante = client.get("/api/health")
    assert sante.status_code == 200
    assert sante.json()["app"] == "patrimoine"
    for chemin in ("/styles.css", "/app.js", "/theme.js", "/logo.svg", "/acces.html"):
        assert client.get(chemin).status_code == 200, chemin


def test_mauvais_secret_refuse(client, ferme):
    client.cookies.set(NOM, ferme + "x")
    assert client.get("/api/profiles").status_code == 403
    assert client.get("/api/profiles", headers={acces.HEADER: "devine"}).status_code == 403


def test_texte_non_ascii_refuse_sans_erreur(client):
    """En-tête, cookie ou ticket non ASCII : refus net, jamais une erreur 500."""
    acces.new_ticket()  # un ticket en attente : la comparaison a lieu
    assert client.get("/api/profiles", headers={acces.HEADER: b"\xe9"}).status_code == 403
    cookie = f"{NOM}=".encode() + b"\xe9t\xe9"
    assert client.get("/api/profiles", headers={"cookie": cookie}).status_code == 403
    assert client.get("/entree?ticket=%C3%A9").status_code == 403


def test_en_tete_du_lanceur(client, ferme):
    assert client.get("/api/profiles", headers={acces.HEADER: ferme}).status_code == 200
    assert client.get("/", headers={acces.HEADER: ferme}).status_code == 200


def test_entree_par_ticket_puis_cookie(client, ferme):
    ticket = acces.new_ticket()
    entree = client.get(f"/entree?ticket={ticket}")
    assert entree.status_code == 303
    assert entree.headers["location"] == "/"
    cookie = entree.headers["set-cookie"]
    assert cookie.startswith(f"{NOM}={ferme};")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Max-Age" not in cookie and "expires" not in cookie.lower()  # effacé à la fermeture
    assert client.get("/api/profiles").status_code == 200  # le cookie suffit désormais
    assert client.get("/").status_code == 200


def test_ticket_a_usage_unique(client):
    ticket = acces.new_ticket()
    assert client.get(f"/entree?ticket={ticket}").status_code == 303
    client.cookies.clear()
    again = client.get(f"/entree?ticket={ticket}")
    assert again.status_code == 403
    assert "Ouvre Patrimoine" in again.text


def test_ticket_perime(client, monkeypatch):
    ticket = acces.new_ticket()
    plus_tard = time.monotonic_ns() + (acces.TICKET_SECONDS + 1) * 1_000_000_000
    monkeypatch.setattr(acces.time, "monotonic_ns", lambda: plus_tard)
    assert client.get(f"/entree?ticket={ticket}").status_code == 403


def test_ticket_inconnu_ou_vide(client):
    assert client.get("/entree?ticket=inconnu").status_code == 403
    assert client.get("/entree").status_code == 403


def test_entree_deja_ouverte_et_fenetre(client, ferme):
    """Retour arrière sur /entree : la page passe si le cookie est là. Deux adresses de retour
    fixes : aucun paramètre ne peut renvoyer ailleurs."""
    client.cookies.set(NOM, ferme)
    retour = client.get("/entree?ticket=deja-servi&fenetre=1&next=//ailleurs.example")
    assert retour.status_code == 303
    assert retour.headers["location"] == "/?fenetre"


def test_nouveau_lancement_invalide_l_ancien_cookie(client, ferme):
    client.cookies.set(NOM, ferme)
    assert client.get("/api/profiles").status_code == 200
    ticket = acces.new_ticket()
    acces.start()  # app relancée : nouveau secret, anciens tickets oubliés
    assert client.get("/api/profiles").status_code == 403
    assert not acces.use_ticket(ticket)


def test_tickets_en_attente_bornes(ferme):
    tickets = [acces.new_ticket() for _ in range(acces.MAX_TICKETS + 5)]
    assert not acces.use_ticket(tickets[0])  # le plus ancien a été oublié
    assert acces.use_ticket(tickets[-1])


def test_adresse_d_entree(ferme):
    adresse = acces.entry_url("http://localhost:8000", window=True)
    assert adresse.startswith("http://localhost:8000/entree?ticket=")
    assert adresse.endswith("&fenetre=1")
    ticket = adresse.split("ticket=")[1].split("&")[0]
    assert launcher.TICKET_FORM.fullmatch(ticket)
    assert acces.use_ticket(ticket)


def test_cookie_propre_au_port():
    """La démo lancée à côté (autre port) n'écrase pas le cookie de l'app."""
    assert acces.cookie_name(8000) != acces.cookie_name(8001)


def test_fichier_du_port_garde_le_secret(tmp_path):
    verrou = launcher.InstanceLock(tmp_path / "lancement.lock")
    verrou.port_file.write_text("{}", encoding="utf-8")
    verrou.port_file.chmod(0o644)  # resté d'un ancien lancement
    verrou.write_port(8000, "secret-du-lancement")
    assert verrou.read_port() == 8000
    assert verrou.read_secret() == "secret-du-lancement"
    if sys.platform != "win32":
        assert verrou.port_file.stat().st_mode & 0o077 == 0
    verrou.write_port(8000)  # version d'avant D-167 : pas de secret
    assert verrou.read_secret() is None


def _appel(port: int, chemin: str, secret: str | None = None, methode: str = "GET") -> int:
    entetes = {acces.HEADER: secret} if secret else {}
    demande = urllib.request.Request(
        f"http://127.0.0.1:{port}{chemin}", method=methode, headers=entetes
    )
    try:
        with urllib.request.urlopen(demande, timeout=5) as reponse:
            return reponse.status
    except urllib.error.HTTPError as err:
        return err.code


def test_lancement_reel_et_second_lancement(tmp_path, monkeypatch):
    """App lancée pour de vrai : un programme local sans le secret est refusé ; le second
    lancement ouvre le navigateur sur une entrée à ticket, qui donne accès une fois."""
    import uvicorn

    from app import backup

    base = tmp_path / "test.db"
    monkeypatch.setenv("PATRIMOINE_DB", str(base))
    monkeypatch.setattr(backup, "daily", lambda paths: [])
    serveurs = []

    class Serveur(uvicorn.Server):
        def __init__(self, config):
            super().__init__(config)
            serveurs.append(self)

    monkeypatch.setattr(uvicorn, "Server", Serveur)
    fil = threading.Thread(target=lambda: launcher.run(display=launcher.NOTHING))
    fil.start()
    verrou = launcher.InstanceLock(launcher.lock_path(tmp_path, str(base)))
    try:
        port = None
        for _ in range(200):
            port = verrou.read_port()
            if serveurs and serveurs[0].started and port:
                break
            time.sleep(0.05)
        secret = verrou.read_secret()
        assert secret
        assert _appel(port, "/api/health") == 200
        assert _appel(port, "/api/profiles") == 403  # autre session, programme local
        assert _appel(port, "/") == 403
        assert _appel(port, "/api/profiles", secret) == 200
        ouvertes = []
        monkeypatch.setattr(launcher, "open_browser", lambda url: ouvertes.append(url) or True)
        assert launcher.run(display=launcher.BROWSER) == 0
        assert len(ouvertes) == 1 and "/entree?ticket=" in ouvertes[0]
        with httpx2.Client(follow_redirects=True, timeout=5) as navigateur:
            page = navigateur.get(ouvertes[0].replace("localhost", "127.0.0.1"))
            assert page.status_code == 200  # redirigé vers la page de l'app, cookie posé
            assert str(page.url).endswith(f":{port}/")
            assert navigateur.get(f"http://127.0.0.1:{port}/api/profiles").status_code == 200
        assert _appel(port, ouvertes[0].split(f":{port}")[1]) == 403  # ticket déjà servi
    finally:
        if serveurs:
            serveurs[0].should_exit = True
        fil.join(10)
        acces.disable()
