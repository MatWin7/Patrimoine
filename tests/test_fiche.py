"""Repères d'un actif, chiffres clés d'une crypto et dividendes estimés (D-172)."""

import json
from datetime import date, timedelta
from decimal import Decimal as D

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import db, repository
from app.api.deps import http_client
from app.dividends import next_date, summarize
from app.main import app
from app.providers import new_client

TODAY = date(2026, 12, 23)


def paid(*backs, amount="1"):
    return [(TODAY - timedelta(days=b), D(amount)) for b in backs]


def test_rythmes():
    for step, name, count in ((30, "mensuel", 12), (91, "trimestriel", 4), (365, "annuel", 1)):
        s = summarize(paid(*range(20, 750, step)), TODAY)
        assert (s.rhythm, len(s.year)) == (name, count)
    # Deux acomptes inégalement espacés (4 puis 8 mois) : semestriel, deux versements par an.
    s = summarize(paid(20, 260, 385, 625), TODAY)
    assert s.rhythm == "semestriel" and s.yearly == 2


def test_dividende_annuel_verse_une_semaine_plus_tot_ou_plus_tard():
    """Les 12 derniers mois au calendrier en compteraient deux, ou aucun."""
    assert summarize(paid(3, 362), TODAY).yearly == 1
    assert summarize(paid(372, 737), TODAY).yearly == 1


def test_trois_par_an_et_versement_exceptionnel():
    """Ni un quatrième versement inventé, ni un versement ordinaire chassé par l'exceptionnel."""
    three = [
        (date(y, m, d), D(1)) for y in (2024, 2025, 2026) for m, d in ((1, 10), (4, 24), (8, 5))
    ]
    s = summarize(three, TODAY)
    assert s.yearly == 3 and next_date(s, TODAY) == date(2027, 1, 10)
    assert summarize(three, date(2027, 1, 5)).yearly == 3  # pas « arrêté » 5 jours avant
    quarters = [(date(y, m, 10), D(1)) for y in (2025, 2026) for m in (3, 6, 9, 12)]
    extra = [*quarters, (date(2026, 2, 5), D(5))]
    assert summarize(extra, TODAY).yearly == 9


def test_dividende_arrete_unique_ou_absent():
    assert summarize([], TODAY).last is None
    stopped = summarize(paid(300, 391, 482, 573), TODAY)
    assert stopped.rhythm == "trimestriel" and stopped.yearly == 0
    assert next_date(stopped, TODAY) is None
    alone = summarize(paid(30), TODAY)
    assert alone.rhythm is None and alone.yearly == 1
    assert next_date(alone, TODAY) == TODAY + timedelta(days=335)
    # Titre récent, deux trimestres connus : le prochain vient un trimestre après le dernier.
    young = summarize(paid(13, 104), TODAY)
    assert next_date(young, TODAY) == TODAY + timedelta(days=78)
    # À venir : pas compté tant que le jour n'est pas passé.
    assert summarize(paid(-5), TODAY).last is None


def coingecko(request: httpx2.Request) -> httpx2.Response:
    params = dict(request.url.params)
    if request.url.path.endswith("/search"):
        assert params == {"query": "FIC"}
        coins = [
            {"id": "autre-fic", "name": "Autre", "symbol": "FICX"},
            {"id": "jeton-fictif", "name": "Jeton fictif", "symbol": "FIC"},
            {"id": "<b>", "name": "Id refusé", "symbol": "FIC"},
        ]
        return httpx2.Response(200, content=json.dumps({"coins": coins}))
    assert params["vs_currency"] == "eur"
    if params["ids"] != "jeton-fictif":
        return httpx2.Response(200, content="[]")
    coin = {
        "id": "jeton-fictif", "name": "Jeton fictif", "current_price": 50, "market_cap": 1e21,
        "market_cap_rank": 3, "circulating_supply": 12.5, "max_supply": None,
        "ath": 200, "ath_date": "2025-10-06T18:57:42.558Z",
    }  # fmt: skip
    return httpx2.Response(200, content=json.dumps([coin]))


def test_api_crypto():
    transport = httpx2.MockTransport(coingecko)
    app.dependency_overrides[http_client] = lambda: new_client(transport)
    with TestClient(app) as c:
        coin = c.get("/api/coins/info", params={"q": "jeton-fictif"}).json()["coin"]
        assert coin["name"] == "Jeton fictif" and coin["rank"] == 3
        assert coin["from_ath_pct"] == "-75.00" and coin["ath_date"] == "2025-10-06"
        assert coin["market_cap"] == "1" + "0" * 21 and coin["max_supply"] is None
        res = c.get("/api/coins/info", params={"q": "FIC"}).json()
        assert res["coin"] is None
        assert [x["id"] for x in res["choices"]] == ["jeton-fictif", "autre-fic"]
        res = c.get("/api/coins/info", params={"q": "inconnu", "search": "false"}).json()
        assert res == {"coin": None, "choices": []}
        assert c.get("/api/coins/info", params={"q": "a/b"}).status_code == 422
    app.dependency_overrides.clear()


def test_estimation_et_reperes_sans_reseau():
    today = date.today()

    def refuse(request):
        raise AssertionError(f"requête inattendue : {request.url}")

    app.dependency_overrides[http_client] = lambda: new_client(httpx2.MockTransport(refuse))
    with TestClient(app) as c:
        with db.connection() as conn:
            acc = repository.create_account(conn, "CTO fictif", "cto", None, "EUR")
            asset = repository.create_asset(
                conn, "Action fictive", "action", None, "FAKE.PA", None, "EUR"
            )
            for back, close in ((500, "10"), (300, "30"), (100, "20"), (1, "25")):
                conn.execute(
                    "INSERT INTO price_history (asset_id, price_date, close, currency, source)"
                    " VALUES (?, ?, ?, 'EUR', 'yahoo')",
                    (asset.id, (today - timedelta(days=back)).isoformat(), close),
                )
            for back, amount in ((400, "0.4"), (35, "0.5")):
                conn.execute(
                    "INSERT INTO dividend (asset_id, ex_date, amount, currency)"
                    " VALUES (?, ?, ?, 'EUR')",
                    (asset.id, (today - timedelta(days=back)).isoformat(), amount),
                )
            conn.commit()
        body = {
            "account_id": acc.id, "asset_id": asset.id, "op_type": "achat",
            "op_date": (today - timedelta(days=20)).isoformat(),
            "quantity": "2.5", "unit_price": "20", "currency": "EUR",
        }  # fmt: skip
        assert c.post("/api/operations", json=body).status_code < 300
        facts = c.get(f"/api/assets/{asset.id}/facts").json()
        assert D(facts["low"]) == 20 and D(facts["high"]) == 30  # la clôture d'il y a 500 j sort
        assert facts["rhythm"] == "annuel" and facts["yield_pct"] == "2.00"
        # Aucun dividende reçu depuis l'achat : l'estimation suit la quantité d'aujourd'hui.
        [line] = c.get("/api/income").json()["forecast"]["lines"]
        assert line["amount"] == "1.25" and line["split_pending"] is False
        assert line["next_date"] == (today + timedelta(days=330)).isoformat()
        assert c.get("/api/assets/999/facts").status_code == 404
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "text",
    [
        "0x" + "ab12" * 10,
        "bc1q" + "0a1b2c3d" * 4,
        "7" + "FictifAdresse" * 3,
        "FR76 0000 0000 0000 0000 0000 000",
        "BE00000000000000",
    ],
)
def test_adresse_ou_iban_colle_ne_part_pas(text):
    def refuse(request):
        raise AssertionError(f"requête inattendue : {request.url}")

    app.dependency_overrides[http_client] = lambda: new_client(httpx2.MockTransport(refuse))
    with TestClient(app) as c:
        assert c.get("/api/coins/info", params={"q": text}).status_code == 422
        assert c.get("/api/tickers/info", params={"ticker": text}).status_code == 422
    app.dependency_overrides.clear()
