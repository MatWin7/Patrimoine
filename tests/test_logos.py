"""Logos des actifs (D-173) : CoinGecko une seule fois, image déposée, initiales."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import db, logos, repository
from app.api.deps import http_client
from app.main import app
from app.providers import new_client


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
