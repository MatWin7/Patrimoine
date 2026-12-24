"""Logos (D-173, D-193, D-194) : lecture, recherche en ligne, image déposée, initiales."""

from datetime import date

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from app import db, logos, providers, repository
from app.api.deps import HttpClient, body_up_to
from app.schemas import LogosOnlineIn

router = APIRouter()


@router.get("/api/logos")
def read_logos() -> dict:
    """Sans réseau. `missing` : des actifs attendent leur logo, la page le demande ensuite.
    `shipped` : actifs qui ont un logo livré avec l'app, même si un autre choix le remplace."""
    with db.connection() as conn:
        shipped, chosen = logos.shipped(conn), logos.all_logos(conn)
        by_app = {key: {"source": logos.APP, "src": src} for key, src in shipped["assets"].items()}
        # Le logo de l'app passe avant celui trouvé en ligne, pas avant un choix de l'utilisateur.
        own = {key: c for key, c in chosen.items() if c["source"] != logos.WIKIMEDIA}
        return {
            "logos": chosen | by_app | own,
            "accounts": shipped["accounts"],
            "debts": shipped["debts"],
            "shipped": sorted(by_app),
            "missing": len(logos.missing(conn)) + len(logos.missing_shares(conn, date.today())),
            "online": logos.online(conn),
        }


@router.put("/api/logos/online")
def choose_online(body: LogosOnlineIn) -> dict:
    """Active ou coupe la recherche chez Wikimedia (D-194), pour ce profil. Coupée : aucune
    recherche ne commence plus ; les logos déjà trouvés restent."""
    with db.connection() as conn:
        logos.set_online(conn, body.enabled)
    return read_logos()


@router.post("/api/logos/fetch")
def fetch_logos(client: HttpClient) -> dict:
    """Demande une fois à CoinGecko le logo des cryptos qui n'en ont pas et, si l'utilisateur l'a
    accepté, à Wikimedia celui des actions que l'app ne connaît pas."""
    answers = {"CoinGecko": _coins(client), "Wikimedia": _shares(client)}
    silent = [name for name, answered in answers.items() if answered is False]
    if silent and True not in answers.values():
        raise HTTPException(502, f"{' et '.join(silent)} : pas de réponse, logos plus tard.")
    return read_logos()


def _coins(client) -> bool | None:
    """Faux si la source n'a pas répondu, None s'il n'y avait rien à demander."""
    with db.connection() as conn:
        wanted = logos.missing(conn)
    if not wanted:
        return None
    try:
        found = logos.fetch(client, wanted)
    except providers.ProviderError:
        return False
    with db.connection() as conn:
        still = logos.missing(conn)  # actif modifié ou supprimé pendant la recherche
        for asset_id, data in found.items():
            if still.get(asset_id) == wanted[asset_id]:
                logos.save(conn, asset_id, logos.COINGECKO if data else logos.NONE, data)
    return True


def _shares(client) -> bool | None:
    today = date.today()
    with db.connection() as conn:
        wanted = logos.missing_shares(conn, today)
    if not wanted:
        return None
    try:
        found = logos.fetch_shares(client, wanted)
    except providers.ProviderError:
        return False
    with db.connection() as conn:
        still = logos.missing_shares(conn, today)
        for asset_id, data in found.items():
            if data and still.get(asset_id) == wanted[asset_id]:
                logos.save(conn, asset_id, logos.COINGECKO, data)
        logos.mark_searched(conn, {wanted[i] for i, data in found.items() if not data}, today)
    return True


def _check_asset(conn, asset_id: int) -> None:
    if repository.get_asset(conn, asset_id) is None:
        raise HTTPException(status_code=404, detail="Actif introuvable. Recharge la page.")


@router.put("/api/assets/{asset_id}/logo", status_code=204)
async def set_logo(asset_id: int, request: Request) -> None:
    """Corps de la requête = l'image, réduite et réencodée par la page (sans ses métadonnées)."""
    data = await body_up_to(request, logos.MAX_BYTES, "Image trop lourde (100 Ko au plus).")

    def store() -> None:
        with db.connection() as conn:
            _check_asset(conn, asset_id)
            logos.save(conn, asset_id, logos.IMAGE, data)

    try:
        await run_in_threadpool(store)
    except logos.LogoError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.delete("/api/assets/{asset_id}/logo", status_code=204)
def remove_logo(asset_id: int, auto: bool = False) -> None:
    """Revient aux initiales ; `auto` : au logo de l'app, sinon redemandé en ligne ensuite."""
    with db.connection() as conn:
        _check_asset(conn, asset_id)
        if auto:
            logos.forget(conn, asset_id)
            logos.search_again(conn, asset_id)
        else:
            logos.save(conn, asset_id, logos.NONE, None)
