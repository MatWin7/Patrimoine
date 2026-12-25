"""Démo complète (D-140) : données FICTIVES qui remplissent chaque partie de l'app, hors ligne.

Garde-fou : si une fonctionnalité de l'app n'a plus rien à montrer dans la démo, un de ces tests
échoue. Une nouvelle fonctionnalité ajoute ici ce que la démo doit en montrer.
"""

from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(base_demo):
    with TestClient(app) as c:
        yield c


def test_comptes_coherents(client):
    accounts = {a["name"]: a for a in client.get("/api/accounts").json()}
    assert {a["kind"] for a in accounts.values()} >= {
        "pea", "cto", "assurance_vie", "per", "livret", "immobilier", "autre",
    }  # fmt: skip
    for name in (
        "PEA démo",
        "CTO démo",
        "Assurance-vie démo",
        "PER démo",
        "Plateforme crypto démo",
    ):
        # Aucun achat sans assez d'espèces : pas de versement « supposé » (D-062).
        assert accounts[name]["deposits_implied"] == "0", name
    assert all(not a["cash"].startswith("-") for a in accounts.values())
    assert accounts["CTO démo"]["cash_date"] is not None  # espèces saisies (D-075)


def test_vue_d_ensemble(client):
    data = client.get("/api/portfolio").json()
    assert data["fx_error"] is None  # taux du dollar fictifs en base : rien à chercher
    assert len(data["positions"]) >= 14
    assert {g["label"] for g in data["groupings"]["devise"]["all"]} == {"EUR", "USD"}
    assert data["debts_eur"] != "0.00"  # prêt immobilier et prêt auto (D-107)
    scopes = {k: D(v) for k, v in data["scopes"].items()}  # brut, net, financier (D-143)
    assert scopes["financier"] < scopes["net"] < scopes["brut"]
    points = client.get("/api/history").json()["points"]
    assert points[0]["date"] < "2018-01-01"  # assurance-vie ouverte en 2017
    for scope, total in scopes.items():  # la courbe et Projection suivent le périmètre (D-197)
        view = client.get(f"/api/portfolio?scope={scope}").json()["totals"]["EUR"]
        last = client.get(f"/api/history?scope={scope}").json()["points"][-1]
        end = D(last["net"] if scope == "net" else last["value"])
        assert abs(end + D(view["cash"]) - total) <= D("0.02")
        start = client.get(f"/api/projection?scope={scope}").json()["start_value"]
        assert abs(D(start) - total) <= D("0.02")


def test_performance_sur_plusieurs_annees(client):
    periods = client.get("/api/performance?period=year").json()["periods"]
    assert len(periods) >= date.today().year - 2017 + 1
    assert any(p["performance"].startswith("-") for p in periods) or any(
        p["performance"].startswith("-")
        for p in client.get("/api/performance?period=month").json()["periods"]
    )  # des creux aussi


def test_revenus_et_frais(client):
    data = client.get("/api/income").json()
    assert data["dividends"]["last_12m"] != "0.00"
    assert data["dividends"]["withheld"] != "0.00"  # impôt retenu à la source (D-076)


def deux_annees(client) -> list[dict]:
    """Fiscalité de cette année et de la précédente : début janvier, la démo n'a encore ni
    versement ni vente de l'année."""
    year = date.today().year
    return [client.get(f"/api/tax?year={y}").json() for y in (year, year - 1)]


def test_fiscalite(client):
    tax = client.get("/api/tax").json()
    assert tax["pea"][0]["milestone_reached"] is True  # PEA de plus de 5 ans
    assert tax["assurance_vie"][0]["milestone_reached"] is True  # AV de plus de 8 ans
    # Rachat partiel de 2025 : part de gains calculée, gains restants et rachat sans impôt (D-144).
    av = client.get("/api/tax?year=2025").json()["life_insurance"]
    assert av["buybacks"][0]["gain"] != "0.00" and not av["buybacks"][0]["estimated"]
    assert tax["assurance_vie"][0]["tax_free"] != "0.00"
    recent = deux_annees(client)
    assert any(t["per"]["deposits_year"] != "0.00" for t in recent)
    assert any(t["cto"]["sales"] for t in recent)  # plus-value réalisée


def test_saisie_et_reglages(client):
    pending = client.get("/api/recurring").json()["pending"]
    assert {p["frequency"] for p in pending} == {"mensuel", "bimensuel"}
    assert len(client.get("/api/debts").json()["debts"]) == 2
    assert any(r["target"] for r in client.get("/api/targets").json()["rows"])
    cats = client.get("/api/targets?level=categorie").json()["rows"]
    assert any(r.get("target") for r in cats)
    assert len(client.get("/api/watchlists").json()) == 2
    assets = client.get("/api/assets").json()
    assert any(a.get("sold_out") for a in assets)  # ligne vendue entièrement
    colors = {a.get("color") for a in assets if a.get("color")}
    assert colors == set(range(1, 13))  # les douze couleurs de la palette (D-150)
    # Elles vont aux douze plus grosses lignes (D-151), pas aux douze premières créées.
    value: dict[int, float] = {}
    for p in client.get("/api/portfolio").json()["positions"]:
        value[p["asset_id"]] = value.get(p["asset_id"], 0) + float(p["value_eur"] or 0)
    biggest = sorted(value, key=value.get, reverse=True)[:12]
    by_id = {a["id"]: a for a in assets}
    assert all(by_id[i].get("color") for i in biggest)


def test_rien_ne_sort_pour_les_lignes_de_la_demo(base_demo):
    """Tickers DEMO~* : cours et clôtures générés en local, jamais demandés en ligne (D-140)."""
    import httpx2

    from app.api.deps import http_client
    from tests.conftest import fake_client

    asked = []

    def spy(request: httpx2.Request) -> httpx2.Response:
        asked.append(str(request.url))
        return httpx2.Response(503)

    app.dependency_overrides[http_client] = lambda: fake_client(spy)
    with TestClient(app) as c:
        quotes = c.get("/api/portfolio?force=true").json()["positions"]
        assert all(not p.get("price_error") for p in quotes)
        assert c.get("/api/history").json()["errors"] == []
        rows = c.get("/api/watchlists/lines/performance").json()["rows"]
        assert rows and all(r.get("error") is None and r["last"] for r in rows)
        assert c.get("/api/calendar").status_code == 200
    assert asked  # le reste (inflation, indices) part bien, au faux serveur
    assert not [u for u in asked if "demo" in u.lower()]


def test_variation_du_jour_de_la_demo(client):
    """Veille d'une ligne de démo = son avant-dernière clôture générée : la carte du portefeuille
    et l'alerte du jour ont une variation à montrer, sans rien demander en ligne."""
    positions = client.get("/api/portfolio").json()["positions"]
    assert any(p.get("day_change_pct") for p in positions)


def test_crypto_et_aave(client):
    tax = client.get("/api/tax").json()
    recent = [t["crypto"] for t in deux_annees(client)]
    assert any(c["sales"] for c in recent) and sum(c["swaps"] for c in recent) == 1
    assert [f["form"] for f in tax["foreign_accounts"]] == ["3916-bis"]  # plateforme étrangère
    assert tax["custody_unknown"] == []
    rewards = client.get("/api/crypto/rewards").json()
    assert {k["kind"] for k in rewards["kinds"]} >= {
        "earn",
        "staking",
        "cashback",
        "airdrop",
        "parrainage",
    }
    assert any(p["aave_line_id"] for p in rewards["placements"]) and rewards["idle"]
    assert rewards["fees"]["total"] != "0.00"
    lines = client.get("/api/aave/lines").json()
    assert len(lines) == 2 and any(m["verified"] for m in lines[0]["months"])
    borrows = client.get("/api/aave/borrows").json()
    assert borrows["markets"][0]["health_factor"] is not None  # dépôts face à l'emprunt
    positions = client.get("/api/portfolio").json()["positions"]
    assert any(p["account"] == "Portefeuille démo" for p in positions)  # transfert reçu


def test_exposition_par_secteur(client):
    """Secteurs (D-159) : actions saisies, ETF au modèle de leur indice, rien de non renseigné,
    crypto, livrets et fonds euros hors actions."""
    out = client.get("/api/portfolio").json()["sectors"]
    keys = {s["code"] for s in out["sectors"]}
    assert {"technologie", "finance", "energie", "immobilier", "sante"} <= keys
    assert out["missing"] == []
    assert "ETF Monde fictif" in {g["asset"] for g in out["guessed"]}
    assert float(out["outside"]) > 0


def test_exposition_geographique(client):
    """Carte du monde (D-156) : répartition saisie (fonds retraite), devinée (ETF, actions,
    stablecoin), rien de non renseigné dans la démo."""
    expo = client.get("/api/portfolio").json()["exposure"]
    codes = {c["code"] for c in expo["countries"]}
    assert {"FR", "US", "DE", "CN", "ZZ"} <= codes
    assert expo["missing"] == []
    assert "Fonds retraite fictif" not in {g["asset"] for g in expo["guessed"]}  # saisie
    continents = {c["code"]: c["name"] for c in expo["continents"]}
    assert continents["europe"] == "Europe" and continents["autres"] == "Autres"  # crypto, or
    assert {"amerique-nord", "asie"} <= set(continents)
    parts = [c["pct"] for c in expo["countries"] if c["code"] != "ZZ"]
    assert abs(sum(float(x) for x in parts) - 100) < 0.1  # Autres hors des %


def test_division_d_actions(client):
    """D-163 : une division appliquée, opérations d'avant lues en actions d'aujourd'hui."""
    [s] = client.get("/api/splits").json()["splits"]
    assert (s["status"], s["to_shares"], s["from_shares"]) == ("appliquee", "4", "1")
    lambda_ops = [o for o in client.get("/api/operations").json() if o["asset_id"] == s["asset_id"]]
    first = lambda_ops[0]
    assert (first["quantity"], first["split_quantity"]) == ("4", "16")
    assert client.get("/api/splits").json()["probable"] == []  # prix cohérents après division


def test_sante_des_donnees_a_quelque_chose_a_montrer(client):
    """La page « Santé des données » (D-164) affiche de vrais points sur la démo."""
    data = client.get("/api/sante").json()
    assert data["points"]
    assert {p["check"] for p in data["points"]} >= {"echeance", "transfert"}


def test_dividendes_a_valider(client):
    """D-171 : dividendes publiés de deux ETF distribuants, sur deux comptes, dont un en dollars."""
    pending = client.get("/api/dividends").json()["pending"]
    assert {(p["account"], p["currency"]) for p in pending} == {
        ("PEA démo", "EUR"),
        ("CTO démo", "USD"),
    }
    assert len(pending) == 3 and all(D(p["amount"]) > 0 for p in pending)


def test_dividendes_estimes_et_reperes(client):
    """D-172 : estimation des 12 prochains mois et repères d'un titre qui verse."""
    forecast = client.get("/api/income").json()["forecast"]
    amounts = [D(line["amount"]) for line in forecast["lines"]]
    assert amounts and all(a > 0 for a in amounts)
    # Le total arrondit la somme exacte, chaque ligne est arrondie à part : un demi-centime d'écart
    # au plus par arrondi. Les montants de la démo changent avec la date du jour.
    assert abs(D(forecast["total"]) - sum(amounts)) <= D("0.005") * (len(amounts) + 1)
    assert {"trimestriel", "annuel"} <= {line["rhythm"] for line in forecast["lines"]}
    assets = {a["name"]: a["id"] for a in client.get("/api/assets").json()}
    facts = client.get(f"/api/assets/{assets['Banque Alpha']}/facts").json()
    assert facts["last"] and D(facts["low"]) < D(facts["high"])


def test_logos(client):
    """D-173 : deux images, des initiales, et rien à demander à CoinGecko.
    D-193 : logo de la banque fictive sur les comptes et les dettes."""
    data = client.get("/api/logos").json()
    assert data["missing"] == 0
    assert len(data["accounts"]) >= 3 and len(data["debts"]) >= 2
    assert data["shipped"] == []  # aucun vrai titre
    assert sum(1 for x in data["logos"].values() if x["src"]) == 2
