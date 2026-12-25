"""Le périmètre choisi dans Vue d'ensemble (financier, brut, net) suivi par la courbe, Performance,
Comparaison, Calendrier et Projection (D-197). Données FICTIVES."""

from datetime import date, timedelta
from decimal import Decimal as D

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import db, debts, defi, defi_sync, prices, repository
from app.api.debts import debts_series_eur, debts_total_eur
from app.api.deps import http_client
from app.main import app
from app.providers import new_client

SCOPES = ("financier", "brut", "net")
TODAY = date.today()


def _fill() -> None:
    with db.connection() as conn:

        def account(name, kind, cash=D("0")):
            return repository.create_account(conn, name, kind, None, "EUR", cash)

        def buy(acc, name, asset_class, price):
            asset = repository.create_asset(conn, name, asset_class, None, None, None, "EUR")
            repository.create_operation(
                conn, acc.id, asset.id, date(2024, 3, 1), "achat",
                D("1"), D(price), None, D("0"), "EUR", None,
            )  # fmt: skip

        buy(account("AV fictive", "assurance_vie"), "Fonds euros fictif", "fonds_euros", "1000")
        buy(account("Maison fictive", "immobilier"), "Appartement fictif", "immobilier", "200000")
        account("Livret fictif", "livret", D("5000"))
        buy(account("Banque fictive", "autre", D("3000")), "Pièces fictives", "or", "1500")


@pytest.fixture
def client(db_file):
    """Fonds euros 1 000 € en assurance-vie, appartement 200 000 €, livret 5 000 €, compte
    « Autre » 1 500 € d'or et 1 500 € d'espèces, prêt in fine de 50 000 €. Réseau coupé."""
    offline = httpx2.MockTransport(lambda r: httpx2.Response(503))
    with new_client(offline) as fake, TestClient(app) as c:
        app.dependency_overrides[http_client] = lambda: fake
        _fill()
        debt = {"name": "Prêt fictif", "kind": "immobilier", "principal": "50000",
                "start_date": "2024-06-01"}  # fmt: skip
        assert c.post("/api/debts", json=debt).status_code == 201
        yield c
        app.dependency_overrides.pop(http_client)


@pytest.mark.parametrize("scope", SCOPES)
def test_la_courbe_finit_au_chiffre_du_haut(client, scope):
    """Titres de la courbe + espèces du périmètre = grand chiffre ; Projection en part."""
    view = client.get(f"/api/portfolio?scope={scope}").json()
    last = client.get(f"/api/history?scope={scope}").json()["points"][-1]
    cash = D(view["totals"]["EUR"].get("cash", "0"))
    assert last["value"] == view["totals"]["EUR"]["value"]
    end = last["net"] if scope == "net" else last["value"]
    assert D(end) + cash == D(view["scopes"][scope])
    start = client.get(f"/api/projection?scope={scope}").json()["start_value"]
    assert start == view["scopes"][scope]


def test_dettes_au_fil_des_jours(client):
    points = {p["date"]: p for p in client.get("/api/history?scope=net").json()["points"]}
    assert points["2024-03-01"]["debts"] == "0.00"  # avant le prêt
    last = points[TODAY.isoformat()]
    assert (last["debts"], last["net"]) == ("50000.00", "152500.00")
    # Le gain reste celui des titres : une dette ne le change pas.
    assert last["gain"] == "0.00"
    for scope in ("brut", "financier"):
        last = client.get(f"/api/history?scope={scope}").json()["points"][-1]
        assert last["debts"] is None and last["net"] is None


def test_performance_sans_l_immobilier(client):
    def end(scope):
        return client.get(f"/api/performance?scope={scope}").json()["summary"]["end_value"]

    assert (end("financier"), end("brut"), end("net")) == ("2500.00", "202500.00", "202500.00")
    csv = client.get("/api/performance.csv?scope=financier&period=year").text
    assert "202500" not in csv and "2500,00" in csv
    bench = client.get("/api/benchmark?scope=financier&rate=2").json()
    assert bench["summary"]["portfolio_value"] == "2500.00"
    assert client.get("/api/calendar?scope=financier").status_code == 200
    assert client.get("/api/history?scope=autre").status_code == 422


def test_perimetre_et_filtre_ensemble(client):
    with db.connection() as conn:
        bank = next(a.id for a in repository.list_accounts(conn) if a.kind == "autre")
    params = {"scope": "financier", "exclude_account": bank}
    assert client.get("/api/history", params=params).json()["points"][-1]["value"] == "1000.00"
    assert client.get("/api/projection", params=params).json()["start_value"] == "1000.00"
    assert client.get("/api/portfolio?scope=financier").json()["filtered"] is False


def _ids(conn):
    accounts = {a.kind: a.id for a in repository.list_accounts(conn)}
    return accounts, {a.asset_class: a.id for a in repository.list_assets(conn)}


@pytest.mark.parametrize("way", ["sort", "entre"])
def test_transfert_a_cheval_sur_le_perimetre(client, way):
    """Un seul côté du transfert compte en financier : la courbe suit quand même le grand
    chiffre, sans gain ni perte."""
    with db.connection() as conn:
        accounts, assets = _ids(conn)
        cto = repository.create_account(conn, "CTO fictif", "cto", None, "EUR", D("0")).id
        source, dest = (cto, accounts["immobilier"])[:: 1 if way == "sort" else -1]
        for op_type, day in (("achat", 1), ("transfert_sortant", 20)):
            op = repository.create_operation(
                conn, source, assets["or"], date(2024, 3, day), op_type,
                D("10"), D("1500"), None, D("0"), "EUR", None,
            )  # fmt: skip
        repository.set_transfer(conn, op.id, dest, None)
    for scope in ("financier", "brut"):
        view = client.get(f"/api/portfolio?scope={scope}").json()
        points = client.get(f"/api/history?scope={scope}").json()["points"]
        assert points[-1]["value"] == view["totals"]["EUR"]["value"]
        assert points[-1]["gain"] == "0.00"
        summary = client.get(f"/api/performance?scope={scope}").json()["summary"]
        assert summary["end_value"] == points[-1]["value"]
        assert D(summary["gain"]) == 0


def test_droits_de_garde_d_un_compte_autre(client):
    """Le compte « Autre » porte de l'or compté : ses frais aussi. Pas ceux du livret."""

    def gain():
        return D(client.get("/api/performance?scope=financier").json()["summary"]["gain"])

    before = gain()
    with db.connection() as conn:
        accounts, _ = _ids(conn)
        for kind in ("autre", "livret"):
            repository.create_operation(
                conn, accounts[kind], None, date(2024, 9, 2), "frais",
                None, None, D("10"), D("0"), "EUR", None,
            )  # fmt: skip
    assert gain() == before - 10


def test_projection_nette_dette_fixe(client):
    """Dettes au-dessus des biens : un meilleur rendement ne donne jamais un pire résultat."""
    debt = {"name": "Prêt fictif 2", "kind": "autre", "principal": "900000",
            "start_date": "2024-06-01"}  # fmt: skip
    assert client.post("/api/debts", json=debt).status_code == 201
    data = client.get("/api/projection?scope=net&rates=0;2;8&years=1").json()
    flat, low, high = (D(s["final"]) for s in data["scenarios"])
    assert flat == D(data["start_value"]) < 0
    assert flat < low < high
    brut = client.get("/api/projection?scope=brut&rates=8&years=1").json()["scenarios"][0]
    assert high == D(brut["final"]) - 950000


def test_emprunt_aave_au_cours_de_chaque_jour(client, monkeypatch):
    """Jeton emprunté jamais acheté dans l'app : son historique de cours est demandé aussi, et
    chaque jour de la courbe nette prend la clôture de ce jour."""
    with db.connection() as conn:
        token = repository.create_asset(
            conn, "Jeton fictif", "crypto", None, None, "jeton-fictif", "EUR"
        )
        reserve = {"chain_id": 1, "chain_name": "Ethereum", "market": "0x" + "a" * 40,
                   "market_name": "M", "token": "0x" + "b" * 40, "symbol": "JTN"}  # fmt: skip
        borrow = defi_sync.create_borrow(conn, token.id, reserve)
        conn.execute(
            "INSERT INTO defi_borrow_flow (borrow_id, flow_date, quantity) VALUES (?, ?, '1')",
            (borrow.id, "2024-04-02"),
        )
        accounts, assets = _ids(conn)
        for day, close in (("2024-04-02", "1500"), ("2024-05-02", "3000")):
            repository.create_operation(  # la courbe a un point chaque jour d'opération
                conn, accounts["autre"], assets["or"], date.fromisoformat(day), "achat",
                D("1"), D("1500"), None, D("0"), "EUR", None,
            )  # fmt: skip
            conn.execute(
                "INSERT INTO price_history (asset_id, price_date, close, currency, source)"
                " VALUES (?, ?, ?, 'EUR', 'yahoo')",
                (token.id, day, close),
            )
    asked = []
    real = prices.update_history

    def spy(conn, wanted, *args, **kwargs):
        asked.extend((asset.id, first) for asset, first in wanted)
        return real(conn, wanted, *args, **kwargs)

    monkeypatch.setattr(prices, "update_history", spy)
    client.get("/api/history?scope=financier")
    assert (token.id, date(2024, 4, 2)) in asked
    points = {p["date"]: p for p in client.get("/api/history?scope=net").json()["points"]}
    assert (points["2024-04-02"]["debts"], points["2024-05-02"]["debts"]) == ("1500.00", "3000.00")


def test_emprunt_jamais_detenu_compte_partout(client):
    """Une seule clôture connue, aucun achat : même dette dans le grand chiffre et la courbe."""
    with db.connection() as conn:
        token = repository.create_asset(
            conn, "Jeton fictif", "crypto", None, None, "jeton-fictif", "EUR"
        )
        reserve = {"chain_id": 1, "chain_name": "Ethereum", "market": "0x" + "a" * 40,
                   "market_name": "M", "token": "0x" + "b" * 40, "symbol": "JTN"}  # fmt: skip
        borrow = defi_sync.create_borrow(conn, token.id, reserve)
        conn.execute(
            "INSERT INTO defi_borrow_flow (borrow_id, flow_date, quantity) VALUES (?, ?, '1')",
            (borrow.id, "2024-04-02"),
        )
        conn.execute(
            "INSERT INTO price_history (asset_id, price_date, close, currency, source)"
            " VALUES (?, '2024-05-02', '4000', 'EUR', 'yahoo')",
            (token.id,),
        )
    test_la_courbe_finit_au_chiffre_du_haut(client, "net")
    last = client.get("/api/history?scope=net").json()["points"][-1]
    assert last["debts"] == "54000.00"


def test_dette_en_devise_des_le_premier_chargement(client, monkeypatch):
    """Le taux d'une devise que seule une dette utilise est demandé avec le grand chiffre."""
    debt = {"name": "Prêt suisse fictif", "kind": "autre", "principal": "400",
            "start_date": "2024-06-01", "currency": "CHF"}  # fmt: skip
    assert client.post("/api/debts", json=debt).status_code == 201
    asked = set()
    real = prices.get_rates

    def spy(conn, currencies, *args, **kwargs):
        asked.update(currencies)
        return real(conn, currencies, *args, **kwargs)

    monkeypatch.setattr(prices, "get_rates", spy)
    client.get("/api/portfolio?scope=net")
    assert "CHF" in asked


def test_arrivee_sans_cloture_a_sa_valeur_estimee(client):
    """Titres entrés dans le financier par transfert : leur hausse d'avant n'est pas un gain."""
    with db.connection() as conn:
        accounts, _ = _ids(conn)
        cto = repository.create_account(conn, "CTO fictif", "cto", None, "EUR", D("0")).id
        asset = repository.create_asset(conn, "Titre fictif", "autre", None, None, None, "EUR")
        for op_type, day, price in (("achat", 1, "100"), ("transfert_sortant", 20, "150")):
            op = repository.create_operation(
                conn, accounts["immobilier"], asset.id, date(2024, 3, day), op_type,
                D("10"), D(price), None, D("0"), "EUR", None,
            )  # fmt: skip
        repository.set_transfer(conn, op.id, cto, None)
    data = client.get("/api/performance?scope=financier&period=day").json()
    flows = {p["first"]: p["flows"] for p in data["periods"]}
    assert flows["2024-03-20"] == "1500.00"


def test_serie_d_une_dette_comme_jour_par_jour():
    """Même résultat que `balance_at` : début, échéances, recalage, fin de prêt."""
    debt = debts.Debt(1, "Prêt", "conso", None, "EUR", D("12000"), D("0.03"), date(2023, 1, 31), 24)
    saved = {date(2023, 9, 10): D("7000"), date(2022, 1, 1): D("1")}
    days = [date(2022, 12, 1) + timedelta(days=i) for i in range(900)]
    assert debts.balance_series(debt, saved, days) == [
        debts.balance_at(debt, saved, d) for d in days
    ]
    endless = debts.Debt(2, "In fine", "autre", None, "EUR", D("500"), None, date(2023, 5, 1), None)
    saved = {date(2023, 8, 1): D("300")}
    assert debts.balance_series(endless, saved, days) == [
        debts.balance_at(endless, saved, d) for d in days
    ]


def test_estimation_jour_par_jour_comme_a_la_date():
    start = date(2024, 1, 1)
    flows = {start: D("100"), date(2024, 2, 1): D("-30")}
    rates = {start: D("0.05"), date(2024, 1, 20): D("0.08")}
    checks = {date(2024, 1, 25): D("101")}
    daily = {}
    defi.estimate(flows, rates, checks, date(2024, 3, 1), daily)
    for day in (start, date(2024, 1, 25), date(2024, 2, 1), date(2024, 3, 1)):
        assert daily[day] == defi.estimate(flows, rates, checks, day).balance


def test_demo_dettes_et_emprunt_aave(base_demo):
    """Dernier jour de la série = patrimoine net, emprunts Aave et prêts compris."""
    with db.connection() as conn:
        rates = {"EUR": D("1")}
        total = debts_total_eur(conn, rates, TODAY)
        series = debts_series_eur(conn, [date(2017, 1, 1), TODAY])
    assert series[0] == 0
    assert series[1] == total
