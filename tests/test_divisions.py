"""Divisions et regroupements d'actions (D-163). Données FICTIVES, aucun réseau."""

import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal as D

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import db, prices, repository, splits
from app.main import app
from app.models import Operation
from app.portfolio import PositionError, compute_positions, replay_cash
from app.providers import yahoo
from tests.conftest import fake_client

ACHAT = date(2024, 3, 1)
DIVISION = date(2024, 6, 10)


def op(id, day, kind, qty, price, fees="0", asset=1, account=1):
    return Operation(
        id=id, account_id=account, asset_id=asset, op_date=day, op_type=kind,
        quantity=D(qty), unit_price=D(price), amount=None, fees=D(fees), currency="EUR", note=None,
    )  # fmt: skip


def split(day=DIVISION, to="10", frm="1", status="appliquee", asset=1):
    return splits.Split(None, asset, day, D(to), D(frm), status)


def test_division_ajuste_quantite_et_prix_sans_toucher_au_cout():
    ops = [
        op(1, ACHAT, "achat", "10", "1000", fees="5"),
        op(2, DIVISION, "achat", "5", "100"),  # le jour même : déjà en actions nouvelles
        op(3, date(2024, 7, 1), "vente", "60", "110", fees="2"),
    ]
    # Sans la division, la vente de 60 actions est impossible (15 détenues).
    with pytest.raises(PositionError):
        compute_positions(ops)
    adjusted = splits.adjust(ops, [split()])
    assert [(o.quantity, o.unit_price) for o in adjusted] == [
        (D("100"), D("100")),
        (D("5"), D("100")),
        (D("60"), D("110")),
    ]
    [pos] = compute_positions(adjusted)
    # 10 000 + 5 de frais pour 100 actions, puis 500 pour 5 : 10 505 pour 105, 45 restent.
    assert pos.quantity == D("45")
    assert pos.cost == D("10505") * 45 / 105
    # Montants et espèces identiques : la division n'est ni un achat ni une vente.
    assert [o.quantity * o.unit_price for o in adjusted] == [o.quantity * o.unit_price for o in ops]
    # Espèces d'un PEA rejouées (D-062) : 20 000 versés, mêmes espèces avec ou sans division.
    assert replay_cash(D("20000"), "EUR", adjusted[:2]) == replay_cash(D("20000"), "EUR", ops[:2])


def test_regroupement_et_rapport_trois_pour_deux():
    ops = [op(1, ACHAT, "achat", "150", "2"), op(2, date(2024, 1, 2), "achat", "3", "10", asset=2)]
    adjusted = splits.adjust(ops, [split(to="1", frm="10"), split(to="3", frm="2", asset=2)])
    assert (adjusted[0].quantity, adjusted[0].unit_price) == (D("15"), D("20"))
    assert adjusted[1].quantity == D("4.5")
    # 10 ÷ 1,5 n'est pas exact : l'écart reste infime (28 chiffres significatifs).
    assert abs(adjusted[1].quantity * adjusted[1].unit_price - D("30")) < D("1E-20")


def test_division_proposee_ou_ignoree_sans_effet():
    ops = [op(1, ACHAT, "achat", "10", "1000")]
    for status in ("proposee", "ignoree"):
        assert splits.adjust(ops, [split(status=status)]) == ops
    # Deux divisions successives se cumulent pour une opération d'avant les deux.
    both = [split(), split(day=date(2025, 1, 2), to="2")]
    assert splits.adjust(ops, both)[0].quantity == D("200")
    assert splits.factor_before(both, 1, date(2024, 12, 1)) == D("2")


def test_nice_ratio():
    assert splits.nice_ratio(D("9.4")) == (D(10), D(1))
    assert splits.nice_ratio(D("0.105")) == (D(1), D(10))
    assert splits.nice_ratio(D("1.52")) == (D(3), D(2))
    assert splits.nice_ratio(D("1.25")) is None  # ni division courante ni même prix
    assert splits.nice_ratio(D("6.9")) is None


def eur(amount, currency, day):
    return amount if currency == "EUR" else None


def closes(*pairs):
    return {1: [(d, D(c), "EUR") for d, c in pairs]}


def test_division_probable_d_apres_les_prix_saisis():
    ops = [
        op(1, ACHAT, "achat", "10", "1010"),  # clôture ajustée de ce jour : 100
        op(2, date(2024, 5, 2), "achat", "2", "1180"),
        op(3, date(2024, 8, 1), "achat", "4", "121"),
    ]
    history = closes((ACHAT, "100"), (date(2024, 5, 2), "120"), (date(2024, 8, 1), "120"))
    [p] = splits.probable_splits(ops, history, [], eur)
    assert (p.asset_id, p.after, p.before, p.to_shares, p.from_shares) == (
        1,
        date(2024, 5, 2),
        date(2024, 8, 1),
        D(10),
        D(1),
    )
    assert p.earliest == date(2024, 5, 3)
    # Une fois la division connue (appliquée, ignorée ou proposée par Yahoo), plus rien.
    for status in ("appliquee", "ignoree", "proposee"):
        assert splits.probable_splits(ops, history, [split(status=status)], eur) == []
    # Prix cohérents, cours sans historique ou en autre devise : rien n'est deviné.
    assert splits.probable_splits(ops[2:], history, [], eur) == []
    assert splits.probable_splits(ops, {}, [], eur) == []
    usd = {1: [(d, c, "USD") for d, c, _ in history[1]]}
    assert splits.probable_splits(ops, usd, [], eur) == []


def test_division_probable_sans_operation_apres():
    ops = [op(1, ACHAT, "achat", "10", "48")]  # regroupement 1 pour 10 : clôture ajustée 480
    [p] = splits.probable_splits(ops, closes((date(2024, 2, 28), "480")), [], eur)
    assert (p.before, p.to_shares, p.from_shares) == (None, D(1), D(10))


def test_propositions_utiles_seulement():
    yahoo_split = splits.Split(7, 1, DIVISION, D(10), D(1), "proposee", "yahoo")
    assert splits.pending([yahoo_split], {1: ACHAT}) == [yahoo_split]
    assert splits.pending([yahoo_split], {1: DIVISION}) == []  # rien avant : rien à ajuster
    assert splits.pending([yahoo_split], {}) == []


# --- Yahoo : divisions lues avec l'historique, cache redemandé --------------------------------


def stamp(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 13, 30, tzinfo=UTC).timestamp())


class FakeYahoo:
    def __init__(self, closes, events=None):
        self.closes, self.events, self.requests = closes, events or {}, []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        days = sorted(self.closes)
        result = {
            "meta": {"currency": "USD", "gmtoffset": -14400, "regularMarketPrice": 1.0},
            "timestamp": [stamp(d) for d in days],
            "indicators": {"quote": [{"close": [self.closes[d] for d in days]}]},
        }
        if self.events:
            result["events"] = {"splits": self.events}
        return httpx2.Response(200, json={"chart": {"result": [result]}})


def yahoo_split(day, num, den):
    return {str(stamp(day)): {"date": stamp(day), "numerator": num, "denominator": den}}


def test_yahoo_lit_les_divisions():
    events = yahoo_split(DIVISION, 10, 1) | {"x": {"date": "?", "numerator": 1}}
    server = FakeYahoo({DIVISION: 120.0}, events)
    _, closes_, found, _ = yahoo.get_history_and_events(
        fake_client(server), "FAKE", date(2024, 1, 1), date(2024, 6, 30)
    )
    assert found == [(DIVISION, D(10), D(1))]  # l'entrée illisible est laissée de côté
    assert closes_ == [(DIVISION, D("120.0"))]
    assert server.requests[0].url.params["events"] == "div,split"


@pytest.fixture
def conn(db_file):
    db.init_db()
    with db.connect() as c:
        yield c
    c.close()


def test_historique_redemande_et_division_proposee(conn):
    stock = repository.create_asset(conn, "Action fictive", "action", None, "FAKE", None, "USD")
    for day, close in ((date(2024, 6, 3), "1200"), (date(2024, 6, 7), "1210")):  # avant division
        conn.execute(
            "INSERT INTO price_history (asset_id, price_date, close, currency, source)"
            " VALUES (?, ?, ?, 'USD', 'yahoo')",
            (stock.id, day.isoformat(), close),
        )
    conn.execute("INSERT INTO dividend_check VALUES (?, '2024-01-01')", (stock.id,))
    # Après la division, Yahoo donne les clôtures d'avant divisées par 10.
    server = FakeYahoo(
        {date(2024, 6, 3): 120.0, date(2024, 6, 7): 121.0, DIVISION: 122.0},
        yahoo_split(DIVISION, 10, 1),
    )
    prices.update_history(
        conn, [(stock, date(2024, 6, 3))], fake_client(server), today=date(2024, 6, 11)
    )
    assert len(server.requests) == 2  # les derniers jours, puis tout l'historique
    history = dict((d, c) for d, c, _ in prices.load_history(conn, stock.id))
    assert history[date(2024, 6, 3)] == D("120.0")
    [s] = repository.list_splits(conn)
    assert (s.split_date, s.to_shares, s.from_shares, s.status, s.source) == (
        DIVISION,
        D(10),
        D(1),
        "proposee",
        "yahoo",
    )


# --- API --------------------------------------------------------------------------------------


@pytest.fixture
def client(db_file):
    with TestClient(app) as c:
        yield c


def setup_line(client):
    res = client.post("/api/accounts", json={"name": "CTO fictif", "kind": "cto", "cash": "0"})
    assert res.status_code == 201, res.text
    account = res.json()
    body = {"name": "Action fictive", "asset_class": "action", "ticker": "FAKE.PA"}
    res = client.post("/api/assets", json=body)
    assert res.status_code == 201, res.text
    asset = res.json()
    buy = {
        "account_id": account["id"], "asset_id": asset["id"], "op_type": "achat",
        "op_date": ACHAT.isoformat(), "quantity": "10", "unit_price": "1000", "fees": "0",
    }  # fmt: skip
    res = client.post("/api/operations", json=buy)
    assert res.status_code == 201, res.text
    sale = {**buy, "op_type": "vente", "op_date": "2024-07-01", "quantity": "60"}
    return account, asset, {**sale, "unit_price": "110"}


def test_api_saisie_d_une_division(client):
    account, asset, sale = setup_line(client)
    assert client.post("/api/operations", json=sale).status_code == 422  # 10 détenues
    body = {"asset_id": asset["id"], "split_date": DIVISION.isoformat(), "to_shares": "10"}
    res = client.post("/api/splits", json={**body, "from_shares": "1"})
    assert res.status_code == 201, res.text
    split_id = res.json()["id"]
    assert client.post("/api/splits", json={**body, "from_shares": "0"}).status_code == 422
    assert client.post("/api/operations", json=sale).status_code == 201
    # La liste garde la quantité saisie et donne celle d'aujourd'hui à côté.
    first = client.get("/api/operations").json()[0]
    assert (first["quantity"], first["split_quantity"], first["total"]) == ("10", "100", "10000.00")
    with db.connection() as conn:
        [pos] = compute_positions(repository.list_operations(conn))
    assert (pos.quantity, pos.cost) == (D("40"), D("4000"))
    out = client.get("/api/splits").json()
    assert [s["id"] for s in out["splits"]] == [split_id] and out["proposed"] == []
    # Retirer la division rendrait la vente impossible : refusé, rien ne change.
    assert client.delete(f"/api/splits/{split_id}").status_code == 422
    assert client.put(f"/api/splits/{split_id}", json={"status": "ignoree"}).status_code == 422
    assert len(client.get("/api/splits").json()["splits"]) == 1


def test_api_proposition_yahoo_appliquee_puis_ignoree(client):
    _, asset, _ = setup_line(client)
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO split (asset_id, split_date, to_shares, from_shares, status, source)"
            " VALUES (?, ?, '10', '1', 'proposee', 'yahoo')",
            (asset["id"], DIVISION.isoformat()),
        )
    [proposed] = client.get("/api/splits").json()["proposed"]
    res = client.put(f"/api/splits/{proposed['id']}", json={"status": "appliquee"})
    assert res.status_code == 200 and res.json()["status"] == "appliquee"
    assert client.get("/api/operations").json()[0]["split_quantity"] == "100"
    # Supprimer une division de Yahoo la garde « ignorée » : elle ne revient pas.
    assert client.delete(f"/api/splits/{proposed['id']}").status_code == 204
    out = client.get("/api/splits").json()
    assert out["proposed"] == [] and out["splits"][0]["status"] == "ignoree"
    assert "split_quantity" not in client.get("/api/operations").json()[0]
    assert client.put("/api/splits/999", json={"status": "appliquee"}).status_code == 404


def test_migration_v25_ajoute_la_table(db_file):
    db.init_db()
    with sqlite3.connect(db_file) as conn:
        conn.execute("DROP TABLE split")
        conn.execute("PRAGMA user_version = 24")
    assert db.migrate() == (24, db.SCHEMA_VERSION)
    with db.connection() as conn:
        assert conn.execute("SELECT count(*) FROM split").fetchone()[0] == 0


def test_regroupement_inexact_sans_poussiere():
    """1 pour 3 : 7/3 + 5/3 + 3/3 ne refait pas 15/3 en Decimal ; la vente de toute la ligne
    passe, et il ne reste pas de ligne fantôme."""
    ops = [
        op(1, ACHAT, "achat", "7", "10"),
        op(2, ACHAT, "achat", "5", "10"),
        op(3, ACHAT, "achat", "3", "10"),
        op(4, date(2024, 5, 2), "vente", "15", "12"),
        op(5, date(2024, 5, 3), "achat", "16", "10", asset=2),
        op(6, date(2024, 8, 1), "vente", "16", "70", asset=2),  # tout vendu
    ]
    regroupements = [split(to="1", frm="3"), split(day=date(2024, 9, 1), to="1", frm="7", asset=2)]
    assert compute_positions(splits.adjust(ops, regroupements)) == []


def test_nice_ratio_proches_de_un():
    assert splits.nice_ratio(D("1.333")) == (D(4), D(3))
    assert splits.nice_ratio(D("2.5")) == (D(5), D(2))
    assert splits.nice_ratio(D("1.18")) is None  # simple écart de cours


def test_solde_initial_ignore_par_la_detection():
    """Le prix d'un solde initial est un prix de revient moyen, pas le cours du jour."""
    ops = [op(1, ACHAT, "solde_initial", "10", "50"), op(2, date(2024, 5, 2), "achat", "1", "101")]
    history = closes((ACHAT, "100"), (date(2024, 5, 2), "100"))
    assert splits.probable_splits(ops, history, [], eur) == []


def test_division_depuis_le_dernier_jour_stocke_redemande_tout(conn):
    """Division 5 pour 4 (25 %) survenue depuis le dernier passage : l'historique est redemandé
    en entier même si l'écart ne dépasse pas le seuil."""
    stock = repository.create_asset(conn, "Action fictive", "action", None, "FAKE", None, "USD")
    conn.execute(
        "INSERT INTO price_history (asset_id, price_date, close, currency, source)"
        " VALUES (?, '2024-06-07', '125', 'USD', 'yahoo')",
        (stock.id,),
    )
    conn.execute("INSERT INTO dividend_check VALUES (?, '2024-01-01')", (stock.id,))
    server = FakeYahoo({date(2024, 6, 7): 100.0, DIVISION: 101.0}, yahoo_split(DIVISION, 5, 4))
    prices.update_history(
        conn, [(stock, date(2024, 6, 7))], fake_client(server), today=date(2024, 6, 11)
    )
    assert len(server.requests) == 2
    assert prices.load_history(conn, stock.id)[0][1] == D("100.0")


def test_appliquer_une_division_efface_le_cache_des_cours(conn):
    """Un cache rempli avant la division mêle clôtures brutes et ajustées : il est redemandé."""
    account = repository.create_account(conn, "CTO fictif", "cto", None, "EUR")
    stock = repository.create_asset(conn, "Action fictive", "action", None, "FAKE", None, "EUR")
    repository.create_operation(
        conn, account.id, stock.id, ACHAT, "achat", D("10"), D("1000"), None, D("0"), "EUR", None
    )
    conn.execute(
        "INSERT INTO price_history (asset_id, price_date, close, currency, source)"
        " VALUES (?, '2024-03-01', '1000', 'EUR', 'yahoo')",
        (stock.id,),
    )
    repository.save_split(conn, stock.id, DIVISION, D(10), D(1))
    assert prices.load_history(conn, stock.id) == []


def test_api_refuse_une_division_sur_une_valeur_saisie(client):
    res = client.post("/api/assets", json={"name": "Fonds euros fictif", "asset_class": "fonds"})
    body = {"asset_id": res.json()["id"], "split_date": "2024-06-10", "to_shares": "2"}
    assert client.post("/api/splits", json={**body, "from_shares": "1"}).status_code == 422
