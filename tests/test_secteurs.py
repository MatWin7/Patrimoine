"""Exposition par secteur (D-159) : libellés reconnus, répartition devinée ou saisie, calcul,
lecture du fichier de l'émetteur, API, migration. Données FICTIVES."""

import sqlite3
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app import db, geo, secteurs
from app.importers.composition import parse_composition
from app.main import app
from app.models import Asset


def actif(name, cls="etf", id_=1, ticker="X.PA"):
    return Asset(id_, name, cls, None, ticker, None, "EUR")


@pytest.mark.parametrize(
    ("libelle", "cle"),
    [
        # GICS en anglais (SPDR, iShares), en français (Amundi), Yahoo, ICB (STOXX)
        ("Information Technology", "technologie"),
        ("Technologies de l'information", "technologie"),
        ("IT", "technologie"),
        ("Financials", "finance"),
        ("Financial Services", "finance"),
        ("Banks", "finance"),
        ("Health Care", "sante"),
        ("Healthcare", "sante"),
        ("Santé", "sante"),
        ("Consumer Discretionary", "conso-cyclique"),
        ("Consumer Cyclical", "conso-cyclique"),
        ("Consommation discrétionnaire", "conso-cyclique"),
        ("Consumer Staples", "conso-base"),
        ("Consumer Defensive", "conso-base"),
        ("Biens de consommation de base", "conso-base"),
        ("Communication Services", "communication"),
        ("Services de communication", "communication"),
        ("Telecommunications", "communication"),
        ("Energy", "energie"),
        ("Énergie", "energie"),
        ("Materials", "materiaux"),
        ("Basic Materials", "materiaux"),
        ("Chemicals", "materiaux"),
        ("Industrials", "industrie"),
        ("Industrial Goods and Services", "industrie"),
        ("Utilities", "services-publics"),
        ("Services aux collectivités", "services-publics"),
        ("Real Estate", "immobilier"),
        ("Immobilier", "immobilier"),
    ],
)
def test_libelles_reconnus(libelle, cle):
    assert secteurs.secteur(libelle) == cle


@pytest.mark.parametrize("libelle", ["", "Unassigned", "Consumer", "-"])
def test_libelle_inconnu(libelle):
    assert secteurs.secteur(libelle) is None


def test_modeles_coherents():
    for key, parts in secteurs.MODELES.items():
        assert key in geo.MODELES  # mêmes clés que les modèles de pays
        assert set(parts) <= secteurs.cles_valides()
        assert D(99) <= sum(parts.values()) <= D(100)


def test_devine():
    assert secteurs.devine(actif("Amundi MSCI World fictif"))[1] == secteurs.MODELES["msci-world"]
    # Un secteur dans le nom l'emporte sur l'indice.
    assert secteurs.devine(actif("MSCI World Health Care fictif")) == (
        "secteur du nom",
        {"sante": D(100)},
    )
    assert secteurs.devine(actif("CAC 40 fictif")) is None  # pas de modèle
    assert secteurs.devine(actif("Action fictive", "action")) is None  # Remplir ou saisie
    assert secteurs.devine(actif("Obligations MSCI World fictif")) is None


def test_en_actions():
    assert secteurs.en_actions(actif("Action fictive", "action"))
    assert secteurs.en_actions(actif("ETF Monde fictif"))
    assert not secteurs.en_actions(actif("ETF Euro Government Bond fictif"))
    assert not secteurs.en_actions(actif("Fonds monétaire fictif", "fonds"))
    for cls in ("crypto", "obligation", "fonds_euros", "scpi", "or", "immobilier", "autre"):
        assert not secteurs.en_actions(actif("Ligne fictive", cls))


def test_exposition():
    monde = actif("ETF MSCI World fictif", id_=1)
    action = actif("Action fictive", "action", id_=2)
    inconnu = actif("Fonds fictif", "fonds", id_=3)
    crypto = actif("Crypto fictive", "crypto", id_=4)
    lignes = [
        (monde, D(1000)),
        (action, D(500)),
        (inconnu, D(200)),
        (crypto, D(300)),
        (None, D(100)),  # espèces
        (action, D(0)),
    ]
    res = secteurs.exposition(lignes, {2: {"sante": D(60)}})
    assert res["actions"] == D(1700) and res["hors_actions"] == D(400)
    assert res["manquants"] == {"Fonds fictif": D(200)}
    assert res["devines"] == {"ETF MSCI World fictif": "indice MSCI World"}
    # Action saisie à 60 % : le reste (40 %) en « Autres ».
    assert res["secteurs"]["sante"] == D("104.30") + D(300)
    assert res["secteurs"][secteurs.AUTRES] == D(200) + D("0.10")  # modèle à 99,99 %
    assert sum(res["secteurs"].values()) == D(1500)


SECTEURS_CSV = b"""Ticker,Name,Sector,Asset Class,Weight (%),Location
AAA,ALPHA,Information Technology,Equity,50,United States
BBB,BETA,Health Care,Equity,30,France
CCC,GAMMA,Secteur inconnu,Equity,10,Japan
EUR,EUR CASH,Cash and/or Derivatives,Cash,10,-
"""


def test_fichier_avec_secteurs():
    found = parse_composition(SECTEURS_CSV)
    assert found.sectors == {"technologie": D("55.56"), "sante": D("33.33"), "autres": D("11.11")}
    # Sans colonne de secteur : rien.
    assert parse_composition(b"Name,Country,Weight\nA,France,60\nB,Italy,40\n").sectors == {}


# --- API ----------------------------------------------------------------------------------


@pytest.fixture
def client(db_file):
    with TestClient(app) as c:
        yield c


def test_api_saisie_et_exposition(client):
    cto = client.post("/api/accounts", json={"name": "CTO fictif", "kind": "cto"}).json()["id"]
    body = {"name": "Action fictive", "asset_class": "action", "ticker": "ACTF.PA"}
    asset = client.post("/api/assets", json=body).json()
    ref = client.get("/api/geo").json()
    assert ref["sectors"][0] == {"code": "energie", "name": "Énergie"}
    assert {t["key"] for t in ref["sector_templates"]} >= {"msci-world", "sp-500"}
    op = {
        "account_id": cto,
        "asset_id": asset["id"],
        "op_date": "2025-01-10",
        "op_type": "achat",
        "quantity": "10",
        "unit_price": "100",
    }
    assert client.post("/api/operations", json=op).status_code == 201
    out = client.get("/api/portfolio").json()["sectors"]
    assert out["missing"][0]["asset"] == "Action fictive" and out["sectors"] == []

    parts = [{"sector": "technologie", "weight": "100"}]
    res = client.patch(f"/api/assets/{asset['id']}", json={**body, "sectors": parts})
    assert res.status_code == 200, res.text
    saved = client.get("/api/geo").json()["assets"][str(asset["id"])]["sector_saved"]
    assert saved == parts
    out = client.get("/api/portfolio").json()["sectors"]
    assert out["missing"] == []
    assert out["sectors"] == [
        {"code": "technologie", "name": "Technologie", "value": "1000.00", "pct": "100.00"}
    ]
    # « Autres » : valeur gardée, hors des % (les parts se lisent sur la part classée).
    parts = [{"sector": "sante", "weight": "60"}]
    client.patch(f"/api/assets/{asset['id']}", json={**body, "sectors": parts})
    out = client.get("/api/portfolio").json()["sectors"]["sectors"]
    assert [(s["code"], s["value"], s["pct"]) for s in out] == [
        ("sante", "600.00", "100.00"),
        ("autres", "400.00", None),
    ]
    # Fiche sans `sectors` : gardée ; liste vide : retour à « devinée ».
    assert client.patch(f"/api/assets/{asset['id']}", json=body).status_code == 200
    assert client.get("/api/geo").json()["assets"][str(asset["id"])]["sector_saved"]
    client.patch(f"/api/assets/{asset['id']}", json={**body, "sectors": []})
    assert client.get("/api/geo").json()["assets"][str(asset["id"])]["sector_saved"] == []


@pytest.mark.parametrize(
    "parts",
    [
        [{"sector": "inconnu", "weight": "10"}],
        [{"sector": "sante", "weight": "60"}, {"sector": "sante", "weight": "10"}],
        [{"sector": "sante", "weight": "70"}, {"sector": "finance", "weight": "40"}],
        [{"sector": "sante", "weight": "0"}],
    ],
)
def test_api_refuse_une_repartition_fausse(client, parts):
    body = {"name": "ETF fictif", "asset_class": "etf", "ticker": "F.PA", "sectors": parts}
    assert client.post("/api/assets", json=body).status_code == 422


def test_api_fichier_donne_les_secteurs(client):
    res = client.post(
        "/api/geo/composition",
        content=SECTEURS_CSV,
        headers={"Content-Type": "application/octet-stream"},
    ).json()
    assert res["sectors"][0] == {"sector": "technologie", "weight": "55.56"}
    assert res["sector_template"] is None
    # ETF synthétique : le modèle de l'indice, pas les secteurs du panier.
    swap = b"Name,Country,Sector,Weight\nA,France,Energy,60\nB,Germany,Banks,40\n"
    res = client.post(
        "/api/geo/composition?name=ETF%20PEA%20S%26P%20500%20fictif",
        content=swap,
        headers={"Content-Type": "application/octet-stream"},
    ).json()
    assert res["substitute"] and res["sectors"] == []
    assert res["sector_template"]["key"] == "sp-500"


def test_suppression_de_l_actif_emporte_ses_secteurs(client):
    body = {
        "name": "ETF fictif",
        "asset_class": "etf",
        "ticker": "F.PA",
        "sectors": [{"sector": "energie", "weight": "100"}],
    }
    asset = client.post("/api/assets", json=body).json()
    assert client.delete(f"/api/assets/{asset['id']}").status_code in (200, 204)
    with db.connection() as conn:
        assert conn.execute("SELECT count(*) FROM asset_sector").fetchone()[0] == 0


def test_migration_v24_secteurs(tmp_path, monkeypatch):
    """v23 -> v24 (D-159) : nouvelle table asset_sector, actifs et pays gardés."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PATRIMOINE_DB", str(db_file))
    db.init_db(db_file)
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        DROP TABLE asset_sector;
        INSERT INTO asset (id, name, asset_class, ticker, currency)
            VALUES (1, 'ETF fictif', 'etf', 'FAKE.PA', 'EUR');
        INSERT INTO asset_country VALUES (1, 'FR', '100');
        PRAGMA user_version = 23;
        """
    )
    conn.close()
    assert db.migrate() == (23, db.SCHEMA_VERSION)
    with db.connection() as conn:
        assert conn.execute("SELECT country FROM asset_country").fetchone()[0] == "FR"
        conn.execute("INSERT INTO asset_sector VALUES (1, 'sante', '100')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO asset_sector VALUES (1, 'sante', '10')")
