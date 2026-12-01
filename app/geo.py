"""Exposition géographique du patrimoine (D-156) : où les placements sont investis, par pays.

Fonctions pures. Une répartition est un dict {code pays: part en %} ; codes ISO 3166-1
alpha-2, plus EZ (zone euro, sans pays précis) et ZZ (« Autres » : or, crypto, petits pays).
La part qui manque pour atteindre 100 % va dans ZZ.

D'où vient la répartition d'un actif, dans l'ordre :
1. celle saisie dans sa fiche (table asset_country) ;
2. sinon une répartition devinée sans réseau : pays de l'ISIN ou de la place de cotation d'une
   action, indice reconnu dans le nom d'un ETF ou d'un fonds, devise d'un stablecoin, France
   pour l'immobilier, les SCPI et les fonds euros, « Autres » (ZZ) pour l'or et les cryptos ;
3. sinon « Non renseigné ».
Espèces et livrets : France pour l'euro (banque française), sinon le pays de la devise.
"""

from collections.abc import Iterable
from decimal import Decimal

from app.models import FICTIVE_MARK, Asset
from app.pays import NOMS

ZERO = Decimal(0)
CENT = Decimal(100)
ZONE_EURO = "EZ"
MONDE = "ZZ"
NOMS_ZONES = {ZONE_EURO: "Zone euro", MONDE: "Autres"}


def nom(code: str) -> str:
    return NOMS_ZONES.get(code) or NOMS.get(code, code)


def codes_valides() -> frozenset[str]:
    return frozenset(NOMS) | frozenset(NOMS_ZONES)


def _d(parts: dict[str, str]) -> dict[str, Decimal]:
    return {code: Decimal(value) for code, value in parts.items()}


# fmt: off
# Modèles des grands indices, parts en %. Sources (D-158), relevées le 01/12/2026 :
# - MSCI World et Emerging Markets : fichiers des positions SPDR au 30/11/2026 (SPPW, SPYM),
#   pays par pays, recoupés avec les fiches MSCI au 30/10/2026 (États-Unis 72,77 %, Taïwan
#   28,88 %…) ; ACWI = 88,7 % World + 11,3 % Emerging, calé sur la fiche MSCI ACWI (États-Unis
#   64,63 %) ;
# - Stoxx Europe 600 et Euro Stoxx 50 : fiches STOXX au 30/10/2026 (dix premiers pays ; le
#   reste du Stoxx 600 d'après le poids de ces pays dans le MSCI World).
# Le reste va dans ZZ. À revoir une fois par an.
MODELES: dict[str, tuple[str, dict[str, Decimal]]] = {
    "msci-world": (
        "MSCI World",
        _d(
            {
                "US": "72.88", "JP": "5.65", "GB": "3.55", "CA": "3.42", "CH": "2.38",
                "FR": "2.29", "DE": "2.08", "AU": "1.56", "NL": "1.2", "ES": "0.94", "SE": "0.85",
                "IT": "0.75", "HK": "0.44", "DK": "0.41", "SG": "0.38", "BE": "0.29", "IL": "0.26",
                "FI": "0.25", "NO": "0.15", "IE": "0.1", "AT": "0.08", "PT": "0.05", "NZ": "0.04",
            }
        ),
    ),
    "msci-acwi": (
        "MSCI ACWI, FTSE All-World",
        _d(
            {
                "US": "64.64", "JP": "5.01", "GB": "3.14", "TW": "3.06", "CA": "3.03",
                "CN": "2.28", "CH": "2.11", "KR": "2.05", "FR": "2.03", "DE": "1.84", "IN": "1.56",
                "AU": "1.38", "NL": "1.06", "ES": "0.83", "SE": "0.75", "IT": "0.66", "BR": "0.46",
                "HK": "0.39", "DK": "0.36", "ZA": "0.34", "SG": "0.33", "SA": "0.29", "BE": "0.25",
                "IL": "0.23", "FI": "0.22", "MX": "0.2", "AE": "0.18", "NO": "0.13", "PL": "0.13",
                "MY": "0.11", "TH": "0.1", "IE": "0.08", "QA": "0.07", "AT": "0.07", "GR": "0.06",
                "KW": "0.06", "ID": "0.05",
            }
        ),
    ),
    "sp-500": ("S&P 500, MSCI USA", _d({"US": "100"})),
    "nasdaq-100": ("Nasdaq 100", _d({"US": "96", "GB": "1.5", "NL": "1", "CN": "1"})),
    "stoxx-600": (
        "Stoxx Europe 600, MSCI Europe",
        _d(
            {
                "GB": "23.4", "CH": "14.6", "FR": "14.5", "DE": "13.1", "NL": "7.6", "ES": "5.6",
                "IT": "5.4", "SE": "4.9", "DK": "2.7", "BE": "1.9", "FI": "1.6", "NO": "1",
                "IE": "0.7", "AT": "0.5", "PT": "0.3",
            }
        ),
    ),
    "euro-stoxx-50": (
        "Euro Stoxx 50",
        _d(
            {
                "FR": "32", "DE": "29.8", "NL": "13.9", "ES": "10.7", "IT": "8.5", "BE": "2.9",
                "FI": "2.2",
            }
        ),
    ),
    "msci-em": (
        "MSCI Emerging Markets",
        _d(
            {
                "TW": "27.16", "CN": "20.26", "KR": "18.2", "IN": "13.85", "BR": "4.11",
                "ZA": "3.06", "SA": "2.57", "MX": "1.79", "AE": "1.6", "PL": "1.17", "MY": "0.98",
                "TH": "0.93", "QA": "0.63", "GR": "0.58", "KW": "0.54", "ID": "0.45", "PE": "0.39",
                "CL": "0.37", "TR": "0.35", "HU": "0.29", "PH": "0.26", "CO": "0.16", "CZ": "0.14",
                "KY": "0.08", "EG": "0.06",
            }
        ),
    ),
    "cac-40": ("CAC 40", _d({"FR": "100"})),
    "dax": ("DAX", _d({"DE": "100"})),
    "japon": ("Japon (MSCI Japan, Topix, Nikkei)", _d({"JP": "100"})),
    "chine": ("Chine (MSCI China)", _d({"CN": "100"})),
    "inde": ("Inde (MSCI India)", _d({"IN": "100"})),
}

# Indice reconnu dans le nom d'un ETF ou d'un fonds : le premier motif trouvé l'emporte
# (« MSCI World » avant « World », « Emerging » avant « World »).
MOTIFS = [
    (("acwi", "all-world", "all world", "all country"), "msci-acwi"),
    (("emerging", "émergent", "emergent"), "msci-em"),
    (("world", "monde"), "msci-world"),
    (("s&p 500", "s&p500", "sp 500", "sp500", "msci usa", "us 500", "usa"), "sp-500"),
    (("nasdaq",), "nasdaq-100"),
    (("stoxx europe 600", "stoxx 600", "europe 600", "msci europe", "msci emu"), "stoxx-600"),
    (("euro stoxx 50", "eurostoxx 50", "stoxx 50"), "euro-stoxx-50"),
    (("cac 40", "cac40"), "cac-40"),
    (("dax",), "dax"),
    (("japan", "japon", "topix", "nikkei"), "japon"),
    (("china", "chine"), "chine"),
    (("india", "inde "), "inde"),
]

# Place de cotation Yahoo -> pays (action sans ISIN). Sans suffixe : cotée aux États-Unis.
PLACES = {
    "PA": "FR", "DE": "DE", "F": "DE", "AS": "NL", "MI": "IT", "MC": "ES", "L": "GB",
    "SW": "CH", "BR": "BE", "LS": "PT", "ST": "SE", "CO": "DK", "HE": "FI", "OL": "NO",
    "VI": "AT", "IR": "IE", "TO": "CA", "V": "CA", "T": "JP", "HK": "HK", "AX": "AU",
    "SI": "SG", "KS": "KR", "TW": "TW", "NS": "IN", "BO": "IN", "SA": "BR",
}
DEVISES = {
    "EUR": ZONE_EURO, "USD": "US", "GBP": "GB", "CHF": "CH", "JPY": "JP", "CAD": "CA",
    "AUD": "AU", "SEK": "SE", "NOK": "NO", "DKK": "DK", "HKD": "HK", "SGD": "SG",
    "CNY": "CN", "PLN": "PL", "CZK": "CZ", "HUF": "HU", "TRY": "TR", "BRL": "BR",
    "MXN": "MX", "INR": "IN", "KRW": "KR", "NZD": "NZ", "ZAR": "ZA",
}
# Stablecoins (id CoinGecko ou symbole) -> devise suivie.
STABLECOINS = {
    "tether": "USD", "usd-coin": "USD", "dai": "USD", "first-digital-usd": "USD",
    "true-usd": "USD", "paypal-usd": "USD", "binance-usd": "USD", "pax-dollar": "USD",
    "ethena-usde": "USD", "euro-coin": "EUR", "stasis-eurs": "EUR", "eurite": "EUR",
    "USDT": "USD", "USDC": "USD", "DAI": "USD", "FDUSD": "USD", "TUSD": "USD", "PYUSD": "USD",
    "BUSD": "USD", "USDP": "USD", "USDE": "USD", "EURC": "EUR", "EURS": "EUR", "EURI": "EUR",
}
# fmt: on
# Continents (vue « Par continent ») : découpage courant des gérants, Mexique en Amérique
# latine, Turquie et Russie en Europe, Moyen-Orient en Asie. Zone euro : Europe ; ZZ : Autres.
CONTINENTS: dict[str, tuple[str, str]] = {
    "amerique-nord": ("Amérique du Nord", "US CA BM GL PM UM"),
    "amerique-latine": (
        "Amérique latine",
        "MX GT BZ SV HN NI CR PA CU JM HT DO PR BS BB TT AG DM GD KN LC VC AI AW BL BQ CW KY "
        "MF MQ GP MS SX TC VG VI CO VE EC PE BO BR PY UY AR CL GY SR GF FK GS BV",
    ),
    "europe": (
        "Europe",
        "FR DE IT ES PT NL BE LU IE GB CH AT DK SE NO FI IS PL CZ SK HU SI HR RO BG GR CY MT "
        "EE LV LT LI MC SM VA AD AL BA ME MK RS XK MD UA BY RU TR FO GI GG JE IM AX SJ EZ",
    ),
    "asie": (
        "Asie",
        "JP CN HK MO TW KR KP IN PK BD LK NP BT MV AF IR IQ SY LB JO IL PS SA AE QA KW BH OM YE "
        "KZ UZ TM KG TJ MN AM AZ GE TH VN LA KH MM MY SG ID PH BN TL IO",
    ),
    "afrique": (
        "Afrique",
        "ZA EG MA DZ TN LY SD SS NG GH CI SN ML BF NE TD CM GA GQ CG CD CF AO ZM ZW MZ MW TZ KE "
        "UG RW BI ET ER DJ SO MG MU SC KM RE YT NA BW LS SZ MR GM GW GN SL LR TG BJ CV ST EH SH",
    ),
    "oceanie": (
        "Océanie",
        "AU NZ PG FJ SB VU NC PF WS TO TV KI NR MH FM PW GU MP AS CK NU TK WF PN NF CX CC HM TF",
    ),
}
CONTINENT_AUTRES = ("autres", "Autres")
CONTINENT_DE = {code: key for key, (_, codes) in CONTINENTS.items() for code in codes.split()}


def continent(code: str) -> tuple[str, str]:
    """(clé, nom) du continent d'un code pays ; ZZ et code hors liste : Autres."""
    key = CONTINENT_DE.get(code)
    return (key, CONTINENTS[key][0]) if key else CONTINENT_AUTRES


FRANCE = frozenset({"fonds_euros", "scpi", "immobilier"})


def _modele(nom_actif: str) -> str | None:
    texte = f" {nom_actif.lower()} "
    for motifs, cle in MOTIFS:
        if any(m in texte for m in motifs):
            return cle
    return None


def modele_du_nom(nom: str) -> str | None:
    """Clé du modèle d'indice reconnu dans un nom (fonds, indice), sinon None (D-158)."""
    return _modele(nom)


def _symbole(asset: Asset) -> str | None:
    """Symbole d'une crypto d'après son ticker Yahoo (USDC-EUR -> USDC ; démo : DEMO~USDC)."""
    if asset.ticker:
        return asset.ticker.split(FICTIVE_MARK)[-1].split("-")[0].upper()
    return None


def devine(asset: Asset) -> tuple[str, dict[str, Decimal]] | None:
    """Répartition devinée sans réseau, avec sa raison en quelques mots ; None si rien."""
    classe = asset.asset_class
    if classe == "crypto":
        devise = STABLECOINS.get(asset.coingecko_id or "") or STABLECOINS.get(_symbole(asset) or "")
        if devise:
            return f"stablecoin en {devise}", {DEVISES[devise]: CENT}
        return "crypto : Autres", {MONDE: CENT}
    if classe in FRANCE:
        return "France par défaut", {"FR": CENT}
    if classe == "or":
        return "or : Autres", {MONDE: CENT}
    if classe in ("etf", "fonds"):
        cle = _modele(asset.name)
        return (f"indice {MODELES[cle][0]}", dict(MODELES[cle][1])) if cle else None
    if classe in ("action", "obligation"):
        if asset.isin and asset.isin[:2] in NOMS:
            return "pays de l'ISIN", {asset.isin[:2]: CENT}
        if classe == "action" and asset.ticker and not asset.ticker.startswith("^"):
            place = asset.ticker.rsplit(".", 1)[1].upper() if "." in asset.ticker else ""
            pays = PLACES.get(place) if place else "US"
            if pays:
                return "place de cotation", {pays: CENT}
    return None


def complete(parts: dict[str, Decimal]) -> dict[str, Decimal]:
    """Parts ramenées à 100 % : le manque va dans ZZ, un total au-dessus de 100 est réduit."""
    total = sum(parts.values(), ZERO)
    if total <= 0:
        return {}
    if total > CENT:
        return {code: value * CENT / total for code, value in parts.items()}
    out = {code: value for code, value in parts.items() if value > 0}
    if total < CENT:
        out[MONDE] = out.get(MONDE, ZERO) + CENT - total
    return out


def especes(devise: str) -> str:
    """Pays des espèces d'un compte : France pour l'euro, sinon le pays de la devise."""
    return "FR" if devise == "EUR" else DEVISES.get(devise, MONDE)


def exposition(
    lignes: Iterable[tuple[Asset | None, Decimal | None, str]],
    saisies: dict[int, dict[str, Decimal]],
) -> dict:
    """Valeur en EUR par pays.

    `lignes` : (actif, valeur en EUR, devise) ; actif None = espèces dans cette devise. Les
    valeurs nulles, négatives ou inconnues sont laissées de côté (comme la répartition).
    Renvoie {"pays": {code: valeur}, "manquants": {nom d'actif: valeur},
    "devines": {nom d'actif: raison}, "total": valeur}.
    """
    pays: dict[str, Decimal] = {}
    manquants: dict[str, Decimal] = {}
    devines: dict[str, str] = {}
    total = ZERO
    for asset, valeur, devise in lignes:
        if valeur is None or valeur <= 0:
            continue
        total += valeur
        if asset is None:
            parts = {especes(devise): CENT}
        elif saisies.get(asset.id):
            parts = complete(saisies[asset.id])
        else:
            guess = devine(asset)
            if guess is None:
                manquants[asset.name] = manquants.get(asset.name, ZERO) + valeur
                continue
            devines[asset.name] = guess[0]
            parts = complete(guess[1])
        for code, part in parts.items():
            pays[code] = pays.get(code, ZERO) + valeur * part / CENT
    return {"pays": pays, "manquants": manquants, "devines": devines, "total": total}
