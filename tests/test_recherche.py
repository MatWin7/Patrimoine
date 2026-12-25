"""Ajouter un placement en une fenêtre (D-196) : recherche par nom, ISIN ou ticker, puis actif et
quantité détenue enregistrés ensemble. Données fictives, aucune requête réelle."""

from datetime import date, timedelta
from decimal import Decimal as D

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import db, recherche, repository, valuations
from app.api.deps import http_client
from app.main import app
from app.providers import new_client


def quote(symbol, name, kind="ETF", place="PAR"):
    return {"symbol": symbol, "longname": name, "quoteType": kind, "exchDisp": place}


COINS = [
    {"id": "bitcoin", "name": "Bitcoin", "symbol": "BTC", "market_cap_rank": 1},
    {"id": "bitcoin-cash", "name": "Bitcoin Cash", "symbol": "BCH", "market_cap_rank": 20},
    {"id": "faux-bitcoin", "name": "Bitcoin", "symbol": "BITCOIN", "market_cap_rank": None},
]


@pytest.fixture
def search():
    """Cherche `text` ; rend les résultats et les textes partis chez chaque source."""
    sent = []
    answers = {"yahoo": [], "coins": []}

    def answer(request):
        host, params = request.url.host, dict(request.url.params)
        source = "coins" if host == "api.coingecko.com" else "yahoo"
        sent.append((source, params.get("q") or params.get("query")))
        body = answers[source]
        if body is None:
            return httpx2.Response(503)
        return httpx2.Response(200, json={"quotes" if source == "yahoo" else "coins": body})

    def run(text, yahoo=(), coins=()):
        answers.update(yahoo=yahoo, coins=coins)  # None : la source ne répond pas
        sent.clear()
        with new_client(httpx2.MockTransport(answer)) as client:
            app.dependency_overrides[http_client] = lambda: client
            return TestClient(app).post("/api/placements/search", json={"q": text})

    run.sent = sent
    yield run
    app.dependency_overrides.pop(http_client, None)


def ids(res):
    assert res.status_code == 200, res.text
    return [r["ticker"] or r["coingecko_id"] for r in res.json()]


def test_nom_d_un_etf(search):
    found = search(
        "  etf  monde ",
        [
            quote("ETFM.SG", "ETF Monde", place="Stuttgart"),
            quote("ETFM.PA", "ETF Monde"),
            quote("ETFM.F", "ETF Monde", place="Frankfurt"),
            quote("ETFM.XD", "ETF Monde", place="DXE"),
            quote("FM=F", "Contrat", kind="FUTURE"),
        ],
    )
    assert ids(found) == ["ETFM.PA"]  # places secondaires et contrats à terme écartés
    assert found.json()[0] == {
        "ticker": "ETFM.PA", "coingecko_id": None, "isin": None, "name": "ETF Monde",
        "asset_class": "etf", "place": "Paris",
    }  # fmt: skip
    assert search.sent == [("yahoo", "etf monde"), ("coins", "etf monde")]
    # Rien d'autre qu'une petite place : elle est montrée.
    assert ids(search("etf monde", [quote("ETFM.SG", "ETF Monde")])) == ["ETFM.SG"]


def test_crypto_connue_devant_ses_imitations(search):
    titles = [quote("BTCF", "Bitcoin Fund", place="NASDAQ")]
    assert ids(search("bitcoin", titles, COINS)) == ["bitcoin", "BTCF", "bitcoin-cash"]
    assert ids(search("btc", (), COINS))[0] == "bitcoin"


def test_societe_connue_de_l_app_et_isin(search):
    found = search("total energies", [quote("FP.VI", "TotalEnergies SE", "EQUITY", "Vienna")])
    assert ids(found)[0] == "TTE.PA"
    assert found.json()[0]["isin"] == "FR0000120271"
    found = search("lu1681043599", [quote("CW8.PA", "Amundi MSCI World")])
    assert found.json()[0]["isin"] == "LU1681043599"
    assert {source for source, _ in search.sent} == {"yahoo"}  # un ISIN n'est pas une crypto


def test_une_source_muette_n_empeche_pas_l_autre(search):
    assert ids(search("etf monde", [quote("ETFM.PA", "ETF Monde")], None)) == ["ETFM.PA"]
    assert ids(search("bitcoin", None, COINS))[0] == "bitcoin"
    assert search("inconnu", None, None).status_code == 502
    assert ids(search("air liquide", None, None)) == ["AI.PA"]  # connue sans réseau


@pytest.mark.parametrize("text", [
    # IBAN, entier, en cours de frappe, au milieu d'un texte ; la forme d'un ISIN, sans sa clé
    "IBAN FR76 0000 6000 0112 3456 7890 189", "(FR76 3000 6", "FR/76/3000/6000", "FR763",
    "FR7630006000", "FR0163608377", "MA64 0115 1900", "GB82 WEST 12",
    # adresses de portefeuille
    "adresse 0x52908400", "0x5", "bc1qxy2", "ltc1q", "xpub661", "addr1qx", "5Hb8qZt3nVx7",
    "5Hb8qZt3nVx7 mKp2rWc9sLd4", "TQn9Y2khEs", "5Hb8qZt3nVx7mKp2rWc9sLd4fGj6yTa1uEo",
    # montants et numéros de compte
    "1234 EUR", "1500 euros", "€1500", "12k", "12 500,50", "compte 12 500", "compte 00012345678",
    "a", "LU16810", "US0378331",  # trop court, ISIN incomplet
])  # fmt: skip
def test_rien_de_prive_ne_part(search, text):
    assert search(text).status_code == 422
    assert search.sent == []


@pytest.mark.parametrize("text", [
    "sp500", "CAC 40", "s&p 500 eur hedged", "stoxx600", "stoxx europe 600 eur", "3M", "0x",
    "0x protocol", "ishares IE00B4L5Y983", "FR0010135103", "FI4000297767", "DE000A0S9GB0",
    "005930.KS", "0700.HK", "0P0000WH6O", "0P0001CLDK.F", "BRK-B", "BTC-EUR", "1000SATS",
    "21shares bitcoin", "nasdaq 100 2x leveraged etf", "iBonds Dec 2028 term", "l'oréal",
])  # fmt: skip
def test_un_nom_avec_des_chiffres_se_cherche(text):
    assert not recherche.private(text)


def test_place_secondaire_gardee_si_c_est_la_seule(search):
    quotes = [
        quote("ETFM.PA", "ETF Monde Exemple Acc"),
        quote("ETFM.F", "ETF Monde Exemple Acc", place="Frankfurt"),
        quote("RARE.F", "Autre fonds rare", place="Frankfurt"),
        quote("0P0000XXXX.F", "Fonds Patrimoine", "MUTUALFUND", "Frankfurt"),
    ]
    assert ids(search("exemple", quotes)) == ["ETFM.PA", "RARE.F", "0P0000XXXX.F"]


# --- Actif et quantité détenue, en une fois ---------------------------------------------------

client = TestClient(app)
TODAY = date.today()


@pytest.fixture
def accounts(db_file):
    db.init_db()
    with db.connection() as conn:
        return {
            kind: repository.create_account(conn, kind, kind, None, "EUR").id
            for kind in ("pea", "crypto", "immobilier", "assurance_vie")
        }


ETF = {"name": "ETF Monde", "asset_class": "etf", "ticker": "ETFM.PA", "currency": "EUR"}
FUND = {"name": "Fonds euros", "asset_class": "fonds_euros", "currency": "EUR"}


def positions():
    return {
        (o["account_id"], o["asset_id"]): (D(o["quantity"]), D(o["unit_price"]))
        for o in client.get("/api/operations").json()
    }


def test_actif_et_quantite_ensemble(accounts):
    holding = {"account_id": accounts["pea"], "quantity": "12", "unit_price": "410.5"}
    res = client.post("/api/assets", json={**ETF, "holding": holding})
    assert res.status_code == 201, res.text
    (op,) = client.get("/api/operations").json()
    assert (op["op_type"], op["op_date"]) == ("solde_initial", TODAY.isoformat())
    assert positions() == {(accounts["pea"], res.json()["id"]): (D(12), D("410.5"))}


def test_refus_n_enregistre_rien(accounts):
    """Compte qui n'accepte pas l'actif, quantité oubliée : l'actif seul ne reste pas."""
    for holding in (
        {"account_id": accounts["crypto"], "quantity": "1", "unit_price": "10"},
        {"account_id": accounts["pea"], "quantity": "1"},
        {"account_id": 999, "quantity": "1", "unit_price": "10"},
    ):
        res = client.post("/api/assets", json={**ETF, "holding": holding})
        assert 400 <= res.status_code < 500, res.text
        assert client.get("/api/assets").json() == []


def test_actif_sans_cours_montant_investi_et_valeur(accounts):
    holding = {"account_id": accounts["assurance_vie"], "invested": "8000", "value": "9000"}
    asset_id = client.post("/api/assets", json={**FUND, "holding": holding}).json()["id"]
    with db.connection() as conn:
        assert valuations.quantity_on(conn, asset_id, TODAY) == 8000
        assert valuations.unit_on(conn, asset_id, TODAY) == D("1.125")
    # Le même fonds dans un second contrat : ni la valeur d'une part ni le premier ne bougent.
    with db.connection() as conn:
        other = repository.create_account(conn, "AV 2", "assurance_vie", None, "EUR").id
    body = {"account_id": other, "invested": "1000", "value": "2250"}
    res = client.post(f"/api/assets/{asset_id}/holding", json=body)
    assert res.status_code == 201, res.text
    assert positions()[(other, asset_id)] == (D(2000), D("0.5"))
    with db.connection() as conn:
        assert valuations.unit_on(conn, asset_id, TODAY) == D("1.125")
    assert client.post("/api/assets/999/holding", json=body).status_code == 404


def test_actif_sans_cours_valeur_seule(accounts):
    house = {"name": "Studio", "asset_class": "immobilier", "currency": "EUR"}
    holding = {"account_id": accounts["immobilier"], "value": "150000"}
    asset_id = client.post("/api/assets", json={**house, "holding": holding}).json()["id"]
    assert positions()[(accounts["immobilier"], asset_id)] == (D(150000), D(1))
    empty = {"account_id": accounts["immobilier"]}
    assert client.post(f"/api/assets/{asset_id}/holding", json=empty).status_code == 422


def test_prix_de_revient_en_euros_d_un_titre_en_dollars(accounts):
    """L'app rend le prix de revient saisi, au taux de la veille comme à celui du jour."""
    share = {"name": "Société US", "asset_class": "action", "ticker": "SOCU", "currency": "USD"}
    with db.connection() as conn:
        account = repository.create_account(conn, "CTO", "cto", None, "EUR").id
    holding = {"account_id": account, "quantity": "4", "unit_price": "90", "in_euros": True}
    day = (TODAY - timedelta(days=1)).isoformat()

    def answer(request):
        assert request.url.host == "api.frankfurter.dev"
        return httpx2.Response(200, json={"date": day, "rates": {"USD": 1.25}})

    with new_client(httpx2.MockTransport(answer)) as fake:
        app.dependency_overrides[http_client] = lambda: fake
        try:
            res = client.post("/api/assets", json={**share, "holding": holding})
        finally:
            app.dependency_overrides.pop(http_client)
    assert res.status_code == 201, res.text
    (op,) = client.get("/api/operations").json()
    assert (op["op_date"], D(op["unit_price"]), op["currency"]) == (day, D("112.5"), "USD")


def test_nom_court():
    long = "Amundi Index Solutions - Amundi MSCI World Swap UCITS ETF EUR Acc"
    assert recherche.short_name(long) == "Amundi MSCI World Swap UCITS ETF EUR Acc"
    assert recherche.short_name("LVMH Moët Hennessy - Louis Vuitton") == (
        "LVMH Moët Hennessy - Louis Vuitton"
    )


def test_part_supplementaire_ne_change_pas_la_valeur_des_autres(accounts):
    """Sans valeur saisie, le prix de revient ajouté ne devient pas la valeur d'une part."""
    first = {"account_id": accounts["assurance_vie"], "invested": "8000"}
    asset_id = client.post("/api/assets", json={**FUND, "holding": first}).json()["id"]
    body = {"account_id": accounts["assurance_vie"], "value": "5000", "invested": "4000"}
    assert client.post(f"/api/assets/{asset_id}/holding", json=body).status_code == 201
    with db.connection() as conn:
        unit = valuations.unit_on(conn, asset_id, TODAY)
        assert unit * valuations.quantity_on(conn, asset_id, TODAY) == 13000


def test_taux_trop_ancien_refuse(accounts):
    share = {"name": "Société US", "asset_class": "action", "ticker": "SOCU", "currency": "USD"}
    old = (TODAY - timedelta(days=40)).isoformat()
    with db.connection() as conn:
        conn.execute("INSERT INTO fx_rate VALUES (?, 'USD', '1.25')", (old,))
        account = repository.create_account(conn, "CTO", "cto", None, "EUR").id
    holding = {"account_id": account, "quantity": "4", "unit_price": "90", "in_euros": True}
    with new_client(httpx2.MockTransport(lambda r: httpx2.Response(503))) as fake:
        app.dependency_overrides[http_client] = lambda: fake
        try:
            res = client.post("/api/assets", json={**share, "holding": holding})
        finally:
            app.dependency_overrides.pop(http_client)
    assert res.status_code == 503
    assert client.get("/api/assets").json() == []


@pytest.mark.parametrize("field", ["ticker", "coingecko_id"])
@pytest.mark.parametrize(
    "text", ["0x" + "52908400" * 5, "FR76 0000 6000 0112 3456 7890 189"]
)  # inventés
def test_cours_d_une_adresse_jamais_demande(field, text):
    """Changer la devise relance la recherche du cours : l'adresse collée ne part pas."""
    sent = []
    with new_client(httpx2.MockTransport(lambda r: sent.append(r) or httpx2.Response(500))) as fake:
        app.dependency_overrides[http_client] = lambda: fake
        try:
            res = client.get("/api/quote", params={field: text, "currency": "USD"})
        finally:
            app.dependency_overrides.pop(http_client)
    assert (res.status_code, sent) == (422, [])
