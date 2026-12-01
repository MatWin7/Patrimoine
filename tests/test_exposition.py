"""Exposition géographique (D-156) : répartition devinée ou saisie, calcul par pays, API.
Données FICTIVES."""

import sqlite3
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app import db, geo
from app.main import app
from app.models import Asset


def actif(name, cls="etf", isin=None, ticker=None, coingecko_id=None, currency="EUR", id_=1):
    return Asset(id_, name, cls, isin, ticker, coingecko_id, currency)


# --- Répartition devinée ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asset", "attendu"),
    [
        (actif("Amundi MSCI World fictif", ticker="X.PA"), "msci-world"),
        (actif("iShares Core MSCI EM IMI emerging fictif"), "msci-em"),
        (actif("FTSE All-World fictif"), "msci-acwi"),
        (actif("MSCI Emerging Markets ex World fictif"), "msci-em"),  # Emerging avant World
        (actif("Lyxor S&P 500 fictif", "fonds"), "sp-500"),
        (actif("Nasdaq-100 fictif"), "nasdaq-100"),
        (actif("Stoxx Europe 600 fictif"), "stoxx-600"),
        (actif("CAC 40 fictif"), "cac-40"),
    ],
)
def test_indice_reconnu_dans_le_nom(asset, attendu):
    raison, parts = geo.devine(asset)
    assert parts == geo.MODELES[attendu][1]
    assert raison.startswith("indice")


def test_etf_inconnu_non_renseigne():
    assert geo.devine(actif("Obligations court terme fictif")) is None


def test_action_isin_puis_place_de_cotation():
    assert geo.devine(actif("Action fictive", "action", isin="DE0000000001")) == (
        "pays de l'ISIN",
        {"DE": D(100)},
    )
    assert geo.devine(actif("Action fictive", "action", ticker="ABC.PA"))[1] == {"FR": D(100)}
    assert geo.devine(actif("Action fictive", "action", ticker="ABC"))[1] == {"US": D(100)}
    assert geo.devine(actif("Action fictive", "action", ticker="ABC.ZZ")) is None
    # ISIN qui n'est pas un pays (XS : euro-obligation) : la place de cotation prend le relais.
    assert geo.devine(actif("Action", "action", isin="XS0000000001", ticker="A.MI"))[1] == {
        "IT": D(100)
    }


def test_crypto_stablecoin_et_monde():
    usdc = actif("USDC fictif", "crypto", coingecko_id="usd-coin", currency="USD")
    assert geo.devine(usdc)[1] == {"US": D(100)}
    eurc = actif("EURC fictif", "crypto", ticker="EURC-EUR", coingecko_id="x")
    assert geo.devine(eurc)[1] == {"EZ": D(100)}
    demo = actif("USDC démo", "crypto", ticker="DEMO~USDC", coingecko_id="demo-usdc")
    assert geo.devine(demo)[1] == {"US": D(100)}
    btc = actif("Bitcoin fictif", "crypto", coingecko_id="bitcoin", currency="USD")
    assert geo.devine(btc)[1] == {"ZZ": D(100)}


def test_classes_sans_cours():
    for cls in ("fonds_euros", "scpi", "immobilier"):
        assert geo.devine(actif("Fictif", cls))[1] == {"FR": D(100)}
    assert geo.devine(actif("Lingot fictif", "or"))[1] == {"ZZ": D(100)}
    assert geo.devine(actif("Divers fictif", "autre")) is None


def test_modeles_a_100_pour_cent_au_plus():
    for label, parts in geo.MODELES.values():
        total = sum(parts.values())
        assert D(95) <= total <= D(100), label
        assert set(parts) <= geo.codes_valides(), label


# --- Calcul -------------------------------------------------------------------------------


def test_complete_ajoute_le_reste_en_monde():
    assert geo.complete({"FR": D(60), "US": D(20)}) == {"FR": D(60), "US": D(20), "ZZ": D(20)}
    assert geo.complete({"FR": D(150), "US": D(50)}) == {"FR": D(75), "US": D(25)}
    assert geo.complete({}) == {}


def test_exposition_saisie_devinee_manquante_especes():
    monde = actif("ETF MSCI World fictif", id_=1)
    perso = actif("Fonds fictif", "fonds", id_=2)
    inconnu = actif("Fonds sans indice fictif", "fonds", id_=3)
    saisies = {2: {"FR": D(50), "DE": D(50)}}
    res = geo.exposition(
        [
            (monde, D(1000), "EUR"),
            (perso, D(200), "EUR"),
            (inconnu, D(100), "EUR"),
            (None, D(300), "EUR"),  # espèces en euros : France
            (None, D(50), "USD"),  # espèces en dollars, déjà converties : États-Unis
            (None, D(-20), "EUR"),  # espèces négatives : hors calcul
            (actif("Sans cours", id_=4), None, "EUR"),
        ],
        saisies,
    )
    assert res["total"] == D(1650)
    assert res["manquants"] == {"Fonds sans indice fictif": D(100)}
    assert res["devines"] == {"ETF MSCI World fictif": "indice MSCI World"}
    assert res["pays"]["FR"] == D(1000) * geo.MODELES["msci-world"][1]["FR"] / 100 + D(100) + D(300)
    assert res["pays"]["DE"] == D(1000) * geo.MODELES["msci-world"][1]["DE"] / 100 + D(100)
    assert res["pays"]["US"] == D(1000) * geo.MODELES["msci-world"][1]["US"] / 100 + D(50)
    # Tout est réparti : pays + non renseigné = total.
    assert sum(res["pays"].values()) + sum(res["manquants"].values()) == res["total"]


def test_especes_hors_euro():
    assert geo.especes("EUR") == "FR"
    assert geo.especes("GBP") == "GB"
    assert geo.especes("XAF") == "ZZ"


# --- API ----------------------------------------------------------------------------------


@pytest.fixture
def client(db_file):
    with TestClient(app) as c:
        yield c


def test_api_saisie_relue_et_exposition(client):
    cto = client.post("/api/accounts", json={"name": "CTO fictif", "kind": "cto"}).json()["id"]
    body = {"name": "Fonds fictif", "asset_class": "etf", "ticker": "FICT.PA"}
    asset = client.post("/api/assets", json=body).json()
    ref = client.get("/api/geo").json()
    assert ref["assets"][str(asset["id"])] == {
        "saved": [],
        "guess": None,
        "equities": True,
        "sector_saved": [],
        "sector_guess": None,
    }
    assert ref["countries"][0]["code"] == "EZ" and len(ref["countries"]) > 200
    assert {t["key"] for t in ref["templates"]} >= {"msci-world", "sp-500", "msci-em"}

    op = {
        "account_id": cto,
        "asset_id": asset["id"],
        "op_date": "2025-01-10",
        "op_type": "achat",
        "quantity": "10",
        "unit_price": "100",
    }
    assert client.post("/api/operations", json=op).status_code == 201
    expo = client.get("/api/portfolio").json()["exposure"]
    assert expo["missing"][0]["asset"] == "Fonds fictif" and expo["countries"] == []

    parts = [{"country": "fr", "weight": "60"}, {"country": "US", "weight": "25"}]
    res = client.patch(f"/api/assets/{asset['id']}", json={**body, "countries": parts})
    assert res.status_code == 200, res.text
    saved = client.get("/api/geo").json()["assets"][str(asset["id"])]["saved"]
    assert saved == [{"country": "FR", "weight": "60"}, {"country": "US", "weight": "25"}]
    expo = client.get("/api/portfolio").json()["exposure"]
    assert expo["missing"] == []
    by_code = {c["code"]: c for c in expo["countries"]}
    # « Autres » (15 %) garde sa valeur mais sort des parts : 60 / 85 et 25 / 85.
    assert by_code["FR"]["pct"] == "70.59" and by_code["US"]["pct"] == "29.41"
    assert by_code["ZZ"]["pct"] is None and by_code["ZZ"]["value"] == "150.00"
    assert by_code["US"]["name"] == "États-Unis"

    # Fiche renvoyée sans `countries` : répartition gardée ; liste vide : retour à « devinée ».
    assert client.patch(f"/api/assets/{asset['id']}", json=body).status_code == 200
    assert client.get("/api/geo").json()["assets"][str(asset["id"])]["saved"]
    client.patch(f"/api/assets/{asset['id']}", json={**body, "countries": []})
    assert client.get("/api/geo").json()["assets"][str(asset["id"])]["saved"] == []


@pytest.mark.parametrize(
    "parts",
    [
        [{"country": "XX", "weight": "10"}],
        [{"country": "FR", "weight": "60"}, {"country": "FR", "weight": "10"}],
        [{"country": "FR", "weight": "70"}, {"country": "US", "weight": "40"}],
        [{"country": "FR", "weight": "0"}],
    ],
)
def test_api_refuse_une_repartition_fausse(client, parts):
    body = {"name": "ETF fictif", "asset_class": "etf", "ticker": "F.PA", "countries": parts}
    assert client.post("/api/assets", json=body).status_code == 422


def test_suppression_de_l_actif_emporte_sa_repartition(client):
    body = {
        "name": "ETF fictif",
        "asset_class": "etf",
        "ticker": "F.PA",
        "countries": [{"country": "JP", "weight": "100"}],
    }
    asset = client.post("/api/assets", json=body).json()
    assert client.delete(f"/api/assets/{asset['id']}").status_code in (200, 204)
    with db.connection() as conn:
        assert conn.execute("SELECT count(*) FROM asset_country").fetchone()[0] == 0


def test_migration_v23_exposition(tmp_path, monkeypatch):
    """v22 -> v23 (D-156) : nouvelle table asset_country, actifs gardés."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PATRIMOINE_DB", str(db_file))
    db.init_db(db_file)
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        DROP TABLE asset_country;
        INSERT INTO asset (id, name, asset_class, ticker, currency)
            VALUES (1, 'ETF fictif', 'etf', 'FAKE.PA', 'EUR');
        PRAGMA user_version = 22;
        """
    )
    conn.close()
    assert db.migrate() == (22, db.SCHEMA_VERSION)
    with db.connection() as conn:
        assert conn.execute("SELECT name FROM asset").fetchone()[0] == "ETF fictif"
        conn.execute("INSERT INTO asset_country VALUES (1, 'FR', '100')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO asset_country VALUES (1, 'fr', '10')")


def test_continents_couvrent_tous_les_pays():
    from app.pays import NOMS

    assert set(NOMS) <= set(geo.CONTINENT_DE)
    assert geo.continent("EZ") == ("europe", "Europe")
    assert geo.continent("ZZ") == ("autres", "Autres")
    assert geo.continent("MX")[0] == "amerique-latine"
