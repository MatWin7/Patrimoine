"""État du chiffrement du disque (D-169) : FileVault lu sur Mac, jamais deviné ailleurs.
Aucune commande réelle : le lancement est remplacé."""

import subprocess
from types import SimpleNamespace

import pytest

from app import disque


def _sortie(texte: str):
    return lambda *args, **kwargs: SimpleNamespace(stdout=texte, returncode=0)


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("FileVault is On.\n", True),
        ("FileVault is Off.\n", False),
        ("FileVault is Off.\nEncryption in progress: Percent completed = 12", None),
        ("Encryption in progress: Percent completed = 40.0", None),
        ("", None),
    ],
)
def test_filevault_lit_la_reponse(texte, attendu):
    assert disque.filevault(_sortie(texte)) is attendu


def test_filevault_commande_absente_ou_lente():
    def absente(*args, **kwargs):
        raise FileNotFoundError

    def lente(*args, **kwargs):
        raise subprocess.TimeoutExpired("fdesetup", 5)

    assert disque.filevault(absente) is None
    assert disque.filevault(lente) is None


def test_seul_le_mac_lance_la_commande():
    def interdite(*args, **kwargs):
        raise AssertionError("commande lancée hors Mac")

    for platform in ("win32", "linux"):
        assert disque.status(platform, interdite)["encrypted"] is None
    assert disque.status("darwin", _sortie("FileVault is On."))["encrypted"] is True


@pytest.mark.parametrize(
    ("platform", "wsl", "build", "nom", "guides"),
    [
        ("darwin", None, None, "mac", ["mac"]),
        ("win32", None, 26100, "windows", ["windows-11"]),
        ("win32", None, 22000, "windows", ["windows-11"]),
        ("win32", None, 19045, "windows", ["windows-10"]),
        ("linux", True, None, "wsl", ["windows-11", "windows-10"]),  # disque géré par Windows
        ("linux", False, None, "linux", ["linux"]),
        ("freebsd14", None, None, "autre", []),  # inconnu : la page montre tout
    ],
)
def test_seul_le_guide_du_systeme(platform, wsl, build, nom, guides):
    etat = disque.status(platform, _sortie(""), wsl=wsl, build=build)
    assert (etat["platform"], etat["guides"]) == (nom, guides)


def test_route_sans_commande_hors_mac(monkeypatch):
    from fastapi.testclient import TestClient

    from app import acces
    from app.main import app

    acces.disable()
    etat = {"platform": "linux", "encrypted": None, "guides": ["linux"]}
    monkeypatch.setattr(disque, "status", lambda *a, **k: etat)
    with TestClient(app) as client:
        assert client.get("/api/security").json() == etat
