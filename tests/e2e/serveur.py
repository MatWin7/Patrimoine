"""Serveur d'essai des tests de bout en bout (D-160) : `python -m tests.e2e.serveur PORT`.

Même application que d'habitude, sur la base désignée par PATRIMOINE_DB, mais le client HTTP des
sources de prix est remplacé par un réseau coupé, comme dans les autres tests : rien ne sort de
la machine, que la CI ait Internet ou non.
"""

import os
import sys
from pathlib import Path

import uvicorn

from app import acces
from app.main import app, http_client
from tests.conftest import fake_client

SECRET_FILE = "e2e-acces.txt"  # secret du lancement (D-167), lu par tests/e2e/conftest.py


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
