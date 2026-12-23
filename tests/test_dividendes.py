"""Dividendes publiés, proposés à valider (D-171). Données FICTIVES, aucun réseau."""

import sqlite3
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import db, prices, repository
from app.dividends import Dividend, match, proposals
from app.main import app
from app.models import Operation
from app.portfolio import RateHistory
from app.splits import Split, adjust
from tests.conftest import fake_client

EX = date(2024, 6, 10)
TODAY = date(2024, 12, 31)


def op(id, day, kind, qty=None, amount=None, asset=1, account=1, **kw):
    return Operation(
        id=id, account_id=account, asset_id=asset, op_date=day, op_type=kind,
        quantity=D(qty) if qty else None, unit_price=D("100") if qty else None,
        amount=D(amount) if amount else None, fees=D(0), currency="EUR", note=None, **kw,
    )  # fmt: skip


def propose(ops, divs=None, splits=(), done=(), currency="EUR", rates=None):
    divs = divs or [Dividend(1, EX, D("7.5"), "EUR")]
    fx = RateHistory(rates or {"EUR": D(1)}, {})
    return proposals(divs, ops, splits, done, {1: currency}, fx, TODAY)


# --- Calcul -----------------------------------------------------------------------------------


def test_part_d_une_fraction_d_action():
    [p] = propose([op(1, date(2024, 1, 2), "achat", "0.35")])
    assert (p.quantity, p.amount) == (D("0.35"), D("2.63"))  # 0,35 × 7,50 = 2,625


def test_quantite_de_la_veille_du_detachement():
    """Acheté le jour même : pas de droit au dividende. Vendu le jour même : le droit reste."""
    ops = [
        op(1, date(2024, 1, 2), "achat", "10"),
        op(2, EX, "achat", "5"),
        op(3, EX, "vente", "12"),
    ]
    assert [p.quantity for p in propose(ops)] == [D(10)]
    assert propose([op(1, EX, "achat", "10")]) == []
    sold = [op(1, date(2024, 1, 2), "achat", "10"), op(2, EX - timedelta(days=1), "vente", "10")]
    assert propose(sold) == []


def test_un_compte_une_proposition_transfert_compris():
    ops = [
        op(1, date(2024, 1, 2), "achat", "10"),
        op(2, date(2024, 1, 2), "achat", "4", account=2),
        op(3, date(2024, 3, 1), "transfert_sortant", "3", to_account_id=2),
    ]
    assert {p.account_id: p.quantity for p in propose(ops)} == {1: D(7), 2: D(7)}


def test_devise_convertie_ou_montant_a_saisir():
    ops = [op(1, date(2024, 1, 2), "achat", "10")]
    usd = [Dividend(1, EX, D("1"), "USD")]
    assert propose(ops, usd, rates={"EUR": D(1), "USD": D("1.25")})[0].amount == D("8.00")
    assert propose(ops, usd)[0].amount is None


def test_division_ajustee_ou_en_attente():
    """10 actions, puis 11 pour 10 après le détachement : Yahoo donne 3,70 ÷ 1,1 par action."""
    ops = [op(1, date(2024, 1, 2), "achat", "10")]
    divs = [Dividend(1, EX, D("3.363636"), "EUR")]
    applied = Split(1, 1, date(2024, 7, 1), D(11), D(10), "appliquee")
    [p] = propose(adjust(ops, [applied]), divs, [applied])
    assert (p.amount, p.split_pending) == (D("37.00"), False)
    [p] = propose(ops, divs, [Split(1, 1, date(2024, 7, 1), D(11), D(10), "proposee")])
    assert p.split_pending
    # Avant le détachement mais après l'achat : les 10 actions saisies en font 11 ce jour-là.
    [p] = propose(ops, divs, [Split(1, 1, date(2024, 2, 1), D(11), D(10), "proposee")])
    assert p.split_pending
    # Avant le premier achat : sans effet, et jamais montrée dans Gérer.
    [p] = propose(ops, divs, [Split(1, 1, date(2023, 2, 1), D(11), D(10), "proposee")])
    assert not p.split_pending


def test_deja_saisi_n_est_pas_repropose():
    ops = [op(1, date(2024, 1, 2), "achat", "10")]
    assert propose([*ops, op(2, date(2024, 7, 20), "dividende", amount="70")]) == []  # versé après
    assert len(propose([*ops, op(2, date(2024, 2, 1), "dividende", amount="70")])) == 1  # autre
    other = op(2, date(2024, 6, 12), "dividende", amount="70", account=2)
    assert len(propose([*ops, other])) == 1  # reçu sur un autre compte
    assert propose(ops, done=[(1, 1, EX, None)]) == []


def test_detachement_deplace_par_yahoo_reste_traite():
    ops = [op(1, date(2024, 1, 2), "achat", "10"), op(2, EX, "dividende", amount="75")]
    day = EX - timedelta(days=1)
    assert propose(ops, done=[(1, 1, day, 2)]) == []
    assert propose(ops[:1], done=[(1, 1, day, None)]) == []
    # Ancien détachement introuvable : l'opération compte comme une saisie.
    assert propose(ops, done=[(1, 1, date(2024, 5, 2), 2)]) == []


def test_rapprochement_un_pour_un():
    monthly = [date(2024, 1, 30), date(2024, 2, 27), date(2024, 3, 28)]
    paid = [date(2024, 2, 15), date(2024, 3, 15), date(2024, 4, 15)]
    assert match(monthly, paid) == monthly
    # Versé après le détachement suivant : les deux restent couverts.
    assert set(match(monthly[:2], [date(2024, 2, 28), date(2024, 3, 15)])) == set(monthly[:2])
    assert match(monthly, [date(2023, 12, 1)]) == [None]
    assert match([EX], [EX - timedelta(days=2)]) == [EX]  # daté un peu trop tôt


# --- Yahoo et cache ----------------------------------------------------------------------------


def stamp(day):
    return int(datetime(day.year, day.month, day.day, 9, tzinfo=UTC).timestamp())


class FakeYahoo:
    def __init__(self, divs, currency="EUR"):
        self.divs, self.currency, self.requests = divs, currency, []

    def __call__(self, request):
        self.requests.append(request)
        start = int(request.url.params["period1"])
        events = {
            str(stamp(d)): {"date": stamp(d), "amount": a}
            for d, a in self.divs.items()
            if stamp(d) >= start
        }
        result = {
            "meta": {"currency": self.currency, "gmtoffset": 0},
            "timestamp": [stamp(date(2024, 12, 30))],
            "indicators": {"quote": [{"close": [100.0]}]},
            "events": {"dividends": events | {"x": {"date": "?"}}},
        }
        return httpx2.Response(200, json={"chart": {"result": [result]}})


@pytest.fixture
def conn(db_file):
    db.init_db()
    with db.connect() as c:
        yield c
    c.close()


def update(conn, asset, server, today=TODAY, start=date(2024, 1, 2)):
    prices.update_history(conn, [(asset, start)], fake_client(server), today=today)
    return [(d.ex_date, d.amount, d.currency) for d in repository.list_dividends(conn)]


def test_cotation_en_pence(conn):
    stock = repository.create_asset(conn, "Action fictive", "action", None, "FAKE.L", None, "GBP")
    server = FakeYahoo({EX: 30.07}, currency="GBp")
    assert update(conn, stock, server) == [(EX, D("0.3007"), "GBP")]


def test_base_existante_redemandee_une_seule_fois(conn):
    """Clôtures déjà en cache, dividendes jamais demandés : tout l'historique, une fois."""
    stock = repository.create_asset(conn, "Action fictive", "action", None, "FAKE", None, "EUR")
    conn.execute(
        "INSERT INTO price_history (asset_id, price_date, close, currency, source)"
        " VALUES (?, '2023-01-02', '100', 'EUR', 'yahoo'),"
        " (?, '2024-12-30', '100', 'EUR', 'yahoo')",
        (stock.id, stock.id),
    )
    server = FakeYahoo({EX: 7.5})
    assert update(conn, stock, server) == [(EX, D("7.5"), "EUR")]
    # Le lendemain : les derniers jours seulement, et le dividende connu reste.
    server.divs = {}
    assert len(update(conn, stock, server, today=TODAY + timedelta(days=1))) == 1
    first, second = (int(r.url.params["period1"]) for r in server.requests)
    assert second > first
    # Ticker corrigé : les dividendes de l'ancien titre partent.
    repository.update_asset(conn, stock.id, "Action", "action", None, "AUTRE", None, "EUR")
    assert repository.list_dividends(conn) == []
    assert conn.execute("SELECT count(*) FROM dividend_check").fetchone()[0] == 0


def test_migration_v26(db_file):
    db.init_db()
    with sqlite3.connect(db_file) as c:
        for table in ("dividend_check", "dividend_done", "dividend"):
            c.execute(f"DROP TABLE {table}")
        c.execute("INSERT INTO account (id, name, kind) VALUES (1, 'CTO fictif', 'cto')")
        c.execute(
            "INSERT INTO asset (id, name, asset_class, ticker, currency)"
            " VALUES (1, 'Action fictive', 'action', 'FAKE', 'EUR')"
        )
        c.execute(
            "INSERT INTO operation (account_id, asset_id, op_date, op_type, amount, currency)"
            " VALUES (1, 1, '2024-06-12', 'dividende', '70', 'EUR')"
        )
        c.execute("PRAGMA user_version = 25")
    c.close()
    assert db.migrate() == (25, db.SCHEMA_VERSION)
    with db.connection() as c:
        assert c.execute("SELECT amount FROM operation").fetchone()[0] == "70"
        assert repository.list_dividends(c) == repository.list_dividends_done(c) == []


# --- API --------------------------------------------------------------------------------------


@pytest.fixture
def client(db_file):
    with TestClient(app) as c:
        yield c


def setup_line(client, kind="cto", cash="500"):
    account = client.post(
        "/api/accounts", json={"name": "Compte fictif", "kind": kind, "cash": cash}
    ).json()
    asset = client.post(
        "/api/assets", json={"name": "Action fictive", "asset_class": "action", "ticker": "FAKE"}
    ).json()
    buy = {
        "account_id": account["id"], "asset_id": asset["id"], "op_type": "achat",
        "op_date": "2024-01-02", "quantity": "10", "unit_price": "1", "fees": "0",
    }  # fmt: skip
    assert client.post("/api/operations", json=buy).status_code == 201
    with db.connection() as conn:
        conn.execute("INSERT INTO dividend VALUES (?, ?, '7.5', 'EUR')", (asset["id"], str(EX)))
    return account, asset


def key(p):
    return {k: p[k] for k in ("asset_id", "account_id", "ex_date")}


def cash_of(client):
    return D(client.get("/api/accounts").json()[0]["cash"])


def test_valider_corriger_supprimer(client):
    setup_line(client)
    before = cash_of(client)
    [p] = client.get("/api/dividends").json()["pending"]
    assert (p["amount"], p["quantity"], p["per_share"]) == ("75.00", "10", "7.5")
    item = {**key(p), "op_date": "2024-06-12", "amount": "63.75", "tax_withheld": "11.25"}
    early = {**item, "op_date": "2024-06-01"}
    assert client.post("/api/dividends/confirm", json={"items": [early]}).status_code == 422
    # Deux fois le même : rien n'est enregistré.
    twice = client.post("/api/dividends/confirm", json={"items": [item, item]})
    assert twice.status_code == 409
    assert client.post("/api/dividends/confirm", json={"items": [item]}).status_code == 201
    assert client.post("/api/dividends/confirm", json={"items": [item]}).status_code == 409
    saved = [o for o in client.get("/api/operations").json() if o["op_type"] == "dividende"]
    assert [(o["amount"], o["tax_withheld"], o["op_date"]) for o in saved] == [
        ("63.75", "11.25", "2024-06-12")
    ]
    assert client.get("/api/dividends").json() == {"pending": [], "skipped": 0}
    # Solde d'espèces saisi aujourd'hui : un dividende de 2024 y est déjà.
    assert cash_of(client) == before
    # Opération supprimée : la proposition revient.
    assert client.delete(f"/api/operations/{saved[0]['id']}").status_code in (200, 204)
    assert len(client.get("/api/dividends").json()["pending"]) == 1


def test_especes_d_un_pea_calculees(client):
    """PEA : espèces déduites de toutes les opérations (D-062), le dividende s'y ajoute."""
    setup_line(client, kind="pea")
    before = cash_of(client)
    [p] = client.get("/api/dividends").json()["pending"]
    item = {**key(p), "op_date": "2024-06-12", "amount": "75"}
    assert client.post("/api/dividends/confirm", json={"items": [item]}).status_code == 201
    assert cash_of(client) == before + 75


def test_ignorer_puis_revoir(client):
    setup_line(client)
    [p] = client.get("/api/dividends").json()["pending"]
    assert client.post("/api/dividends/skip", json={"items": [key(p)]}).status_code == 204
    assert client.get("/api/dividends").json() == {"pending": [], "skipped": 1}
    assert client.delete("/api/dividends/skipped").json() == {"count": 1}
    assert len(client.get("/api/dividends").json()["pending"]) == 1


def test_division_en_attente_bloque_la_validation(client):
    _, asset = setup_line(client)
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO split (asset_id, split_date, to_shares, from_shares, status, source)"
            " VALUES (?, '2024-07-01', '2', '1', 'proposee', 'yahoo')",
            (asset["id"],),
        )
    [p] = client.get("/api/dividends").json()["pending"]
    assert p["split_pending"]
    item = {**key(p), "op_date": "2024-06-12", "amount": "75"}
    assert client.post("/api/dividends/confirm", json={"items": [item]}).status_code == 409


def preview(client, account, *lines):
    text = "\n".join(["Date;Type;Actif;Montant", *lines])
    body = {"account_id": account["id"], "text": text, "profile": "generique"}
    rows = client.post("/api/import/preview", json=body).json()["rows"]
    return [r["status"] for r in rows]


def test_releve_importe_apres_validation(client):
    """Le relevé cite le dividende net, deux semaines plus tard : il ne compte pas deux fois. Un
    second versement, que Yahoo ne publie pas, reste importable."""
    account, _ = setup_line(client)
    [p] = client.get("/api/dividends").json()["pending"]
    item = {**key(p), "op_date": str(EX), "amount": "75"}
    assert client.post("/api/dividends/confirm", json={"items": [item]}).status_code == 201
    lines = ["24/06/2024;Dividende;Action fictive;63,75", "01/08/2024;Dividende;Action fictive;40"]
    assert preview(client, account, *lines) == ["deja_saisie", "ok"]


def test_releve_versement_apres_le_detachement_suivant(client):
    """Validé au 20/07, après le détachement suivant (15/07) : la même ligne est reconnue, celle
    du suivant reste à importer ; même sans dividendes connus (ticker changé)."""
    account, asset = setup_line(client)
    with db.connection() as conn:
        conn.execute("INSERT INTO dividend VALUES (?, '2024-07-15', '4', 'EUR')", (asset["id"],))
    p = next(x for x in client.get("/api/dividends").json()["pending"] if x["ex_date"] == str(EX))
    item = {**key(p), "op_date": "2024-07-20", "amount": "75"}
    assert client.post("/api/dividends/confirm", json={"items": [item]}).status_code == 201
    lines = ["20/07/2024;Dividende;Action fictive;75", "05/08/2024;Dividende;Action fictive;40"]
    assert preview(client, account, *lines) == ["deja_saisie", "ok"]
    with db.connection() as conn:
        conn.execute("DELETE FROM dividend")
    assert preview(client, account, lines[0]) == ["deja_saisie"]


def test_operation_validee_puis_passee_sur_un_autre_compte(client):
    """Corrigée vers un autre compte, elle y est rapprochée ; le premier est reproposé."""
    account, asset = setup_line(client)
    other = client.post(
        "/api/accounts", json={"name": "Autre fictif", "kind": "cto", "cash": "0"}
    ).json()
    with db.connection() as conn:
        repository.create_operation(
            conn, other["id"], asset["id"], date(2024, 1, 2), "achat", D(10), D(1), None, D(0),
            "EUR", None,
        )  # fmt: skip
    p = next(
        x
        for x in client.get("/api/dividends").json()["pending"]
        if x["account_id"] == account["id"]
    )
    item = {**key(p), "op_date": "2024-06-12", "amount": "75"}
    client.post("/api/dividends/confirm", json={"items": [item]})
    with db.connection() as conn:
        o = next(o for o in repository.list_operations(conn) if o.op_type == "dividende")
        repository.update_operation(
            conn, o.id, other["id"], o.asset_id, o.op_date, o.op_type, None, None, o.amount,
            o.fees, o.currency, o.note,
        )  # fmt: skip
        assert repository.get_operation(conn, o.id).source == "manuel"
    pending = client.get("/api/dividends").json()["pending"]
    assert [x["account_id"] for x in pending] == [account["id"]]


def test_compte_deplace_garde_ce_qui_est_traite(client):
    account, asset = setup_line(client)
    [p] = client.get("/api/dividends").json()["pending"]
    client.post("/api/dividends/skip", json={"items": [key(p)]})
    with db.connection() as conn:
        other = repository.create_account(conn, "Autre fictif", "cto", None, "EUR")
        repository.remove_with_operations(conn, "account_id", account["id"], other.id)
        assert repository.list_dividends_done(conn) == [(asset["id"], other.id, EX, None)]
    assert client.get("/api/dividends").json()["pending"] == []
