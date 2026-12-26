"""Routes qui testent un identifiant avant de créer un actif : cours d'un ticker ou d'un id
CoinGecko, ticker Yahoo d'un ISIN (D-083). Seul l'identifiant public part sur le réseau."""

import re
from datetime import date

from fastapi import APIRouter, HTTPException

from app import (
    config,
    db,
    dividends,
    prices,
    providers,
    recherche,
    repository,
    secteurs,
    tickers,
)
from app.api.common import pct, price_text
from app.api.deps import HttpClient
from app.portfolio import ratio
from app.providers import coingecko, yahoo
from app.schemas import SearchIn, plain

router = APIRouter()


@router.get("/api/quote")
def check_quote(
    client: HttpClient, ticker: str | None = None, coingecko_id: str | None = None, currency="EUR"
) -> dict:
    """Teste un identifiant avant de créer ou modifier un actif : renvoie le cours trouvé.

    Rien n'est enregistré. Seuls l'identifiant et la devise partent sur le réseau.
    """
    _refuse_private(coingecko_id or ticker or "")
    try:
        if coingecko_id and coingecko_id.strip():
            coin = coingecko_id.strip().lower()
            if not re.fullmatch(coingecko.COIN_ID, coin):
                raise HTTPException(status_code=422, detail="Id CoinGecko invalide.")
            if not re.fullmatch(r"[A-Za-z]{3}", currency.strip()):
                raise HTTPException(status_code=422, detail="Devise invalide.")
            price = coingecko.get_price(client, coin, currency.strip(), config.coingecko_api_key())
        elif ticker and ticker.strip():
            price = yahoo.get_price(client, ticker.strip().upper())
        else:
            raise HTTPException(status_code=422, detail="Indique un ticker ou un id CoinGecko.")
    except providers.ProviderError as err:
        raise HTTPException(
            status_code=404,
            detail="Cours introuvable pour ce ticker. Vérifie qu'il est correct (ex. CW8.PA).",
        ) from err
    return {"price": price_text(price.price), "currency": price.currency, "source": price.source}


@router.get("/api/tickers")
def find_ticker(client: HttpClient, isin: str, currency: str = "EUR") -> dict:
    """Ticker Yahoo d'un ISIN (D-083) : table locale, sinon recherche chez Yahoo, demandée par
    un clic. Cotations dans la devise voulue d'abord. Seuls l'ISIN et le nom du titre partent."""
    isin, currency = isin.strip().upper(), currency.strip().upper()
    if not tickers.ISIN.match(isin) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(status_code=422, detail="ISIN ou devise invalide.")
    if ticker := tickers.known(isin, currency):
        return {"source": "table", "quotes": [{"ticker": ticker, "currency": currency}]}
    try:
        quotes = tickers.search(client, isin, currency)
    except providers.ProviderError as err:
        raise HTTPException(
            status_code=502,
            detail="La recherche du ticker a échoué. "
            "Réessaie dans un moment ou saisis-le toi-même.",
        ) from err
    return {"source": "yahoo", "quotes": quotes}


def _refuse_private(text: str) -> None:
    """Une adresse de portefeuille ou un IBAN collé dans le mauvais champ ne part jamais (D-172) :
    la recherche se lance sans clic, l'erreur ne se rattraperait pas."""
    compact = re.sub(r"[\s.-]", "", text)
    iban = re.fullmatch(r"(?i)[a-z]{2}\d{2}[a-z0-9]{11,30}", compact)
    address = re.search(r"(?=[A-Za-z]*\d)[A-Za-z0-9]{25,}", text)
    if iban or address:
        raise HTTPException(
            status_code=422,
            detail="Ce texte ressemble à une adresse de portefeuille ou à un IBAN : rien n'a été"
            " envoyé.",
        )


@router.post("/api/placements/search")
def search_placements(client: HttpClient, body: SearchIn) -> list[dict]:
    """Placements d'après un nom, un ISIN ou un ticker (D-196), pour « Ajouter un placement ».
    Seul le texte tapé part, chez Yahoo et CoinGecko."""
    text = " ".join(body.q.split())
    if recherche.private(text):
        raise HTTPException(
            status_code=422,
            detail="Écris un nom, un ticker ou un code ISIN entier (12 caractères). Un IBAN, une"
            " adresse de portefeuille ou un montant ne se cherche pas : rien n'a été envoyé.",
        )
    if not 2 <= len(text) <= 60:
        raise HTTPException(status_code=422, detail="Écris entre 2 et 60 caractères.")
    try:
        return recherche.placements(client, text, config.coingecko_api_key())
    except providers.ProviderError as err:
        raise HTTPException(
            status_code=502,
            detail="La recherche ne répond pas. Vérifie ta connexion, puis réessaie.",
        ) from err


@router.get("/api/tickers/info")
def ticker_info(client: HttpClient, ticker: str) -> dict:
    """Fiche d'un ticker Yahoo (D-155) pour remplir un actif : nom, devise, classe, place,
    l'ISIN quand la table locale le connaît, et ses repères (D-172). Seul le ticker part."""
    ticker = ticker.strip().upper()
    _refuse_private(ticker)
    if not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^=-]{0,19}", ticker):
        raise HTTPException(
            status_code=422,
            detail="Ce ticker n'a pas la bonne forme. Cherche le nom ou le code ISIN.",
        )
    try:
        info = yahoo.get_info(client, ticker)
    except providers.ProviderError as err:
        raise HTTPException(
            status_code=404,
            detail="Ticker introuvable chez Yahoo. Vérifie-le (ex. CW8.PA).",
        ) from err
    # Secteur d'une action (D-159) : recherche Yahoo, sans bloquer la fiche si elle échoue.
    sector = None
    if info.get("asset_class") == "action":
        try:
            sector = secteurs.secteur(yahoo.get_sector(client, ticker) or "")
        except providers.ProviderError:
            sector = None
    price = info.pop("price")
    facts = _facts(
        price, info["currency"], info.pop("low"), info.pop("high"), info.pop("dividends")
    )
    return {
        "ticker": ticker,
        "isin": tickers.isin_of(ticker),
        **info,
        "name": info["name"] and recherche.short_name(info["name"]),
        "price": price and price_text(price),
        "sector": sector,
        "facts": facts,
    }


def _facts(price, currency, low, high, paid) -> dict:
    """Repères d'un titre coté (D-172) : extrêmes sur un an et dividendes, par action et bruts."""
    summary = dividends.summarize(paid, date.today())
    share = ratio(summary.yearly, price) if price and summary.year else None
    return {
        "currency": currency,
        "low": low and price_text(low),
        "high": high and price_text(high),
        "rhythm": summary.rhythm,
        "last": summary.last
        and {"date": summary.last[0].isoformat(), "amount": plain(summary.last[1])},
        "yearly": plain(summary.yearly) if summary.year else None,
        "yield_pct": pct(share),
    }


@router.get("/api/assets/{asset_id}/facts")
def asset_facts(asset_id: int) -> dict | None:
    """Mêmes repères pour un actif déjà suivi, sans réseau : cours, clôtures et dividendes
    connus. None tant que rien n'a été chargé, ou pour une crypto ou une valeur saisie."""
    today = date.today()
    with db.connection() as conn:
        asset = repository.get_asset(conn, asset_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="Actif introuvable. Recharge la page.")
        if asset.manual or asset.asset_class == "crypto":
            return None
        quote = prices.latest_price(conn, asset_id)
        history = prices.load_history(conn, asset_id)
        paid = [d for d in repository.list_dividends(conn) if d.asset_id == asset_id]
    if not history:
        return None
    day, close, currency = history[-1]
    price = quote.price if quote and quote.currency == currency else close
    year = [c for d, c, cur in history if cur == currency and (today - d).days <= 365]
    # Moins d'un an de clôtures : les extrêmes ne seraient pas ceux d'une année.
    full = (today - history[0][0]).days >= 365 and year
    return _facts(
        price,
        currency,
        min(year) if full else None,
        max(year) if full else None,
        [(d.ex_date, d.amount) for d in paid if d.currency == currency],
    )


@router.get("/api/coins/info")
def coin_info(client: HttpClient, q: str, search: bool = True) -> dict:
    """Fiche d'une crypto (D-172) d'après son id CoinGecko ; sinon les cryptos qui ressemblent
    au texte (« BTC »), à choisir. Seul ce texte part chez CoinGecko."""
    text = q.strip()
    _refuse_private(text)
    if not re.fullmatch(r"[\w][\w .-]{0,49}", text):
        raise HTTPException(status_code=422, detail="Id CoinGecko invalide.")
    key = config.coingecko_api_key()
    try:
        coin_id = text.lower()
        known = re.fullmatch(coingecko.COIN_ID, coin_id)
        coin = coingecko.get_market(client, coin_id, "EUR", key) if known else None
        if coin is None:
            found = coingecko.search(client, text, key) if search else []
            return {"coin": None, "choices": found}
    except providers.ProviderError as err:
        raise HTTPException(
            status_code=502, detail="CoinGecko ne répond pas. Réessaie dans une minute."
        ) from err
    texts = {k: v and price_text(v) for k, v in coin.items() if k in ("price", "ath")}
    amounts = {
        k: v and plain(v)
        for k, v in coin.items()
        if k in ("market_cap", "circulating", "max_supply")
    }
    below = ratio(coin["price"], coin["ath"]) if coin["price"] and coin["ath"] else None
    return {
        "coin": {
            "id": coin_id,
            "name": coin["name"],
            "rank": coin["rank"],
            "ath_date": coin["ath_date"] and coin["ath_date"].isoformat(),
            "from_ath_pct": pct(below - 1) if below is not None else None,
            **texts,
            **amounts,
        },
        "choices": [],
    }
