"""Logos livrés avec l'app (D-193) : reconnus sur la machine, sans requête ni erreur de titre."""

import json
import re

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import brands, db, logos, repository
from app.api.deps import http_client
from app.main import app
from app.providers import new_client

LICENCES = {
    "Public domain",
    "CC0",
    "Apache License 2.0",
    "CC BY-SA 4.0",
    "CC BY-SA 3.0",
    "Dessin de Patrimoine",
}


def creer(name, cls, isin=None, ticker=None) -> int:
    with db.connection() as conn:
        return repository.create_asset(conn, name, cls, isin, ticker, None, "EUR").id


@pytest.fixture
def api():
    """Toute requête sortante est un échec : ces logos ne demandent rien à personne."""

    def interdit(request):
        raise AssertionError(f"requête sortante : {request.url}")

    app.dependency_overrides[http_client] = lambda: new_client(httpx2.MockTransport(interdit))
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_action_reconnue_par_isin_ou_ticker_jamais_par_son_nom(api):
    par_isin = creer("Mon titre", "action", isin="FR0000120073", ticker="XX.PA")
    par_ticker = creer("Autre", "action", ticker="MC.PA")
    par_nom = creer("Air Liquide", "action", ticker="ZZZ.PA")
    data = api.get("/api/logos").json()
    assert data["logos"][str(par_isin)]["source"] == "app"
    assert data["logos"][str(par_ticker)]["src"].startswith("data:image/png;base64,")
    assert str(par_nom) not in data["logos"]
    assert data["shipped"] == [par_isin, par_ticker]


def test_etf_prend_le_logo_de_son_emetteur(api):
    ishares = creer("iShares Core MSCI World", "etf", ticker="AAA.PA")
    amundi = creer("ETF AMUNDI PEA Monde", "etf", ticker="BBB.PA")
    inconnu = creer("ETF Monde", "etf", ticker="CCC.PA")
    indice = creer("Émetteur X Goldman Sachs Equity Factor", "etf", ticker="DDD.PA")
    en_fin = creer("MSCI World (iShares)", "etf", ticker="EEE.PA")
    data = api.get("/api/logos").json()["logos"]
    assert data[str(ishares)]["src"] != data[str(amundi)]["src"]
    assert str(inconnu) not in data and str(indice) not in data
    assert data[str(en_fin)] == data[str(ishares)]


def test_actif_de_demo_jamais_reconnu(api):
    creer("Amundi fictif", "etf", ticker="~AMU")
    assert api.get("/api/logos").json()["shipped"] == []


@pytest.mark.parametrize(
    ("name", "institution", "brand"),
    [
        ("PEA", "BNP Paribas", "BNP Paribas"),
        ("PEA", "Credit agricole d'Île-de-France", "Crédit Agricole"),
        ("PEA Boursorama", None, "BoursoBank"),
        ("Livret A", "La Banque Postale", "La Banque Postale"),
        ("Compte Binance", "Revolut", "Revolut"),  # l'établissement l'emporte sur le nom
        ("Livret A", "Caisse d’Épargne", "Caisse d'Épargne"),  # apostrophe typographique
        ("PEA–BNP", " ", "BNP Paribas"),
        ("PEA AXA", "Banque inconnue", None),  # établissement saisi : le nom ne compte plus
        ("Sagan", None, None),  # « Gan » : mot entier seulement
        ("PEA", None, None),
    ],
)
def test_banque_du_compte(name, institution, brand):
    found = brands.of_account(name, institution)
    assert (found.name if found else None) == brand


def test_comptes_et_dettes(api):
    with db.connection() as conn:
        compte = repository.create_account(conn, "PEA", "pea", "Boursorama", "EUR").id
    assert set(api.get("/api/logos").json()["accounts"]) == {str(compte)}


def test_choix_de_l_utilisateur_garde_puis_logo_de_l_app_remis(api):
    asset = creer("Titre", "action", ticker="MC.PA")
    api.delete(f"/api/assets/{asset}/logo")
    data = api.get("/api/logos").json()
    assert data["logos"][str(asset)] == {"source": "aucun", "src": None}
    assert data["shipped"] == [asset]
    api.delete(f"/api/assets/{asset}/logo?auto=true")
    assert api.get("/api/logos").json()["logos"][str(asset)]["source"] == "app"


def test_catalogue_complet_et_sans_doublon():
    catalogue = brands.catalogue()
    files = [b.file for b in catalogue]
    assert sorted(files) == sorted(p.name for p in brands.FOLDER.glob("*.png"))
    for field in ("isins", "tickers", "funds", "accounts"):
        values = [v for b in catalogue for v in getattr(b, field)]
        if field in ("funds", "accounts"):
            values = [brands._plain(v) for v in values]
        assert len(values) == len(set(values)), field
    for b in catalogue:
        assert logos.media_type((brands.FOLDER / b.file).read_bytes()) == "image/png", b.file
        assert (brands.FOLDER / b.file).stat().st_size < 20_000, b.file
        assert b.isins or b.tickers or b.funds or b.accounts, b.file
        for isin in b.isins:
            assert _cle_isin(isin), (b.name, isin)


def _cle_isin(isin: str) -> bool:
    """Clé de contrôle (Luhn) : une faute de frappe dans le catalogue se voit ici."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin):
        return False
    digits = [int(d) for d in "".join(str(int(c, 36)) for c in isin)][::-1]
    return sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits)) % 10 == 0


def test_source_et_licence_de_chaque_logo():
    data = json.loads((brands.FOLDER / "marques.json").read_text(encoding="utf-8"))
    sources = (brands.FOLDER / "SOURCES.md").read_text(encoding="utf-8")
    for b in data:
        assert b["licence"] in LICENCES, b["name"]
        assert b["file"] in sources, b["name"]
        if b["licence"].startswith(("CC BY", "Apache")):
            assert b["author"], b["name"]
