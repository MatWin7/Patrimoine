"""Recherche d'un placement par son nom, son ISIN ou son ticker (D-196) : actions, ETF et fonds
chez Yahoo, cryptos chez CoinGecko, grandes sociétés livrées avec l'app. Seul le texte tapé part
(règle 3).
"""

import re

import httpx2

from app import brands, tickers
from app.providers import ProviderError, coingecko, yahoo

LIMIT = 6
# Bourses allemandes où presque rien ne s'échange.
FLOORS = ("F", "SG", "DU", "HM", "MU", "HA", "BE")
ALTERNATIVE = ("NX", "XD", "XC")  # plateformes qui recopient une cotation principale
PLACES = {
    "PAR": "Paris", "Swiss": "Suisse", "XETRA": "Allemagne", "Milan": "Milan",
    "Frankfurt": "Francfort", "London": "Londres", "Brussels": "Bruxelles", "Vienna": "Vienne",
    "Lisbon": "Lisbonne", "NYSEArca": "New York", "NYSE": "New York",
}  # fmt: skip
CLASSES = {"EQUITY": "action", "ETF": "etf", "MUTUALFUND": "fonds"}
# Au-delà de ce rang, une crypto ne passe avant un titre que si rien d'autre ne correspond : chaque
# action connue a des jetons à son nom.
TOP_COINS = 300

# La recherche part pendant qu'on tape : ce qui est privé se reconnaît dès son début, et n'importe
# où dans le texte. Pays dont les comptes ont un IBAN et qu'un Français peut avoir.
IBAN_COUNTRIES = (
    "AT|BE|BG|CH|CY|CZ|DE|DK|EE|ES|FI|FR|GB|GR|HR|HU|IE|IS|IT|LI|LT|LU|LV|MA|MC|MT|NL|NO|PL|PT|RO"
    "|SE|SI|SK|SM|TN|TR"
)
IBAN_START = re.compile(rf"\b({IBAN_COUNTRIES}) ?\d ?\d ?[A-Z0-9]")
IBAN_ANYWHERE = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")
ADDRESS_START = re.compile(r"\b(0X[0-9A-F]|BC1|LTC1|ADDR1|[XYZ]PUB)")
AMOUNT = re.compile(
    r"\d\s*(€|\$|£|EUROS?\b|DOLLARS?\b)|[€$£]\s*\d"
    r"|^\D?[\d.,\s]+K?\s*(EUR|USD|USDT|USDC|CHF|GBP)?$"
)
GROUPED = re.compile(r"\b\d{1,3}([ .,]\d{3})+\b|\d{5,}")  # « 12 500 », numéro de compte
# Mots à chiffres permis : ticker asiatique (005930.KS), fonds de Yahoo (0P0000WH6O.F), nombre collé
# à un nom (stoxx600, 21shares).
CODES = re.compile(
    r"\d{4,6}\.[A-Z]{1,3}|0P0[A-Z0-9]{7}(\.[A-Z]{1,2})?|[A-Z]+\d{1,4}X?(\.[A-Z]{1,2})?|\d{1,4}[A-Z]+"
)


def _is_isin(text: str) -> bool:
    """Douze caractères et la bonne clé de contrôle : le début d'un IBAN peut avoir la forme. Dans
    ces pays, le code d'un ISIN commence par 0 (00 en France), sauf au Luxembourg et en Finlande."""
    if not tickers.ISIN.match(text):
        return False
    if re.match(IBAN_COUNTRIES, text) and text[2] != "0" and text[:2] not in ("LU", "FI"):
        return False
    if text.startswith("FR") and text[3] != "0":
        return False
    digits = "".join(str(int(c, 36)) for c in text)
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (2 if i % 2 else 1)
        total += n // 10 + n % 10
    return total % 10 == 0


def private(text: str) -> bool:
    """Texte à ne jamais envoyer : IBAN ou adresse de portefeuille, même incomplets, montant,
    numéro de compte. Au moindre doute, refusé : un nom se tape autrement."""
    words = [w for w in re.split(r"[^\w.]+", text.upper()) if w]
    unknown = [w for w in words if not _is_isin(w)]
    rest = [w for w in unknown if not CODES.fullmatch(w)]
    if not re.search(r"[^\W\d_]", text) and not all(CODES.fullmatch(w) for w in words):
        return True
    if any(len(w) >= 8 and re.search(r"\d", w) and re.search(r"[A-Z]", w) for w in rest):
        return True
    spaced = " ".join(re.sub(r"[\W_]+", " ", " ".join(unknown)).split())
    compact = spaced.replace(" ", "")
    iban = any(len(re.findall(r"\d", m)) > 9 for m in IBAN_ANYWHERE.findall(compact))
    return bool(
        iban
        or IBAN_START.search(spaced)
        or ADDRESS_START.search(spaced)
        or GROUPED.search(" ".join(rest))
        or AMOUNT.search(text.upper())
    )


def _compact(text: str) -> str:
    return brands._plain(text).replace(" ", "")


def _suffix(symbol: str) -> str:
    return symbol.rpartition(".")[2] if "." in symbol else ""


def short_name(name: str) -> str:
    """« Amundi Index Solutions - Amundi MSCI World » → « Amundi MSCI World » : Yahoo met la société
    de gestion devant le nom du fonds."""
    return re.sub(r"^(\w+)\b.* - (?=\1\b)", "", name)


def _title(symbol: str, name: str, asset_class: str, place: str | None, isin: str | None) -> dict:
    return {
        "ticker": symbol,
        "coingecko_id": None,
        "isin": isin or tickers.isin_of(symbol),
        "name": short_name(name),
        "asset_class": asset_class,
        "place": PLACES.get(place or "", place),
    }


def _companies(text: str) -> list[dict]:
    """Grandes sociétés dont l'app connaît le nom : « total energies » donne Paris, que Yahoo
    oublie. Sans réseau."""
    wanted = _compact(text)
    found = []
    for brand in brands.catalogue():
        if brand.tickers and _compact(brand.name).startswith(wanted):
            ticker = brand.tickers[0]
            isin = brand.isins[0] if brand.isins else None
            place = "PAR" if ticker.endswith(".PA") else None
            found.append(_title(ticker, brand.name, "action", place, isin))
    return found[:2]


def _main_places(quotes: list[dict]) -> list[dict]:
    """Sans les places secondaires d'un titre coté aussi ailleurs. L'ordre reste."""

    def key(q: dict) -> str:  # le nom, parfois coupé par Yahoo
        return _compact(short_name(q["name"] or q["symbol"]))[:16]

    def minor(q: dict) -> bool:
        suffix = _suffix(q["symbol"])
        listed = q["kind"] != "MUTUALFUND"
        return listed and (suffix in (*FLOORS, *ALTERNATIVE) or q["place"] == "OTC Markets")

    main = {key(q) for q in quotes if not minor(q)}
    return [q for q in quotes if not minor(q) or key(q) not in main]


def _titles(client: httpx2.Client, text: str) -> list[dict]:
    isin = text.upper() if _is_isin(text.upper()) else None
    quotes = yahoo.find(client, text)
    if isin and quotes and quotes[0]["name"]:
        # Yahoo ne donne souvent qu'une cotation par ISIN : son nom trouve les autres places.
        name = quotes[0]["name"]
        try:
            quotes += [q for q in yahoo.find(client, name) if q["name"] == name]
        except ProviderError:
            pass  # la première cotation suffit
    quotes = _main_places(quotes)
    return [
        _title(q["symbol"], q["name"] or q["symbol"], CLASSES[q["kind"]], q["place"], isin)
        for q in quotes
    ]


def _coins(client: httpx2.Client, text: str, api_key: str | None) -> tuple[list, list, list]:
    """Cryptos à montrer avant les titres (connues, nom ou symbole exact), les autres classées par
    CoinGecko, et celles qu'il ne classe pas."""
    first, others, unranked = [], [], []
    for c in coingecko.search(client, text, api_key):
        coin = {
            "ticker": None,
            "coingecko_id": c["id"],
            "isin": None,
            "name": c["name"] or c["id"],
            "asset_class": "crypto",
            "place": c["symbol"],
        }
        known = c["rank"] is not None and c["rank"] <= TOP_COINS
        same = text.lower() in (c["id"], c["name"].lower(), c["symbol"].lower())
        rest = others if c["rank"] is not None else unranked
        (first if known and same else rest).append(coin)
    return first, others, unranked


def placements(client: httpx2.Client, text: str, api_key: str | None = None) -> list[dict]:
    """Placements qui ressemblent à `text`, au plus LIMIT. Une source muette n'empêche pas l'autre ;
    ProviderError si rien n'a répondu et que l'app ne trouve rien seule."""
    is_isin = _is_isin(text.upper())
    local = [] if is_isin else _companies(text)
    failures = 0
    try:
        titles = _titles(client, text)
    except ProviderError:
        titles, failures = [], 1
    first, others, unranked = [], [], []
    if not is_isin:
        try:
            first, others, unranked = _coins(client, text, api_key)
        except ProviderError:
            failures += 1
    # Une société connue de l'app passe devant sauf si Yahoo la donne déjà, à son rang.
    known = {t["ticker"] for t in titles}
    local = [t for t in local if t["ticker"] not in known]
    found = first + local + titles
    found += others[:2] if found else others + unranked
    unique = {t["ticker"] or t["coingecko_id"]: t for t in reversed(found)}
    if not found and failures == (1 if is_isin else 2):
        raise ProviderError("aucune source n'a répondu")
    return list(reversed(unique.values()))[:LIMIT]
