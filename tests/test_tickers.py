"""Ticker Yahoo d'un ISIN (D-083) : table locale, puis recherche sur un faux serveur Yahoo.
Titres FICTIFS, sauf les ISIN publics de la table."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import tickers
from app.main import app, http_client
from tests.conftest import fake_client

ISIN = "FR00TEST0001"
NOM = "ETF Monde fictif UCITS ETF"
COURS = {"FAKE.L": ("USD", 12), "FAKE.DE": ("EUR", 10), "FR00TEST0001.SG": ("EUR", 10)}


def yahoo(request: httpx2.Request) -> httpx2.Response:
    if request.url.path.endswith("/search"):
        q = request.url.params["q"]
        found = ["FAKE.L"] if q == ISIN else ["FAKE.DE", "FR00TEST0001.SG", "FAKE.L"]
        quotes = [{"symbol": s, "longname": NOM, "quoteType": "ETF"} for s in found]
        quotes.append({"symbol": "FAKE=F", "longname": NOM, "quoteType": "FUTURE"})
        return httpx2.Response(200, json={"quotes": quotes if q in (ISIN, NOM) else []})
    symbol = request.url.path.rsplit("/", 1)[-1]
    currency, price = COURS[symbol]
    meta = {"currency": currency, "regularMarketPrice": price}
    return httpx2.Response(200, content=json.dumps({"chart": {"result": [{"meta": meta}]}}))


def test_table_locale():
    assert tickers.known("ie00b4l5y983", "eur") == "IWDA.AS"
    assert tickers.known("US0378331005", "USD") == "AAPL"
    assert tickers.known("US0378331005", "GBP") is None
    assert all(tickers.ISIN.match(isin) for isin in tickers.KNOWN)


def test_recherche_cotation_dans_la_devise_d_abord():
    quotes = tickers.search(fake_client(yahoo), ISIN, "EUR")
    # Yahoo ne donne que la cotation de Londres pour l'ISIN : le nom trouve les autres places.
    assert [(q["ticker"], q["currency"]) for q in quotes] == [
        ("FAKE.DE", "EUR"),
        ("FR00TEST0001.SG", "EUR"),
        ("FAKE.L", "USD"),
    ]


@pytest.fixture
def client(db_file):
    app.dependency_overrides[http_client] = lambda: fake_client(yahoo)
    with TestClient(app) as c:
        yield c


def test_api_tickers(client):
    res = client.get("/api/tickers", params={"isin": "IE00B4L5Y983"}).json()
    assert res == {"source": "table", "quotes": [{"ticker": "IWDA.AS", "currency": "EUR"}]}
    res = client.get("/api/tickers", params={"isin": ISIN, "currency": "EUR"}).json()
    assert res["source"] == "yahoo" and res["quotes"][0]["ticker"] == "FAKE.DE"
    assert client.get("/api/tickers", params={"isin": "pas un isin"}).status_code == 422


def yahoo_fiche(request: httpx2.Request) -> httpx2.Response:
    if request.url.path.endswith("/search"):
        # Secteur d'une action (D-159) : seul le ticker est cherché.
        assert request.url.params["q"] == "ACTF.PA"
        quotes = [{"symbol": "ACTF.PA", "quoteType": "EQUITY", "sectorDisp": "Healthcare"}]
        return httpx2.Response(200, content=json.dumps({"quotes": quotes}))
    symbol = request.url.path.rsplit("/", 1)[-1]
    if symbol == "ACTF.PA":
        meta = {
            "currency": "EUR",
            "regularMarketPrice": 5,
            "instrumentType": "EQUITY",
            "fiftyTwoWeekLow": 4,
            "fiftyTwoWeekHigh": 6.5,
        }
        # Deux dividendes : il y a un an et dix jours, et il y a dix jours.
        now = datetime.now(UTC)
        days = [int((now - timedelta(days=d)).timestamp()) for d in (375, 10)]
        events = {str(d): {"date": d, "amount": a} for d, a in zip(days, (0.2, 0.25), strict=True)}
        result = {"meta": meta, "events": {"dividends": events}}
        return httpx2.Response(200, content=json.dumps({"chart": {"result": [result]}}))
    elif symbol == "FAKE.DE":
        meta = {
            "currency": "EUR",
            "regularMarketPrice": 10,
            "longName": NOM,
            "instrumentType": "ETF",
            "fullExchangeName": "XETRA",
        }
    elif symbol == "CW8.PA":
        meta = {"currency": "EUR", "regularMarketPrice": 700, "instrumentType": "INDEX"}
    else:
        return httpx2.Response(404, json={"chart": {"result": None}})
    return httpx2.Response(200, content=json.dumps({"chart": {"result": [{"meta": meta}]}}))


def test_api_fiche_d_un_ticker():
    app.dependency_overrides[http_client] = lambda: fake_client(yahoo_fiche)
    with TestClient(app) as c:
        res = c.get("/api/tickers/info", params={"ticker": "fake.de"}).json()
        assert res == {
            "ticker": "FAKE.DE",
            "isin": None,
            "name": NOM,
            "currency": "EUR",
            "asset_class": "etf",
            "exchange": "XETRA",
            "price": "10",
            "sector": None,
            "facts": {
                "currency": "EUR",
                "low": None,
                "high": None,
                "rhythm": None,
                "last": None,
                "yearly": None,
                "yield_pct": None,
            },
        }
        res = c.get("/api/tickers/info", params={"ticker": "ACTF.PA"}).json()
        assert res["asset_class"] == "action" and res["sector"] == "sante"
        facts = res["facts"]  # D-172
        assert facts["rhythm"] == "annuel" and facts["last"]["amount"] == "0.25"
        assert facts["yearly"] == "0.25" and facts["yield_pct"] == "5.00"
        assert D(facts["low"]) == 4 and D(facts["high"]) == D("6.5")
        # Type inconnu et nom absent : None, pas d'invention ; l'ISIN vient de la table locale.
        res = c.get("/api/tickers/info", params={"ticker": "CW8.PA"}).json()
        assert res["name"] is None and res["asset_class"] is None
        assert res["isin"] == "LU1681043599"
        assert c.get("/api/tickers/info", params={"ticker": "NOPE.XX"}).status_code == 404
        assert c.get("/api/tickers/info", params={"ticker": "a b"}).status_code == 422
    app.dependency_overrides.clear()
