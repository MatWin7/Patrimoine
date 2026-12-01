"""Serveur d'essai des tests de bout en bout (D-160) : `python -m tests.e2e.serveur PORT`.

Même application que d'habitude, sur la base désignée par PATRIMOINE_DB, mais le client HTTP des
sources de prix est remplacé par un réseau coupé, comme dans les autres tests : rien ne sort de
la machine, que la CI ait Internet ou non.
"""

import sys

import uvicorn

from app.main import app, http_client
from tests.conftest import fake_client


def main(port: int) -> None:
    app.dependency_overrides[http_client] = fake_client
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main(int(sys.argv[1]))
