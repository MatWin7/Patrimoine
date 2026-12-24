"""Serveur d'essai des tests de bout en bout (D-160) : `python -m tests.e2e.serveur PORT`.

Même application que d'habitude, sur la base désignée par PATRIMOINE_DB, mais le client HTTP des
sources de prix est remplacé par un réseau coupé, comme dans les autres tests : rien ne sort de
la machine, que la CI ait Internet ou non. `lancer` le démarre sur la démo complète, pour les tests
et pour `scripts/captures.py` (D-170).
"""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx2
import uvicorn

from app import acces, db, demo
from app.main import app, http_client
from tests.conftest import fake_client

RACINE = Path(__file__).resolve().parents[2]
SECRET_FILE = "e2e-acces.txt"  # secret du lancement (D-167), lu par `lancer`


@contextmanager
def lancer(dossier: Path, vide: bool = False) -> Iterator[tuple[str, str, int]]:
    """Démo complète fictive dans `dossier` (jetable) ; rend l'adresse, le secret et le port.

    `vide` : aucune base ni profil, comme au tout premier lancement (tutoriel).
    """
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {
        **os.environ,
        "PATRIMOINE_DATA_DIR": str(dossier),
        "PYTHONPATH": str(RACINE),
    }
    env.pop("PATRIMOINE_DB", None)  # jamais la base de celui qui lance les essais
    if not vide:
        base = dossier / "demo.db"
        db.init_db(base)
        with db.connection(base) as conn:
            demo.fill_demo(conn)
        env["PATRIMOINE_DB"] = str(base)
    proc = subprocess.Popen(
        [sys.executable, "-m", "tests.e2e.serveur", str(port)], cwd=RACINE, env=env
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx2.get(f"{url}/api/health", timeout=1).status_code == 200:
                    break
            except httpx2.HTTPError:
                time.sleep(0.2)
        else:
            raise RuntimeError("le serveur d'essai ne répond pas")
        yield url, (dossier / SECRET_FILE).read_text(encoding="utf-8"), port
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def main(port: int) -> None:
    app.dependency_overrides[http_client] = fake_client
    # Jeton de lancement (D-167) gardé comme dans l'app : le navigateur d'essai reçoit le cookie
    # par la fixture `page`, et un essai passe par la vraie entrée avec un ticket.
    secret = acces.start()
    fichier = Path(os.environ["PATRIMOINE_DATA_DIR"]) / SECRET_FILE
    fichier.write_text(secret, encoding="utf-8")
    fichier.chmod(0o600)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main(int(sys.argv[1]))
