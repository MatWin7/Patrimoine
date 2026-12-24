"""Cours des cryptomonnaies via l'API publique de CoinGecko (id du type "bitcoin").

La clé « demo » gratuite est facultative (COINGECKO_API_KEY dans .env) ; elle relève la
limite d'appels. Elle part dans un en-tête HTTP, jamais dans le dépôt.
"""

import re
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx2

from app.providers import Price, ProviderError, Unreachable, get_json, last_day, positive_decimal

URL = "https://api.coingecko.com/api/v3/simple/price"
MARKETS_URL = "https://api.coingecko.com/api/v3/coins/markets"
SEARCH_URL = "https://api.coingecko.com/api/v3/search"
HISTORY_URL = "https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart"

# Alphabet fermé d'un id : celui enregistré sur un actif (`CoingeckoId`, D-138).
COIN_ID = r"[a-z0-9][a-z0-9._-]{0,99}"


def get_price(
    client: httpx2.Client, coin_id: str, currency: str = "EUR", api_key: str | None = None
) -> Price:
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    cur = currency.lower()
    params = {"ids": coin_id, "vs_currencies": cur, "include_24hr_change": "true"}
    data = get_json(client, URL, params=params, headers=headers)
    try:
        price = positive_decimal(data[coin_id][cur])
    except (KeyError, TypeError) as err:
        raise ProviderError(f"id {coin_id} introuvable chez CoinGecko") from err
    # La crypto cote en continu : la « veille » est le prix d'il y a 24 h, déduit de la variation.
    change = data[coin_id].get(f"{cur}_24h_change")
    previous = price / (1 + change / 100) if isinstance(change, Decimal) and change > -100 else None
    return Price(price, currency.upper(), "coingecko", datetime.now(UTC), previous)


def get_history(
    client: httpx2.Client, coin_id: str, currency: str = "EUR", api_key: str | None = None
) -> list[tuple[date, Decimal]]:
    """Cours quotidiens des 365 derniers jours (limite de l'API gratuite), D-082. Seuls l'id
    et la devise partent sur le réseau, jamais une date d'achat ni une quantité (règle 3)."""
    if not coin_id.replace("-", "").isalnum():
        raise ProviderError(f"id CoinGecko invalide : {coin_id!r}")
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    params = {"vs_currency": currency.lower(), "days": "365", "interval": "daily"}
    data = get_json(client, HISTORY_URL.format(coin_id=coin_id), params=params, headers=headers)
    out: dict[date, Decimal] = {}
    last = last_day(datetime.now(UTC).date())
    try:
        for stamp, price in data["prices"]:
            day = datetime.fromtimestamp(int(stamp) / 1000, UTC).date()
            if day <= last:
                out[day] = positive_decimal(price)  # le dernier point du jour l'emporte
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as err:
        raise ProviderError(f"historique de {coin_id} illisible") from err
    return sorted(out.items())


def get_market(
    client: httpx2.Client, coin_id: str, currency: str = "EUR", api_key: str | None = None
) -> dict | None:
    """Repères d'une crypto (D-172) : nom, capitalisation et rang, record, jetons en circulation
    et maximum ; None si l'id est inconnu, une valeur absente vaut None. Seul l'id part."""
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    params = {"vs_currency": currency.lower(), "ids": coin_id}
    data = get_json(client, MARKETS_URL, params=params, headers=headers)
    if not isinstance(data, list):
        raise ProviderError("réponse CoinGecko inattendue")
    coin = next((c for c in data if isinstance(c, dict) and c.get("id") == coin_id), None)
    if coin is None:
        return None

    def number(key: str) -> Decimal | None:
        value = coin.get(key)
        return value if isinstance(value, Decimal) and value.is_finite() and value > 0 else None

    try:
        ath_day = datetime.fromisoformat(str(coin.get("ath_date"))).date()
    except ValueError:
        ath_day = None
    name = coin.get("name")
    rank = number("market_cap_rank")
    return {
        "name": name.strip() if isinstance(name, str) and name.strip() else None,
        "price": number("current_price"),
        "market_cap": number("market_cap"),
        "rank": int(rank) if rank else None,
        "ath": number("ath"),
        "ath_date": ath_day,
        "circulating": number("circulating_supply"),
        "max_supply": number("max_supply"),
    }


def search(client: httpx2.Client, text: str, api_key: str | None = None) -> list[dict]:
    """Cryptos dont l'id, le symbole ou le nom ressemble à `text` (« BTC »), la plus grosse
    d'abord : [{id, name, symbol}]. Seul le texte cherché part."""
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    data = get_json(client, SEARCH_URL, params={"query": text}, headers=headers)
    coins = data.get("coins") if isinstance(data, dict) else None
    found = []
    for c in coins if isinstance(coins, list) else ():
        if isinstance(c, dict) and re.fullmatch(COIN_ID, str(c.get("id", ""))):
            found.append({k: str(c.get(k) or "") for k in ("id", "name", "symbol")})
    # Symbole exact d'abord : « BTC » propose Bitcoin avant les jetons qui le citent.
    found.sort(key=lambda c: c["symbol"].upper() != text.upper())
    return found[:6]


# Images des jetons : seule forme d'adresse suivie, sur le seul hôte déclaré (D-173).
IMAGE_BASE = "https://coin-images.coingecko.com/coins/images/"
IMAGE_URL = re.escape(IMAGE_BASE) + r"[\w./-]{1,150}(\?\d{1,20})?"


def get_images(
    client: httpx2.Client, coin_ids: list[str], api_key: str | None = None
) -> dict[str, str]:
    """{id: adresse de son logo, petit format}. Seuls les ids partent."""
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    out = {}
    for start in range(0, len(coin_ids), 100):
        ids = ",".join(coin_ids[start : start + 100])
        params = {"vs_currency": "eur", "ids": ids, "per_page": "100"}
        data = get_json(client, MARKETS_URL, params=params, headers=headers)
        if not isinstance(data, list):
            raise ProviderError("réponse CoinGecko inattendue")
        for coin in data:
            url = coin.get("image") if isinstance(coin, dict) else None
            if isinstance(url, str) and re.fullmatch(IMAGE_URL, url) and ".." not in url:
                out[str(coin.get("id"))] = url.replace("/large/", "/small/")
    return {coin: url for coin, url in out.items() if coin in coin_ids}


def get_image(client: httpx2.Client, url: str, limit: int) -> bytes:
    """Image d'un jeton, lue morceau par morceau et abandonnée au-delà de `limit` octets. La clé
    CoinGecko ne part pas avec."""
    try:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            data = b""
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > limit:
                    raise ProviderError("image trop lourde")
            return data
    except httpx2.HTTPStatusError as err:
        code = err.response.status_code
        busy = code == 429 or code >= 500  # passager : à redemander plus tard
        raise (Unreachable if busy else ProviderError)(f"réponse HTTP {code}") from err
    except httpx2.HTTPError as err:
        raise Unreachable(f"source injoignable ({type(err).__name__})") from err
