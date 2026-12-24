"""Logos des actifs (D-173) : celui d'une crypto vient de CoinGecko, une fois, puis reste dans la
base du profil ; pour tout actif, l'utilisateur peut déposer une image. Sinon, un logo livré avec
l'app (app/brands.py, D-193). Sans logo, la page affiche les initiales.

Une image reçue du réseau, de la page ou d'une base restaurée n'est servie que si son en-tête est
celui d'un PNG, d'un JPEG ou d'un WebP : jamais de SVG, qui peut contenir du code. Elle part dans
une réponse JSON, en `data:` : la page la dessine sans autre requête.
"""

import base64
import binascii
import re

import httpx2

from app import brands, config, providers, repository
from app.providers import coingecko

MAX_BYTES = 100_000  # 128 px de côté pèsent quelques Ko
MAX_PIXELS = 512  # de côté
COINGECKO, IMAGE, NONE = "coingecko", "image", "aucun"
APP = "app"  # livré avec l'app : déduit à la lecture, jamais écrit dans la base


class LogoError(ValueError):
    """Image refusée, avec un message à afficher tel quel."""


def _size(data: bytes) -> tuple[str, int, int] | None:
    """(type, largeur, hauteur) d'après l'en-tête, jamais d'après ce qu'annonce l'expéditeur."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return "image/png", int.from_bytes(data[16:20]), int.from_bytes(data[20:24])
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp_size(data)
    if data.startswith(b"\xff\xd8"):
        return _jpeg_size(data)
    return None


def _webp_size(data: bytes) -> tuple[str, int, int] | None:
    kind = data[12:16]
    if kind == b"VP8X":
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
    elif kind == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        width, height = (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
    elif kind == b"VP8 ":
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        height = int.from_bytes(data[28:30], "little") & 0x3FFF
    else:
        return None
    return "image/webp", width, height


def _jpeg_size(data: bytes) -> tuple[str, int, int] | None:
    """Les dimensions suivent un marqueur SOF, après des blocs de longueur annoncée."""
    at = 2
    while at + 9 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:  # remplissage
            at += 1
        elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = data[at + 5 : at + 7], data[at + 7 : at + 9]
            return "image/jpeg", int.from_bytes(width), int.from_bytes(height)
        else:
            at += 2 + max(int.from_bytes(data[at + 2 : at + 4]), 2)
    return None


def media_type(data: bytes) -> str | None:
    """Type d'une image acceptée, sinon None. Dimensions bornées : quelques Ko peuvent décrire une
    image de 15 000 px, que le navigateur déplierait en centaines de Mo (D-184)."""
    found = _size(data)
    if found and 0 < found[1] <= MAX_PIXELS and 0 < found[2] <= MAX_PIXELS:
        return found[0]
    return None


def save(conn, asset_id: int, source: str, data: bytes | None) -> None:
    if data is not None:
        if len(data) > MAX_BYTES:
            raise LogoError("Image trop lourde (100 Ko au plus une fois réduite).")
        if media_type(data) is None:
            raise LogoError("Image illisible : un fichier PNG, JPEG ou WebP est attendu.")
    text = base64.b64encode(data).decode("ascii") if data is not None else None
    conn.execute(
        "INSERT INTO asset_logo (asset_id, source, data) VALUES (?, ?, ?)"
        " ON CONFLICT (asset_id) DO UPDATE SET source = excluded.source, data = excluded.data",
        (asset_id, source, text),
    )


def forget(conn, asset_id: int, *, keep_image: bool = False) -> None:
    """Oublie le choix fait : une crypto reprendra le logo de CoinGecko. `keep_image` : l'image
    déposée reste (id CoinGecko corrigé)."""
    conn.execute(
        "DELETE FROM asset_logo WHERE asset_id = ? AND (source != 'image' OR NOT ?)",
        (asset_id, keep_image),
    )


def all_logos(conn) -> dict[int, dict]:
    """{actif: {source, src}} ; `src` : adresse `data:` prête à afficher, None sans image."""
    out = {}
    for row in conn.execute("SELECT asset_id, source, data FROM asset_logo"):
        src = None
        try:
            kind = media_type(base64.b64decode(row["data"] or "", validate=True))
        except (binascii.Error, ValueError):  # base restaurée, valeur impossible
            kind = None
        if kind:
            src = f"data:{kind};base64,{row['data']}"
        out[row["asset_id"]] = {"source": row["source"], "src": src}
    return out


def shipped(conn) -> dict:
    """Logos livrés avec l'app : ceux des actifs, des comptes et des dettes reconnus."""
    assets = {a.id: brands.of_asset(a) for a in repository.list_assets(conn)}
    accounts = {
        a.id: brands.of_account(a.name, a.institution) for a in repository.list_accounts(conn)
    }
    debts = {d.id: brands.of_account(d.name, d.institution) for d in repository.list_debts(conn)}
    return {
        kind: {key: brands.src(b) for key, b in found.items() if b}
        for kind, found in (("assets", assets), ("accounts", accounts), ("debts", debts))
    }


def missing(conn) -> dict[int, str]:
    """{actif: id CoinGecko} des cryptos dont le logo n'a jamais été demandé."""
    known = {row["asset_id"] for row in conn.execute("SELECT asset_id FROM asset_logo")}
    return {
        a.id: a.coingecko_id
        for a in repository.list_assets(conn)
        if a.id not in known
        and not a.fictive  # démo : rien n'est demandé en ligne (D-140)
        and a.coingecko_id
        and re.fullmatch(coingecko.COIN_ID, a.coingecko_id)
    }


def fetch(client: httpx2.Client, wanted: dict[int, str]) -> dict[int, bytes | None]:
    """Images trouvées ; None : CoinGecko a répondu et n'en a pas de lisible. Un actif absent du
    résultat n'a pas eu de réponse : nouvel essai à la prochaine ouverture."""
    urls = coingecko.get_images(client, sorted(set(wanted.values())), config.coingecko_api_key())
    found: dict[str, bytes | None] = {coin: None for coin in wanted.values() if coin not in urls}
    for coin, url in urls.items():
        try:
            data = coingecko.get_image(client, url, MAX_BYTES)
        except providers.Unreachable:
            break  # source muette ou saturée : les suivantes attendraient autant
        except providers.ProviderError:  # absente, déplacée ou trop lourde : pas redemandée
            data = b""
        found[coin] = data if media_type(data) else None
    return {asset_id: found[coin] for asset_id, coin in wanted.items() if coin in found}
