"""Santé des données (D-164). Données FICTIVES, aucun réseau."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app import db, prices, repository, sante
from app.main import app
from app.models import Account, Asset, Operation
from app.providers import Price
from app.splits import Probable

LUNDI = date(2026, 11, 30)  # un lundi


def asset(id=1, name="Action fictive", category=None, cls="action", ticker="FAKE"):
    return Asset(id, name, cls, None, ticker, None, "EUR", category=category)


def account(id=1, kind="cto", cash="0", cash_date=None, name="CTO fictif"):
    return Account(id, name, kind, None, "EUR", D(cash), cash_date)


def op(id, kind, day=LUNDI, **kw):
    base = dict(
        account_id=1, asset_id=1, op_date=day, op_type=kind, quantity=D(1), unit_price=D(10),
        amount=None, fees=D(0), currency="EUR", note=None,
    )  # fmt: skip
    return Operation(id=id, **{**base, **kw})


# --- Jours ouvrés ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("since", "today", "expected"),
    [
        (date(2026, 11, 27), date(2026, 11, 30), 1),  # vendredi -> lundi : un jour ouvré
        (date(2026, 11, 27), date(2026, 11, 27), 0),
        (date(2026, 11, 27), date(2026, 11, 28), 0),  # samedi
        (date(2026, 11, 23), date(2026, 11, 30), 5),  # une semaine
        (date(2026, 11, 25), date(2026, 12, 2), 5),  # mercredi -> mercredi suivant
        (date(2026, 12, 2), date(2026, 11, 30), 0),  # date future
    ],
)
def test_jours_ouvres(since, today, expected):
    assert sante.business_days(since, today) == expected


# --- Contrôles purs --------------------------------------------------------------------------


def test_cours_perime_apres_trois_jours_ouvres():
    assets = [
        asset(1, "Récent"),
        asset(2, "Vieux"),
        asset(3, "Sans cours"),
        asset(4, "Fonds euros"),
    ]
    assets[3] = Asset(4, "Fonds euros", "fonds_euros", None, None, None, "EUR")  # valeur saisie
    last = {1: LUNDI - timedelta(days=3), 2: LUNDI - timedelta(days=8), 3: None, 4: None}
    points = sante.stale_prices(assets, last, LUNDI)
    # Jeudi -> lundi : 2 jours ouvrés (vendredi, lundi), pas d'alerte ; 8 jours : 5 ouvrés.
    assert {(p.subject, p.severity) for p in points} == {
        ("Vieux", "alerte"),
        ("Sans cours", "alerte"),
    }
    assert {p.asset_id for p in points} == {2, 3}  # la page ouvre la fiche de l'actif (D-198)


def test_taux_manquant_ou_trop_recent():
    series = {
        "USD": [(date(2025, 6, 2), D("1.1"))],
        "GBP": [(date(2024, 1, 2), D("0.85"))],
    }
    used = {"EUR": LUNDI, "USD": date(2025, 1, 10), "GBP": date(2024, 1, 5), "CHF": LUNDI}
    points = {p.subject: p for p in sante.missing_rates(used, series)}
    assert set(points) == {"USD", "CHF"}  # GBP : 3 jours d'écart seulement
    assert points["CHF"].severity == "alerte"
    assert points["USD"].severity == "info"
    assert "10/01/2025" in points["USD"].detail and "02/06/2025" in points["USD"].detail


def test_transfert_sans_arrivee_ni_destination():
    accounts = {1: account(1), 2: account(2, name="PEA fictif")}
    ops = [
        op(1, "transfert_sortant"),  # à signaler
        op(2, "transfert_sortant", to_account_id=2),  # arrive dans l'app
        op(3, "transfert_sortant", destination="Ledger"),  # sorti de l'app, dit
        op(
            4, "retrait", asset_id=None, quantity=None, unit_price=None, amount=D(100)
        ),  # à signaler
        op(5, "transfert_sortant", destination="  "),  # espaces seuls : sans destination
        op(6, "achat"),
    ]
    points = sante.transfers_without_arrival(ops, accounts)
    assert [p.label for p in points] == ["Transfert sortant", "Retrait", "Transfert sortant"]
    assert [p.operation_id for p in points] == [1, 4, 5]  # la page ouvre l'opération (D-198)


def test_echeance_en_retard_apres_sept_jours():
    items = [{"id": 1, "asset_id": 1}, {"id": 2, "asset_id": 1}, {"id": 3, "asset_id": 1}]
    dues = {
        1: [LUNDI - timedelta(days=7)],  # sept jours : encore dans les temps
        2: [LUNDI - timedelta(days=20), LUNDI - timedelta(days=5)],
        3: [],
    }
    [p] = sante.late_recurring(items, dues, {1: "ETF fictif"}, LUNDI)
    assert p.subject == "ETF fictif" and "2 échéances" in p.detail and "10/11/2026" in p.detail


def test_compte_a_rapprocher():
    accounts = [
        account(1, "cto", cash="10", cash_date=LUNDI - timedelta(days=30), name="Récent"),
        account(2, "cto", cash="10", cash_date=LUNDI - timedelta(days=120), name="Ancien"),
        account(3, "crypto", cash="5", cash_date=None, name="Jamais"),
        account(4, "cto", cash="0", cash_date=None, name="Vide"),
        account(5, "pea", cash="5", cash_date=None, name="PEA"),  # espèces déduites : hors contrôle
        account(6, "livret", cash="0", cash_date=None, name="Livret avec opérations"),
    ]
    points = sante.unreconciled(accounts, {6}, LUNDI)
    assert [p.subject for p in points] == ["Ancien", "Jamais", "Livret avec opérations"]
    assert {p.severity for p in points} == {"info"}


def test_division_probable():
    probable = Probable(1, date(2026, 5, 4), None, D("10"), D("1"))
    [p] = sante.probable_divisions([probable], {1: "Action fictive"})
    assert p.subject == "Action fictive" and "10 pour 1" in p.detail and "04/05/2026" in p.detail


# --- API ---------------------------------------------------------------------------------------


@pytest.fixture
def client(db_file):
    with TestClient(app) as c:
        yield c


def test_base_vide_rien_a_signaler(client):
    data = client.get("/api/sante").json()
    assert data["points"] == [] and data["alerts"] == 0 and data["infos"] == 0


def test_api_rassemble_les_controles(client, db_file):
    today = date.today()
    with db.connection() as conn:
        pea = repository.create_account(conn, "PEA fictif", "pea", None, "EUR")
        cto = repository.create_account(conn, "CTO fictif", "cto", None, "EUR")
        stock = repository.create_asset(conn, "Action fictive", "action", None, "FAKE", None, "USD")
        for kind, qty, price, acc in (
            ("achat", D(5), D(10), cto),
            ("solde_initial", D(1), D(5), pea),
        ):
            repository.create_operation(
                conn, acc.id, stock.id, today - timedelta(days=60), kind, qty, price, None,
                D(0), "USD", None,
            )  # fmt: skip
        repository.create_operation(  # retrait sans destination
            conn, pea.id, None, today - timedelta(days=10), "retrait", None, None, D(50), D(0),
            "EUR", None,
        )  # fmt: skip
        repository.save_recurring(  # démarré il y a 3 mois : échéances en attente
            conn, None, pea.id, stock.id, D(100), "mensuel", 5, today - timedelta(days=90), None
        )
        old = datetime.now(UTC) - timedelta(days=15)
        prices.save_price(conn, stock.id, Price(D(12), "USD", "yahoo", old))
        conn.commit()
    data = client.get("/api/sante").json()
    by_check = {}
    for p in data["points"]:
        by_check.setdefault(p["check"], []).append(p)
    assert set(by_check) >= {"cours", "taux", "transfert", "echeance"}
    assert "categorie" not in by_check  # une ligne sans catégorie n'est pas un défaut (D-198)
    for p in data["points"]:  # chaque point mène quelque part
        cible = p["operation_id"] or p["asset_id"] or p["account_id"] or p["card"]
        assert cible or p["check"] == "taux"
    assert by_check["taux"][0]["subject"] == "USD" and by_check["taux"][0]["severity"] == "alerte"
    assert by_check["cours"][0]["subject"] == "Action fictive"
    # Alertes d'abord, puis les points à noter ; les compteurs suivent la liste.
    ranks = [p["rank"] for p in data["points"]]
    assert ranks == sorted(ranks)
    assert data["alerts"] == sum(p["severity"] == "alerte" for p in data["points"])
    assert data["alerts"] + data["infos"] == len(data["points"])
    assert data["checked"] == today.isoformat()


def test_la_page_ne_sort_pas_du_poste(client):
    """Aucun appel réseau : le client HTTP de l'API est coupé dans ces tests, et la route ne s'en
    sert pas (elle ne dépend pas de `http_client`)."""
    import inspect

    from app.api import sante as routes

    assert "http_client" not in inspect.getsource(routes)
    assert client.get("/api/sante").status_code == 200


def test_compte_vide():
    """Un compte sans rien vaut 0 € : il est signalé, avec de quoi ouvrir sa fiche (D-195)."""
    accounts = [
        account(1, "livret", cash="0", cash_date=None, name="Livret vide"),
        account(2, "livret", cash="10", cash_date=LUNDI, name="Livret rempli"),
        account(3, "cto", cash="0", cash_date=LUNDI, name="CTO soldé"),
        replace(account(4, "pea", cash="0", cash_date=None, name="PEA"), deposits_before=D(5)),
    ]
    [p] = sante.empty_accounts(accounts, {3})
    assert (p.check, p.severity, p.subject, p.account_id) == ("vide", "info", "Livret vide", 1)
