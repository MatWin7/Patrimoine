"""Logos (D-173, D-193) : lecture, recherche chez CoinGecko, image déposée, initiales."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from app import db, logos, providers, repository
from app.api.deps import HttpClient, body_up_to

router = APIRouter()


@router.get("/api/logos")
def read_logos() -> dict:
    """Sans réseau. `missing` : des cryptos attendent leur logo, la page le demande ensuite.
    `shipped` : actifs qui ont un logo livré avec l'app, même si un autre choix le remplace."""
    with db.connection() as conn:
        shipped, chosen = logos.shipped(conn), logos.all_logos(conn)
        by_app = {key: {"source": logos.APP, "src": src} for key, src in shipped["assets"].items()}
        return {
            "logos": by_app | chosen,
            "accounts": shipped["accounts"],
            "debts": shipped["debts"],
            "shipped": sorted(by_app),
            "missing": len(logos.missing(conn)),
        }


@router.post("/api/logos/fetch")
def fetch_logos(client: HttpClient) -> dict:
    """Demande une fois à CoinGecko le logo des cryptos qui n'en ont pas."""
    with db.connection() as conn:
        wanted = logos.missing(conn)
    if wanted:
        try:
            found = logos.fetch(client, wanted)
        except providers.ProviderError as err:
            raise HTTPException(502, "CoinGecko ne répond pas : logos plus tard.") from err
        with db.connection() as conn:
            still = logos.missing(conn)  # actif modifié ou supprimé pendant la recherche
            for asset_id, data in found.items():
                if still.get(asset_id) == wanted[asset_id]:
                    logos.save(conn, asset_id, logos.COINGECKO if data else logos.NONE, data)
    return read_logos()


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
    """Revient aux initiales ; `auto` : au logo de l'app, ou de CoinGecko, redemandé ensuite."""
    with db.connection() as conn:
        _check_asset(conn, asset_id)
        if auto:
            logos.forget(conn, asset_id)
        else:
            logos.save(conn, asset_id, logos.NONE, None)
