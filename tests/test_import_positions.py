"""Import d'un relevé de positions à une date (D-165), sur des fichiers FICTIFS."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app.importers.csv_generique import guess_mapping, looks_like_positions, parse_position
from app.main import app

# Relevé fictif tel qu'en donne un courtier : pas de type, pas de date, une ligne d'espèces et
# une ligne de total.
RELEVE = """Libellé;ISIN;Quantité;PRU;Valorisation
ETF fictif;FR0000000001;12;48,50;660,00
Action fictive;FR0000000002;3;;90,00
Espèces;;;;150,00
Total;;;;900,00
"""
MAPPING = {"asset_name": 0, "asset": 1, "quantity": 2, "unit_price": 3, "amount": 4}
JOUR = date(2025, 6, 30)


def test_correspondance_devinee_et_relevé_reconnu():
    mapping = guess_mapping(RELEVE.splitlines()[0].split(";"))
    assert {k: v for k, v in mapping.items() if v is not None} == MAPPING
    assert looks_like_positions(mapping)
    with_type = guess_mapping(["Date", "Type", "ISIN", "Quantité", "Prix"])
    assert not looks_like_positions(with_type)


def test_ligne_de_positions():
    line = parse_position(2, ["ETF", "FR0000000001", "12", "48,50", "660"], MAPPING, JOUR)
    # Le PRU l'emporte sur la valorisation ; date du relevé, aucun frais.
    assert (line.op_type, line.op_date, line.quantity, line.unit_price, line.amount) == (
        "solde_initial", JOUR, D("12"), D("48.50"), None,
    )  # fmt: skip
    assert line.snapshot and line.fees == 0
    # Sans PRU : montant ÷ quantité (D-049).
    line = parse_position(3, ["A", "FR0000000002", "3", "", "90"], MAPPING, JOUR)
    assert line.unit_price == D("30")
    # Date de la ligne si la colonne existe.
    dated = {**MAPPING, "date": 5}
    line = parse_position(4, ["A", "X", "1", "10", "", "15/01/2024"], dated, JOUR)
    assert line.op_date == date(2024, 1, 15)
    # Ligne d'espèces et ligne de total : écartées, avec leur raison.
    assert parse_position(5, ["Espèces", "", "", "", "150"], MAPPING, JOUR).skip
    assert parse_position(6, ["Total", "", "", "", "900"], MAPPING, JOUR).skip
    # Valeur saisie : quantité absente, seul le montant (vérifié ensuite avec l'actif).
    line = parse_position(7, ["Fonds euros", "", "", "", "5000"], MAPPING, JOUR)
    assert (line.quantity, line.amount, line.error) == (None, D("5000"), None)


@pytest.mark.parametrize(
    ("row", "error"),
    [
        (["ETF", "FR0000000001", "0", "10", ""], "Quantité à zéro"),
        (["ETF", "FR0000000001", "", "", ""], "Quantité manquante"),
        (["ETF", "FR0000000001", "5", "", ""], "Prix de revient manquant"),
        (["", "", "5", "10", ""], "Actif manquant"),
    ],
)
def test_ligne_de_positions_incomplete(row, error):
    assert parse_position(2, row, MAPPING, JOUR).error.startswith(error)


@pytest.fixture
def client(db_file):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def pea(client):
    account = client.post("/api/accounts", json={"name": "PEA test", "kind": "pea"}).json()
    for name, isin in (("ETF fictif", "FR0000000001"), ("Action fictive", "FR0000000002")):
        client.post(
            "/api/assets",
            json={"name": name, "asset_class": "etf", "ticker": f"{isin}.pa", "isin": isin},
        )
    return account["id"]


def test_apercu_import_puis_releve_plus_recent(client, pea):
    body = {"account_id": pea, "text": RELEVE, "snapshot_date": "2025-06-30"}
    preview = client.post("/api/import/preview", json=body).json()
    assert preview["positions"] is True and preview["snapshot_date"] == "2025-06-30"
    assert preview["mapping"]["type"] is None
    assert [(r["line"], r["status"], r["op_type"]) for r in preview["rows"]] == [
        (2, "ok", "solde_initial"),
        (3, "ok", "solde_initial"),
    ]
    assert {i["reason"] for i in preview["ignored"]} == {
        "Espèces : à saisir dans le compte, pas comme une ligne",
        "Ligne de total",
    }
    assert client.post("/api/import", json=body).json()["imported"] == 2
    positions = {
        p["asset"]: (p["quantity"], p["pru"])
        for p in client.get("/api/portfolio").json()["positions"]
    }
    assert positions == {"ETF fictif": ("12", "48.5000"), "Action fictive": ("3", "30.0000")}
    ops = client.get("/api/operations").json()
    assert {o["op_date"] for o in ops} == {"2025-06-30"}

    # Même relevé : déjà importé. Relevé d'une autre date : déjà détenu, jamais doublé.
    again = client.post("/api/import/preview", json=body).json()
    assert again["counts"] == {"deja_importee": 2, "ignoree": 2}
    later = {**body, "snapshot_date": "2025-07-31"}
    later = client.post("/api/import/preview", json=later).json()
    assert later["counts"] == {"deja_detenue": 2, "ignoree": 2}
    assert "12 parts" in later["rows"][0]["message"]

    # Correspondance retenue (D-162) : reprise comme un relevé de positions.
    reprise = client.post("/api/import/preview", json={"account_id": pea, "text": RELEVE}).json()
    assert reprise["saved_mapping"] == "PEA test" and reprise["positions"] is True


def test_date_par_defaut_et_date_future(client, pea):
    body = {"account_id": pea, "text": RELEVE}
    preview = client.post("/api/import/preview", json=body).json()
    assert preview["snapshot_date"] == date.today().isoformat()
    future = (date.today() + timedelta(days=1)).isoformat()
    res = client.post("/api/import/preview", json={**body, "snapshot_date": future})
    assert res.status_code == 422


def test_mode_force(client, pea):
    # Lu comme des opérations, le relevé n'a pas de type : chaque ligne est en erreur.
    body = {"account_id": pea, "text": RELEVE, "positions": False}
    preview = client.post("/api/import/preview", json=body).json()
    assert preview["positions"] is False and preview["counts"] == {"erreur": 4}
    # Fichier d'opérations lu comme des positions : la colonne « type » est libérée.
    ops = "Date;Type;ISIN;Quantité;Prix\n03/01/2025;Achat;FR0000000001;10;50\n"
    body = {"account_id": pea, "text": ops, "positions": True}
    preview = client.post("/api/import/preview", json=body).json()
    assert preview["mapping"]["type"] is None
    [row] = preview["rows"]
    assert (row["op_date"], row["op_type"], row["status"]) == ("2025-01-03", "solde_initial", "ok")


def test_valeur_saisie_en_montant(client):
    av = client.post("/api/accounts", json={"name": "AV test", "kind": "assurance_vie"}).json()
    client.post("/api/assets", json={"name": "Fonds euros fictif", "asset_class": "fonds"})
    client.post(
        "/api/assets",
        json={"name": "UC fictive", "asset_class": "fonds", "ticker": "uc.pa"},
    )
    text = "Support;Quantité;Montant\nFonds euros fictif;;5 000,00\nUC fictive;;1 000,00\n"
    body = {"account_id": av["id"], "text": text, "snapshot_date": "2025-06-30"}
    preview = client.post("/api/import/preview", json=body).json()
    statuses = [(r["status"], r["message"]) for r in preview["rows"]]
    # Fonds euros : des parts à 1 € ; une UC cotée doit avoir sa quantité.
    assert statuses == [("ok", None), ("erreur", "Quantité manquante")]
    assert (preview["rows"][0]["quantity"], preview["rows"][0]["unit_price"]) == ("5000", "1")
    assert client.post("/api/import", json=body).json()["imported"] == 1
    [position] = client.get("/api/portfolio").json()["positions"]
    assert D(position["value"]) == D("5000")


def test_operations_au_type_non_reconnu_pas_lues_comme_positions():
    # Relecture des calculs : « Side » n'est pas un mot du type ; ventes en négatif, dates
    # différentes : ce sont des opérations, pas un relevé.
    header = ["Date", "Side", "Symbol", "Quantity", "Price"]
    mapping = guess_mapping(header)
    rows = [["03/01/2025", "Buy", "X", "5", "10"], ["10/01/2025", "Sell", "X", "-5", "12"]]
    assert not looks_like_positions(mapping, rows)
    assert not looks_like_positions(mapping, [["10/01/2025", "Sell", "X", "-5", "12"]])
    assert looks_like_positions(mapping, [["10/01/2025", "", "X", "5", "12"]] * 2)
    line = parse_position(2, ["X", "FR0000000001", "-5", "10", ""], MAPPING, JOUR)
    assert line.error.startswith("Nombre négatif")


def test_pru_arrondi_et_colonne_de_prix_de_revient():
    line = parse_position(2, ["X", "FR0000000001", "3", "", "1000"], MAPPING, JOUR)
    assert line.unit_price == D("333.33333333")  # 8 décimales, comme le formulaire (D-049)
    header = ["Libellé", "Quantité", "Cours", "Prix moyen d'achat", "Valorisation"]
    mapping = guess_mapping(header)
    assert mapping["unit_price"] == 2  # « Cours » d'abord...
    from app.importers.csv_generique import prefer_cost_column

    prefer_cost_column(header, mapping)
    assert mapping["unit_price"] == 3  # ... le prix de revient l'emporte pour un relevé


def test_especes_et_total_reconnus_sans_piege():
    assert parse_position(2, ["Espèces EUR", "", "", "", "10"], MAPPING, JOUR).skip
    # Une action nommée « Total » avec une quantité reste une ligne.
    line = parse_position(3, ["Total", "FR0000000003", "4", "50", ""], MAPPING, JOUR)
    assert (line.skip, line.error, line.quantity) == (None, None, D("4"))


def test_ligne_soldee_depuis_et_ligne_en_double(client, pea):
    etf = client.get("/api/assets").json()[0]["id"]
    for day, kind in (("2024-01-10", "achat"), ("2025-03-10", "vente")):
        client.post(
            "/api/operations",
            json={"account_id": pea, "asset_id": etf, "op_date": day, "op_type": kind,
                  "quantity": "4", "unit_price": "40"},
        )  # fmt: skip
    text = "ISIN;Quantité;PRU\nFR0000000001;4;40\nFR0000000002;10;50\nFR0000000002;10;50\n"
    body = {"account_id": pea, "text": text, "snapshot_date": "2024-06-30"}
    rows = client.post("/api/import/preview", json=body).json()["rows"]
    assert [(r["status"], r["message"]) for r in rows] == [
        ("deja_detenue", "Ce compte a déjà des opérations sur cet actif"),
        ("ok", None),
        ("deja_detenue", "Même actif plus haut dans le relevé"),
    ]
