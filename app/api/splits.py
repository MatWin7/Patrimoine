"""Routes des divisions et regroupements d'actions (D-163) : liste, propositions, saisie."""

from datetime import date

from fastapi import APIRouter, HTTPException

from app import db, prices, repository, splits
from app.portfolio import PositionError, RateHistory
from app.schemas import StockSplitIn, StockSplitStatusIn, plain

router = APIRouter()


def _split_out(s: splits.Split) -> dict:
    return {
        "id": s.id,
        "asset_id": s.asset_id,
        "split_date": s.split_date.isoformat(),
        "to_shares": plain(s.to_shares),
        "from_shares": plain(s.from_shares),
        "status": s.status,
        "source": s.source,
    }


def _probable_out(p: splits.Probable) -> dict:
    return {
        "asset_id": p.asset_id,
        "after": p.after.isoformat(),
        "before": p.before.isoformat() if p.before else None,
        "split_date": p.earliest.isoformat(),
        "to_shares": plain(p.to_shares),
        "from_shares": plain(p.from_shares),
    }


def probable(conn) -> list[splits.Probable]:
    """Divisions que les prix saisis laissent deviner (sans réseau) : clôtures en cache et
    taux enregistrés. Servira aussi à la page « Santé des données » (D-164)."""
    operations = repository.list_operations(conn, as_entered=True)
    held = {o.asset_id for o in operations if o.asset_id is not None and o.quantity}
    # Une valeur saisie (D-056) n'a pas d'actions ; une crypto n'a pas de division et son cours
    # bouge trop dans la journée pour qu'un écart de prix dise quelque chose.
    quoted = {a.id for a in repository.list_assets(conn) if not a.manual}
    quoted -= {a.id for a in repository.list_assets(conn) if a.asset_class == "crypto"}
    closes = {i: prices.load_history(conn, i) for i in held & quoted}
    currencies = {o.currency for o in operations}
    currencies |= {c for series in closes.values() for _, _, c in series}
    fx = RateHistory(prices.stored_rates(conn, currencies), prices.rate_series(conn, currencies))
    return splits.probable_splits(operations, closes, repository.list_splits(conn), fx.to_eur)


@router.get("/api/splits")
def list_splits() -> dict:
    """Divisions enregistrées (appliquées, ignorées), celles que Yahoo propose et qui
    changeraient un calcul, et les divisions probables d'après les prix saisis."""
    with db.connection() as conn:
        all_splits = repository.list_splits(conn)
        first = {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT asset_id, min(op_date) FROM operation WHERE quantity IS NOT NULL"
                " AND asset_id IS NOT NULL GROUP BY asset_id"
            )
        }
        guessed = probable(conn)
    first_day = {i: date.fromisoformat(d) for i, d in first.items()}
    proposed = splits.pending(all_splits, first_day)
    # Une division probable déjà proposée par Yahoo n'apparaît qu'une fois (celle de Yahoo,
    # datée) : `probable_splits` écarte déjà les divisions connues de l'intervalle.
    return {
        "splits": [_split_out(s) for s in all_splits if s.status != "proposee"],
        "proposed": [_split_out(s) for s in proposed],
        "probable": [_probable_out(p) for p in guessed],
    }


@router.post("/api/splits", status_code=201)
def create_split(body: StockSplitIn) -> dict:
    try:
        with db.connection() as conn:
            asset = repository.get_asset(conn, body.asset_id)
            if asset is None:
                raise HTTPException(status_code=404, detail="Actif introuvable. Recharge la page.")
            if asset.manual:
                raise HTTPException(
                    status_code=422,
                    detail="Une valeur saisie n'a pas d'actions : rien à diviser.",
                )
            split = repository.save_split(
                conn, body.asset_id, body.split_date, body.to_shares, body.from_shares, body.status
            )
    except PositionError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    return _split_out(split)


@router.put("/api/splits/{split_id}")
def set_split_status(split_id: int, body: StockSplitStatusIn) -> dict:
    """Applique ou ignore une division proposée."""
    try:
        with db.connection() as conn:
            split = repository.set_split_status(conn, split_id, body.status)
    except PositionError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    if split is None:
        raise HTTPException(status_code=404, detail="Division introuvable. Recharge la page.")
    return _split_out(split)


@router.delete("/api/splits/{split_id}", status_code=204)
def delete_split(split_id: int) -> None:
    try:
        with db.connection() as conn:
            found = repository.delete_split(conn, split_id)
    except PositionError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    if not found:
        raise HTTPException(status_code=404, detail="Division introuvable. Recharge la page.")
