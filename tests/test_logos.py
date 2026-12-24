"""Logos des actifs (D-173) : CoinGecko une seule fois, image déposée, initiales."""

import json
from datetime import date, timedelta

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import brands, db, logos, repository
from app.api.deps import http_client
from app.main import app
from app.providers import ProviderError, new_client, wikimedia


def png(width=64, height=64) -> bytes:
    size = width.to_bytes(4, "big") + height.to_bytes(4, "big")
    return b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + size + b"fictif"


PNG = png()
HOST = "https://coin-images.coingecko.com/coins/images/1/large/fictif.png?1696501400"


class CoinGecko:
    def __init__(self, image=PNG, url=HOST, status=200):
        self.image, self.url, self.status, self.requests = image, url, status, []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.host == "api.coingecko.com":
            coins = [{"id": "jeton-fictif", "image": self.url}]
            return httpx2.Response(200, content=json.dumps(coins))
        return httpx2.Response(self.status, content=self.image)


@pytest.fixture
def api():
    def ouvrir(server):
        app.dependency_overrides[http_client] = lambda: new_client(httpx2.MockTransport(server))
        return client

    with TestClient(app) as client:
        yield ouvrir
    app.dependency_overrides.clear()


def creer(name="Jeton fictif", coin="jeton-fictif", cls="crypto") -> int:
    with db.connection() as conn:
        return repository.create_asset(conn, name, cls, None, None, coin, "USD").id


def test_logo_demande_une_seule_fois(api, monkeypatch):
    monkeypatch.setenv("COINGECKO_API_KEY", "cle-fictive")
    server = CoinGecko()
    c = api(server)
    asset, unknown, stock = creer(), creer("Inconnu", "inconnu"), creer("Lingot fictif", None, "or")
    start = c.get("/api/logos").json()
    assert start["logos"] == {} and start["missing"] == 2
    data = c.post("/api/logos/fetch").json()
    assert data["missing"] == 0 and str(stock) not in data["logos"]
    assert data["logos"][str(asset)]["src"].startswith("data:image/png;base64,")
    assert data["logos"][str(unknown)] == {"source": "aucun", "src": None}
    assert len(server.requests) == 2
    image = server.requests[1]
    assert "/small/" in image.url.path and "x-cg-demo-api-key" not in image.headers
    c.post("/api/logos/fetch")
    assert len(server.requests) == 2


@pytest.mark.parametrize(
    "server",
    [
        CoinGecko(image=b"<svg onload='x()'/>"),
        CoinGecko(image=png(12_000, 12_000)),
        CoinGecko(image=PNG + b"0" * 200_000),
        CoinGecko(status=404),
        CoinGecko(url="https://exemple.invalid/coins/images/1/large/x.png"),
        CoinGecko(url="http://coin-images.coingecko.com/coins/images/1/large/x.png"),
    ],
)
def test_image_douteuse_refusee(api, server):
    c = api(server)
    asset = creer()
    assert c.post("/api/logos/fetch").json()["logos"][str(asset)]["src"] is None
    before = len(server.requests)
    c.post("/api/logos/fetch")
    assert len(server.requests) == before  # refus durable : plus redemandé
    assert all(r.url.host.endswith("coingecko.com") for r in server.requests)


@pytest.mark.parametrize("server", [CoinGecko(status=429), CoinGecko(status=500)])
def test_panne_passagere_reessayee_plus_tard(api, server):
    c = api(server)
    creer()
    assert c.post("/api/logos/fetch").json()["missing"] == 1


def test_reseau_coupe(api):
    def down(request):
        raise httpx2.ConnectError("coupé")

    c = api(down)
    creer()
    assert c.post("/api/logos/fetch").status_code == 502
    assert c.get("/api/logos").json()["missing"] == 1


def test_image_deposee_initiales_puis_logo_automatique(api):
    c = api(CoinGecko())
    asset = creer()
    path = f"/api/assets/{asset}/logo"
    assert c.put(path, content=PNG).status_code == 204
    assert c.get("/api/logos").json()["logos"][str(asset)]["source"] == "image"
    assert c.put(path, content=b"<svg/>").status_code == 422
    assert c.put(path, content=PNG + b"0" * logos.MAX_BYTES).status_code == 413
    assert c.put("/api/assets/999/logo", content=PNG).status_code == 404
    assert c.delete(path).status_code == 204  # initiales : CoinGecko n'est plus demandé
    assert c.get("/api/logos").json()["missing"] == 0
    assert c.delete(path, params={"auto": "true"}).status_code == 204
    assert c.get("/api/logos").json()["missing"] == 1


def test_id_corrige_change_le_logo_mais_garde_une_image_deposee(api):
    c = api(CoinGecko())
    auto, own = creer(), creer("Autre jeton", "autre")
    c.post("/api/logos/fetch")
    c.put(f"/api/assets/{own}/logo", content=PNG)
    for asset, name in ((auto, "Jeton fictif"), (own, "Autre jeton")):
        body = {
            "name": name,
            "asset_class": "crypto",
            "coingecko_id": f"nouveau-{asset}",
            "currency": "USD",
        }
        assert c.patch(f"/api/assets/{asset}", json=body).status_code == 200
    data = c.get("/api/logos").json()
    assert data["missing"] == 1 and list(data["logos"]) == [str(own)]
    assert c.delete(f"/api/assets/{own}").status_code == 204
    assert c.get("/api/logos").json()["logos"] == {}


def test_contenu_impossible_en_base_jamais_servi(api):
    c = api(CoinGecko())
    asset = creer()
    with db.connection() as conn:
        conn.execute("INSERT INTO asset_logo VALUES (?, 'image', ?)", (asset, '"><script>'))
    assert c.get("/api/logos").json()["logos"][str(asset)]["src"] is None


def test_dimensions_lues_dans_l_en_tete():
    sof = b"\xff\xc0\0\x11\x08" + (300).to_bytes(2, "big") + (200).to_bytes(2, "big") + b"\0" * 9
    jpeg = b"\xff\xd8\xff\xe0\0\x04ab" + sof
    assert logos.media_type(jpeg) == "image/jpeg"
    assert logos.media_type(jpeg.replace((300).to_bytes(2, "big"), b"\xff\xff")) is None
    webp = b"RIFF\0\0\0\0WEBPVP8X\x0a\0\0\0\0\0\0\0"
    assert logos.media_type(webp + b"\x7f\0\0" * 2) == "image/webp"
    assert logos.media_type(webp + b"\xff\xff\0" * 2) is None
    assert logos.media_type(png(0, 10)) is None
    for start in (b"", b"\xff\xd8", b"RIFF", png()[:20], b"\xff\xd8" + b"\xff" * 50):
        assert logos.media_type(start) is None


def test_demo_ancienne_ne_demande_rien(api):
    with db.connection() as conn:
        repository.create_asset(conn, "Démo", "crypto", None, "DEMO~BTC", "demo-btc", "USD")
    assert api(CoinGecko()).get("/api/logos").json()["missing"] == 0


# --- Recherche chez Wikimedia (D-194) : ISIN fictifs, aucun appel réel ---

ISIN = "FR0000000001"


class Wikimedia:
    """Répond comme Wikidata puis Commons ; `logos` : {ISIN: noms de fichiers}."""

    def __init__(self, logos=None, image=PNG, status=200):
        self.logos = {ISIN: ["Société fictive.svg"]} if logos is None else logos
        self.image, self.status, self.requests = image, status, []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.host == "query.wikidata.org":
            base = "http://commons.wikimedia.org/wiki/Special:FilePath/"
            rows = [
                {
                    "isin": {"value": isin},
                    "logo": {"value": base + name},
                    "rank": {"value": "http://wikiba.se/ontology#NormalRank"},
                }
                for isin, names in self.logos.items()
                for name in names
            ]
            body = json.dumps({"results": {"bindings": rows}})
            return httpx2.Response(200, content=body)
        return httpx2.Response(self.status, content=self.image)


def action(name="Société fictive", isin=ISIN, cls="action", ticker="FICTIF.PA") -> int:
    with db.connection() as conn:
        return repository.create_asset(conn, name, cls, isin, ticker, None, "EUR").id


def activer(c, enabled=True) -> dict:
    return c.put("/api/logos/online", json={"enabled": enabled}).json()


def test_wikimedia_coupe_tant_que_pas_active(api):
    server = Wikimedia()
    c = api(server)
    action()
    start = c.get("/api/logos").json()
    assert start["online"] is False and start["missing"] == 0
    c.post("/api/logos/fetch")
    assert server.requests == []
    assert activer(c)["missing"] == 1 and server.requests == []
    assert activer(c, False)["missing"] == 0
    c.post("/api/logos/fetch")
    assert server.requests == []


def test_wikimedia_logo_trouve_une_fois_puis_garde(api):
    server = Wikimedia()
    c = api(server)
    asset = action()
    activer(c)
    data = c.post("/api/logos/fetch").json()
    assert data["logos"][str(asset)]["source"] == "wikimedia" and data["missing"] == 0
    query, image = server.requests
    assert ISIN in query.url.params["query"] and "fictive" not in query.url.params["query"]
    assert image.url.host == "upload.wikimedia.org"
    assert image.url.path.endswith("/250px-Société_fictive.svg.png")
    c.post("/api/logos/fetch")
    assert len(server.requests) == 2
    assert activer(c, False)["logos"][str(asset)]["src"]  # coupée : le logo reste


def test_wikimedia_seulement_les_actions_inconnues_de_l_app(api):
    server = Wikimedia()
    c = api(server)
    activer(c)
    action("Fonds fictif", "FR0000000002", "etf", "FICTIF2.PA")
    action("Sans code", None, ticker="FICTIF3.PA")
    action("Démo", "FR0000000003", ticker="DEMO~X")
    action("Connue", "FR0000120073", ticker="FICTIF4.PA")
    with db.connection() as conn:
        repository.create_account(conn, "Compte fictif", "cto", "Banque inconnue", "EUR")
    assert c.post("/api/logos/fetch").json()["missing"] == 0
    assert server.requests == []


def test_wikimedia_introuvable_redemande_apres_90_jours(api):
    server = Wikimedia(logos={})
    c = api(server)
    asset = action()
    activer(c)
    assert str(asset) not in c.post("/api/logos/fetch").json()["logos"]
    c.post("/api/logos/fetch")
    assert len(server.requests) == 1
    today = date.today()
    with db.connection() as conn:
        assert logos.missing_shares(conn, today + timedelta(days=89)) == {}
        assert logos.missing_shares(conn, today + timedelta(days=91)) == {asset: ISIN}
    c.delete(f"/api/assets/{asset}/logo", params={"auto": "true"})  # « Chercher en ligne »
    assert c.get("/api/logos").json()["missing"] == 1


@pytest.mark.parametrize("status", [403, 429, 500])
def test_wikimedia_sature_reessaye_plus_tard(api, status):
    c = api(Wikimedia(status=status))
    action()
    activer(c)
    assert c.post("/api/logos/fetch").json()["missing"] == 1


@pytest.mark.parametrize(
    "server",
    [
        Wikimedia(image=b"<svg onload='x()'/>"),
        Wikimedia(image=png(12_000, 12_000)),
        Wikimedia(status=404),
        Wikimedia(logos={ISIN: ["..%2F..%2Fautre.png"]}),
        Wikimedia(logos={ISIN: ["film.webm"]}),
        Wikimedia(logos={ISIN: ["\ud800.svg"]}),
        Wikimedia(logos={"FR0000000009": ["Autre.svg"]}),
    ],
)
def test_wikimedia_reponse_douteuse_refusee(api, server):
    c = api(server)
    asset = action()
    activer(c)
    data = c.post("/api/logos/fetch").json()
    assert str(asset) not in data["logos"] and data["missing"] == 0
    assert {r.url.host for r in server.requests} <= {"query.wikidata.org", "upload.wikimedia.org"}


def test_wikimedia_petite_image_prise_telle_quelle_et_version_blanche_evitee():
    seen = []

    def repond(request):
        seen.append(request.url.path)
        return httpx2.Response(400 if "/thumb/" in request.url.path else 200, content=PNG)

    with new_client(httpx2.MockTransport(repond)) as client:
        assert wikimedia.get_logo(client, "Petit.png", 1000) == PNG
    assert len(seen) == 2 and seen[1].endswith("/Petit.png")
    server = Wikimedia(logos={ISIN: ["Logo_a_White.svg", "Logo_b.svg"]})
    with new_client(httpx2.MockTransport(server)) as client:
        assert wikimedia.get_logo_files(client, [ISIN]) == {ISIN: "Logo_b.svg"}
        with pytest.raises(ProviderError):
            wikimedia.get_logo_files(client, ['X" } #'])


def test_isin_corrige_oublie_le_logo_trouve_mais_pas_un_choix(api):
    c = api(Wikimedia())
    found, own = action(), action("Autre société", "FR0000000004", ticker="AUTRE.PA")
    activer(c)
    c.post("/api/logos/fetch")
    c.put(f"/api/assets/{own}/logo", content=PNG)
    for asset, name, isin, ticker in (
        (found, "Société fictive", "US5949181045", "FICTIF.PA"),
        (own, "Autre société", "US0378331005", "AUTRE.PA"),
    ):
        body = {"name": name, "asset_class": "action", "isin": isin, "ticker": ticker}
        assert c.patch(f"/api/assets/{asset}", json=body | {"currency": "EUR"}).status_code == 200
    sources = {k: v["source"] for k, v in c.get("/api/logos").json()["logos"].items()}
    assert sources == {str(found): "app", str(own): "image"}


def test_wikimedia_un_refus_n_arrete_pas_les_autres():
    isins = {n: f"FR000000000{n}" for n in range(1, 6)}
    server = Wikimedia(logos={isin: [f"Logo{n}.svg"] for n, isin in isins.items()})

    def repond(request):
        if "Logo1" in request.url.path or "Logo2" in request.url.path:
            return httpx2.Response(429)
        return server(request)

    with new_client(httpx2.MockTransport(repond)) as client:
        assert set(logos.fetch_shares(client, isins)) == {3, 4, 5}


def test_une_source_muette_ne_cache_pas_le_resultat_de_l_autre(api):
    coins = CoinGecko()

    def repond(request):
        if "wiki" in request.url.host:
            raise httpx2.ConnectError("coupé")
        return coins(request)

    c = api(repond)
    coin = creer()
    action()
    activer(c)
    response = c.post("/api/logos/fetch")
    assert response.status_code == 200 and response.json()["missing"] == 1
    assert response.json()["logos"][str(coin)]["src"]
    assert c.post("/api/logos/fetch").status_code == 502  # plus que Wikimedia, muet


def test_logo_livre_par_une_version_suivante_remplace_celui_trouve(api, monkeypatch):
    c = api(Wikimedia())
    asset = action()
    activer(c)
    assert c.post("/api/logos/fetch").json()["logos"][str(asset)]["source"] == "wikimedia"
    brand = brands.catalogue()[0]
    monkeypatch.setattr(brands, "of_asset", lambda a: brand)
    assert c.get("/api/logos").json()["logos"][str(asset)]["source"] == "app"
    c.delete(f"/api/assets/{asset}/logo")
    assert c.get("/api/logos").json()["logos"][str(asset)]["source"] == "aucun"


def test_wikidata_logo_prefere_puis_recent():
    def ligne(name, rank="NormalRank", start=None):
        row = {"isin": ISIN, "logo": f"http://x/wiki/Special:FilePath/{name}", "rank": f"#{rank}"}
        return {k: {"value": v} for k, v in (row | ({"start": start} if start else {})).items()}

    def choisi(*rows):
        body = {"results": {"bindings": list(rows)}}
        transport = httpx2.MockTransport(lambda r: httpx2.Response(200, json=body))
        with new_client(transport) as client:
            return wikimedia.get_logo_files(client, [ISIN])[ISIN]

    old, new = ligne("Z1990.svg", start="1990-01-01"), ligne("A2020.svg", start="2020-01-01")
    assert choisi(old, new) == choisi(new, old) == "A2020.svg"
    assert choisi(new, ligne("P.svg", "PreferredRank")) == "P.svg"
