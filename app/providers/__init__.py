"""Sources de prix publics. Une source par fichier, même forme : get_price(client, id) -> Price.

Règle 3 du projet : une requête ne contient qu'un ticker, un id ou un code devise, jamais
un montant ni une quantité. Le client HTTP est passé en paramètre pour que les tests le
remplacent par un faux transport (aucun accès réseau pendant les tests).
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

import httpx2

from app import outbound

TIMEOUT_SECONDS = 10
# Yahoo refuse les requêtes sans User-Agent de navigateur (erreur 429).
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) Patrimoine/0.1"


class ProviderError(Exception):
    """Prix indisponible : réseau coupé, ticker inconnu, réponse inattendue..."""


class Unreachable(ProviderError):
    """La source n'a pas répondu du tout (réseau coupé, délai dépassé) : inutile de lui
    redemander les titres suivants dans la foulée, chacun attendrait le même délai (D-138)."""


@dataclass(frozen=True)
class Price:
    price: Decimal
    currency: str
    source: str  # "yahoo", "coingecko"
    fetched_at: datetime  # UTC, moment de la récupération (sert au cache)
    previous_close: Decimal | None = None  # clôture de la veille, pour la variation du jour


def new_client(transport: httpx2.BaseTransport | None = None) -> httpx2.Client:
    """Client de toutes les requêtes sortantes de l'app. Chaque envoi passe par
    `outbound.on_request` (D-131) : adresse absente de la liste déclarée = requête refusée."""
    return httpx2.Client(
        timeout=TIMEOUT_SECONDS,
        headers={"User-Agent": USER_AGENT},
        event_hooks={"request": [outbound.on_request], "response": [outbound.on_response]},
        transport=transport,
    )


def _number(text: str) -> Decimal:
    """Nombre d'une réponse JSON. Un exposant démesuré (« 1e999999999 ») bloquerait le premier
    calcul en entier : réponse refusée (D-184)."""
    value = Decimal(text)
    if abs(value.as_tuple().exponent) > 1000:
        raise ValueError("nombre démesuré")
    return value


def last_day(today: date) -> date:
    """Dernier jour accepté dans une réponse : demain au plus, car il est déjà demain ailleurs.
    Une date future resterait sinon « la plus récente » pour toujours (D-184)."""
    return today + timedelta(days=1)


def get_json(client: httpx2.Client, url: str, **kwargs) -> object:
    """GET puis JSON, nombres décimaux lus directement en Decimal (jamais de float)."""
    try:
        response = client.get(url, **kwargs)
        response.raise_for_status()
        return response.json(parse_float=_number, parse_int=_number)
    except httpx2.HTTPStatusError as err:
        raise ProviderError(f"réponse HTTP {err.response.status_code}") from err
    except httpx2.HTTPError as err:
        raise Unreachable(f"source injoignable ({type(err).__name__})") from err
    except ValueError as err:
        raise ProviderError("réponse illisible") from err


def get_image(client: httpx2.Client, url: str, limit: int) -> bytes:
    """Image publique, lue morceau par morceau et abandonnée au-delà de `limit` octets. Aucune clé
    ne part avec."""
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
        busy = code in (401, 403, 408, 429) or code >= 500  # blocage ou panne : à redemander
        raise (Unreachable if busy else ProviderError)(f"réponse HTTP {code}") from err
    except httpx2.HTTPError as err:
        raise Unreachable(f"source injoignable ({type(err).__name__})") from err


def positive_decimal(value: object) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ProviderError(f"prix invalide : {value!r}")
    return value
