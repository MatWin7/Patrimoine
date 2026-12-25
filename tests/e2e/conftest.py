"""Navigateur réel (Playwright) face à l'application lancée sur la démo fictive (D-160).

Ces tests ne tournent pas avec `uv run pytest` seul (marqueur `e2e`, voir pyproject.toml) :
`uv sync --group e2e && uv run playwright install chromium && uv run pytest -m e2e`.
"""

import os

import pytest

from app import acces
from tests.e2e.serveur import lancer

sync_api = pytest.importorskip("playwright.sync_api")
# Recharger toute la page prend plus de 5 s (délai par défaut) sur une machine lente.
sync_api.expect.set_options(timeout=20_000)

ETAT: dict = {}  # secret du lancement (D-167) et port du serveur d'essai


def entete_acces() -> dict[str, str]:
    """En-tête qui ouvre l'API du serveur d'essai, comme le lanceur suivant (D-167)."""
    return {acces.HEADER: ETAT["secret"]}


@pytest.fixture(scope="session")
def serveur(tmp_path_factory):
    """Démo complète fictive dans un dossier jetable, servie sur 127.0.0.1 ; renvoie l'adresse."""
    with lancer(tmp_path_factory.mktemp("e2e")) as (url, secret, port):
        ETAT.update(secret=secret, port=port)
        yield url


@pytest.fixture(scope="session")
def navigateur():
    with sync_api.sync_playwright() as p:
        chemin = os.environ.get(
            "PATRIMOINE_CHROMIUM"
        )  # navigateur déjà installé, sinon celui de Playwright
        b = p.chromium.launch(executable_path=chemin) if chemin else p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(navigateur, serveur):
    """Page neuve ; `page.problemes` liste ce que la console, la page et le serveur signalent."""
    ctx = navigateur.new_context(viewport={"width": 1440, "height": 900}, locale="fr-FR")
    # Cookie du jeton de lancement (D-167), comme après l'entrée par /entree.
    cookie = {"name": acces.cookie_name(ETAT["port"]), "value": ETAT["secret"], "url": serveur}
    ctx.add_cookies([cookie])
    pg = ctx.new_page()
    pg.problemes = []
    # 502 = source de prix injoignable : réseau coupé exprès côté serveur, réponse prévue par l'API
    # (comparaison d'un indice, par exemple) ; le navigateur la note aussi dans la console.
    pg.on(
        "console",
        lambda m: (
            pg.problemes.append(f"console {m.type}: {m.text}")
            if m.type in ("error", "warning") and "status of 502" not in m.text
            else None
        ),
    )
    pg.on("pageerror", lambda e: pg.problemes.append(f"erreur de page: {e}"))
    pg.on(
        "response",
        lambda r: (
            pg.problemes.append(f"HTTP {r.status} {r.url}")
            if r.status >= 400 and r.status != 502 and r.url.startswith(serveur)
            else None
        ),
    )
    pg.adresse = serveur
    yield pg
    # Une réponse simulée encore en route à la fin d'un essai ferait échouer le suivant.
    pg.unroute_all(behavior="ignoreErrors")
    ctx.close()
