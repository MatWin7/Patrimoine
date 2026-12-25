"""Cours des actions et ETF via l'URL publique de graphiques de Yahoo Finance (D-019).

Pas de bibliothèque yfinance : un seul appel GET suffit, la réponse est du JSON.
Exemple : https://query1.finance.yahoo.com/v8/finance/chart/CW8.PA?range=1d&interval=1d
L'historique (get_history) vient de la même URL, sur une période donnée (jalon 6).
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from urllib.parse import quote

import httpx2

from app.providers import Price, ProviderError, get_json, last_day, positive_decimal

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
SEARCH = "https://query1.finance.yahoo.com/v1/finance/search"
# Indices dont Yahoo ne donne pas la devise (`currency` nul dans sa réponse, relevé le
# 2026-11-16) : devise connue de l'indice, pour ne pas le refuser.
KNOWN_CURRENCIES = {"^STOXX50E": "EUR"}


# Places qui cotent en centièmes de la devise : Londres en pence (« GBp », parfois « GBX »),
# Johannesburg en cents (« ZAc »), Tel-Aviv en agorot (« ILA »). Yahoo le signale par ce code,
# relevé le 2026-11-16 sur SHEL.L (3 732,5 « GBp » pour 37,325 livres). Lu sans cette table,
# le cours passait pour des livres et la ligne valait cent fois trop (D-138).
MINOR_UNITS = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ILA": "ILS"}
HUNDRED = Decimal("100")


def _currency(meta: dict, ticker: str) -> tuple[str, Decimal]:
    """Devise de cotation et diviseur à appliquer aux cours (100 pour une cotation en
    centièmes, sinon 1) : celle que donne Yahoo (trois lettres), sinon celle connue de l'indice,
    sinon une erreur claire plutôt qu'une devise « NONE » qui ferait échouer la conversion."""
    value = meta.get("currency")
    if value in MINOR_UNITS:
        return MINOR_UNITS[value], HUNDRED
    if isinstance(value, str) and len(value) == 3 and value.isalpha():
        return value.upper(), Decimal("1")
    known = KNOWN_CURRENCIES.get(ticker.upper())
    if known:
        return known, Decimal("1")
    raise ProviderError(f"devise de {ticker} inconnue chez Yahoo")


def get_price(client: httpx2.Client, ticker: str) -> Price:
    data = get_json(
        client,
        URL.format(ticker=quote(ticker, safe="")),
        params={"range": "1d", "interval": "1d"},
    )
    try:
        meta = data["chart"]["result"][0]["meta"]
        price = positive_decimal(meta["regularMarketPrice"])
    except (KeyError, IndexError, TypeError) as err:
        raise ProviderError(f"ticker {ticker} introuvable chez Yahoo") from err
    currency, unit = _currency(meta, ticker)
    previous = meta.get("chartPreviousClose") or meta.get("previousClose")
    previous = previous / unit if isinstance(previous, Decimal) and previous > 0 else None
    return Price(price / unit, currency, "yahoo", datetime.now(UTC), previous)


# Type d'instrument de Yahoo -> classe d'actif de l'app (D-155). Les autres types (indice,
# future, devise...) n'ont pas de classe : le champ reste à choisir.
CLASSES = {"ETF": "etf", "EQUITY": "action", "MUTUALFUND": "fonds", "CRYPTOCURRENCY": "crypto"}


def get_info(client: httpx2.Client, ticker: str) -> dict:
    """Fiche d'un ticker d'après une seule réponse de graphique (D-155) : nom, devise, classe,
    place de cotation ; cours, plus bas et plus haut sur un an, dividendes de deux ans
    [(détachement, montant par action)] (D-172). Une information absente chez Yahoo vaut None.
    Seul le ticker part."""
    data = get_json(
        client,
        URL.format(ticker=quote(ticker, safe="")),
        params={"range": "2y", "interval": "1mo", "events": "div"},
    )
    try:
        result = data["chart"]["result"][0]
        meta = result["meta"]
        price = positive_decimal(meta["regularMarketPrice"])
    except (KeyError, IndexError, TypeError) as err:
        raise ProviderError(f"ticker {ticker} introuvable chez Yahoo") from err
    try:
        currency, unit = _currency(meta, ticker)
    except ProviderError:
        currency, unit = None, Decimal("1")

    def yearly(key: str) -> Decimal | None:
        value = meta.get(key)
        return value / unit if isinstance(value, Decimal) and value > 0 else None

    offset = int(meta.get("gmtoffset") or 0)
    name = meta.get("longName") or meta.get("shortName")
    exchange = meta.get("fullExchangeName") or meta.get("exchangeName")
    return {
        "name": name.strip() if isinstance(name, str) and name.strip() else None,
        "currency": currency,
        "asset_class": CLASSES.get(meta.get("instrumentType")),
        "exchange": exchange if isinstance(exchange, str) and exchange else None,
        "price": price / unit,
        "low": yearly("fiftyTwoWeekLow"),
        "high": yearly("fiftyTwoWeekHigh"),
        "dividends": [(d, a) for d, a, _ in _dividends(result, offset, currency or "", unit)],
    }


def get_sector(client: httpx2.Client, ticker: str) -> str | None:
    """Secteur d'une action d'après la recherche Yahoo (D-159), en anglais (« Technology ») ;
    None si Yahoo ne le donne pas. Seul le ticker part, vers le même hôte que la recherche."""
    data = get_json(client, SEARCH, params={"q": ticker, "quotesCount": 5, "newsCount": 0})
    quotes = data.get("quotes") if isinstance(data, dict) else None
    for q in quotes if isinstance(quotes, list) else ():
        if isinstance(q, dict) and str(q.get("symbol", "")).upper() == ticker:
            sector = q.get("sectorDisp") or q.get("sector")
            return sector.strip() if isinstance(sector, str) and sector.strip() else None
    return None


def get_history(
    client: httpx2.Client, ticker: str, start: date, end: date
) -> tuple[str, list[tuple[date, Decimal]]]:
    """Clôtures quotidiennes de `start` à `end` inclus : (devise, [(jour, clôture), ...]).

    Même URL que get_price, avec une période (period1/period2, en secondes Unix) au lieu de
    range=1d. Le jour de chaque clôture est celui de la place de cotation (décalage gmtoffset).
    Le jour en cours a une « clôture » provisoire (dernier cours) : elle est corrigée au
    prochain appel, qui redemande les derniers jours.
    """
    return _chart_history(client, ticker, start, end)[:2]


def get_history_and_events(
    client: httpx2.Client, ticker: str, start: date, end: date
) -> tuple[
    str,
    list[tuple[date, Decimal]],
    list[tuple[date, Decimal, Decimal]],
    list[tuple[date, Decimal, str]],
]:
    """Comme get_history, plus les divisions de la période (D-163) : [(jour, to, from)], « 10
    pour 1 » donnant (jour, 10, 1), et les dividendes (D-171) : [(détachement, montant brut par
    action, devise)]. Même requête, avec `events=div,split` : rien de plus ne part que le ticker
    et deux dates (règle 3). Clôtures et dividendes de Yahoo sont déjà ajustés des divisions."""
    return _chart_history(client, ticker, start, end, events=True)


BEFORE_START = timedelta(days=7)  # marge avant le début demandé (fuseau de la place)


def _chart_history(client, ticker: str, start: date, end: date, *, events: bool = False):
    period1 = int(datetime.combine(start, time(), UTC).timestamp())
    period2 = int(datetime.combine(end + timedelta(days=1), time(), UTC).timestamp())
    params = {"period1": period1, "period2": period2, "interval": "1d"}
    if events:
        params["events"] = "div,split"
    data = get_json(client, URL.format(ticker=quote(ticker, safe="")), params=params)
    try:
        result = data["chart"]["result"][0]
        meta = result["meta"]
        offset = int(meta.get("gmtoffset") or 0)
        stamps = result.get("timestamp") or []
        closes = result["indicators"]["quote"][0].get("close") or []
    except (KeyError, IndexError, TypeError, ValueError) as err:
        raise ProviderError(f"historique de {ticker} introuvable chez Yahoo") from err
    currency, unit = _currency(meta, ticker)
    first, last = start - BEFORE_START, last_day(end)  # hors de la période demandée : ignoré
    history = {}
    try:
        for stamp, close in zip(stamps, closes, strict=False):
            # Jour sans cotation : close vaut null.
            if isinstance(close, Decimal) and close.is_finite() and close > 0:
                day = datetime.fromtimestamp(int(stamp) + offset, UTC).date()
                if first <= day <= last:
                    history[day] = close / unit
    except (TypeError, ValueError, OverflowError, OSError) as err:
        raise ProviderError(f"historique de {ticker} illisible") from err
    closes = sorted(history.items())
    if not events:
        return currency, closes, [], []
    splits = [s for s in _splits(result, offset) if s[0] <= last]
    paid = [d for d in _dividends(result, offset, currency, unit) if d[0] <= last]
    return currency, closes, splits, paid


def _dividends(
    result: dict, offset: int, currency: str, unit: Decimal
) -> list[tuple[date, Decimal, str]]:
    """Dividendes lus dans `events.dividends` ({horodatage: {date, amount}}), dans la devise du
    cours : en pence comme lui à Londres, d'où `unit` (vérifié sur SHEL.L). Une entrée
    illisible est laissée de côté, sans faire échouer les cours."""
    events = result.get("events")
    found = events.get("dividends") if isinstance(events, dict) else None
    out = {}
    for item in found.values() if isinstance(found, dict) else ():
        try:
            day = datetime.fromtimestamp(int(item["date"]) + offset, UTC).date()
            amount = Decimal(str(item["amount"]))
        except (KeyError, TypeError, ValueError, ArithmeticError, OverflowError, OSError):
            continue
        if amount.is_finite() and amount > 0:
            out[day] = amount / unit
    return [(d, a, currency) for d, a in sorted(out.items())]


def _splits(result: dict, offset: int) -> list[tuple[date, Decimal, Decimal]]:
    """Divisions lues dans `events.splits` ({horodatage: {date, numerator, denominator}}).
    Une entrée illisible ou un rapport nul est laissé de côté, sans faire échouer les cours."""
    events = result.get("events")
    found = events.get("splits") if isinstance(events, dict) else None
    out = {}
    for item in found.values() if isinstance(found, dict) else ():
        try:
            day = datetime.fromtimestamp(int(item["date"]) + offset, UTC).date()
            to_shares = Decimal(str(item["numerator"]))
            from_shares = Decimal(str(item["denominator"]))
        except (KeyError, TypeError, ValueError, ArithmeticError, OverflowError, OSError):
            continue
        if to_shares.is_finite() and from_shares.is_finite() and to_shares > 0 < from_shares:
            if to_shares != from_shares:
                out[day] = (to_shares, from_shares)
    return [(d, t, f) for d, (t, f) in sorted(out.items())]


def find(client: httpx2.Client, query: str) -> list[dict]:
    """Titres trouvés par Yahoo pour un ISIN, un nom ou un ticker : [{symbol, name, kind, place}],
    du plus au moins ressemblant (D-196). Seul le texte cherché part, jamais un montant."""
    data = get_json(client, SEARCH, params={"q": query, "quotesCount": 10, "newsCount": 0})
    try:
        quotes = data["quotes"]
    except (KeyError, TypeError) as err:
        raise ProviderError("réponse de recherche Yahoo inattendue") from err
    return [
        {
            "symbol": str(q["symbol"]).upper(),
            "name": q.get("longname") or q.get("shortname"),
            "kind": q["quoteType"],
            "place": q.get("exchDisp"),
        }
        for q in quotes
        if isinstance(q, dict)
        and q.get("symbol")
        and q.get("quoteType") in ("EQUITY", "ETF", "MUTUALFUND")
    ]


def search(client: httpx2.Client, query: str) -> list[dict]:
    """Actions et ETF d'un ISIN ou d'un nom (D-083) : [{symbol, name}, ...]."""
    return [
        {"symbol": q["symbol"], "name": q["name"]}
        for q in find(client, query)
        if q["kind"] != "MUTUALFUND"
    ]
