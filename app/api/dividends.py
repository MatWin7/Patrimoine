"""Routes des dividendes publiés, proposés à valider (D-171). Aucune requête réseau ici : ils
arrivent avec l'historique des cours (`prices.update_history`). Rien n'est enregistré seul."""

from datetime import date

from fastapi import APIRouter, HTTPException

from app import coherence, db, dividends, prices, repository
from app.portfolio import ZERO, RateHistory
from app.schemas import DividendsConfirmIn, DividendsSkipIn, plain

router = APIRouter()


def _proposals(conn) -> list[dividends.Proposal]:
    known = repository.list_dividends(conn)
    if not known:
        return []
    assets = {a.id: a for a in repository.list_assets(conn)}
    currencies = {d.currency for d in known} | {a.currency for a in assets.values()}
    found = dividends.proposals(
        known,
        repository.list_operations(conn),
        repository.list_splits(conn),
        repository.list_dividends_done(conn),
        {i: a.currency for i, a in assets.items()},
        RateHistory(prices.stored_rates(conn, currencies), prices.rate_series(conn, currencies)),
        date.today(),
    )
    # Titres déjà détenus ailleurs avant l'ouverture du compte : ces dividendes n'y sont pas
    # arrivés, et l'app les refuserait (D-189).
    opened = {a.id: a.opened_on for a in repository.list_accounts(conn)}
    return [p for p in found if not opened[p.account_id] or p.ex_date >= opened[p.account_id]]


@router.get("/api/dividends")
def list_proposals() -> dict:
    """Dividendes à valider et nombre de ceux qui ont été ignorés."""
    with db.connection() as conn:
        found = _proposals(conn)
        names = {a.id: a for a in repository.list_assets(conn)}
        accounts = {a.id: a.name for a in repository.list_accounts(conn)}
        done = repository.list_dividends_done(conn)
    return {
        "pending": [
            {
                "asset_id": p.asset_id,
                "account_id": p.account_id,
                "ex_date": p.ex_date.isoformat(),
                "asset": names[p.asset_id].name,
                "account": accounts[p.account_id],
                "currency": names[p.asset_id].currency,
                "per_share": plain(p.per_share),
                "per_share_currency": p.per_share_currency,
                "quantity": plain(p.quantity),
                "amount": None if p.amount is None else plain(p.amount),
                "split_pending": p.split_pending,
            }
            for p in found
        ],
        "skipped": sum(1 for *_, op_id in done if op_id is None),
    }


def _waiting(conn, items) -> dict[tuple[int, int, date], dividends.Proposal]:
    """Refuse tout si une ligne n'est plus à valider (déjà faite dans une autre fenêtre), ou si
    elle est citée deux fois : un dividende ne s'enregistre jamais en double."""
    waiting = {(p.asset_id, p.account_id, p.ex_date): p for p in _proposals(conn)}
    asked = [(i.asset_id, i.account_id, i.ex_date) for i in items]
    if len(set(asked)) != len(asked) or not set(asked) <= set(waiting):
        raise HTTPException(
            status_code=409, detail="Un de ces dividendes est déjà traité. Recharge la page."
        )
    return waiting


@router.post("/api/dividends/confirm", status_code=201)
def confirm(body: DividendsConfirmIn) -> dict:
    """Enregistre chaque dividende comme une opération ordinaire, modifiable dans « Gérer »."""
    with db.connection() as conn, coherence.guard(conn):
        waiting = _waiting(conn, body.items)
        currencies = {a.id: a.currency for a in repository.list_assets(conn)}
        for i in body.items:
            if waiting[(i.asset_id, i.account_id, i.ex_date)].split_pending:
                raise HTTPException(
                    status_code=409,
                    detail="Règle d'abord la division de cette action dans « Gérer ».",
                )
            op = repository.create_operation(
                conn,
                i.account_id,
                i.asset_id,
                i.op_date,
                "dividende",
                None,
                None,
                i.amount,
                ZERO,
                currencies[i.asset_id],
                f"Dividende détaché le {i.ex_date:%d/%m/%Y}",
                source=dividends.SOURCE,
                tax_withheld=i.tax_withheld or None,
                check=False,  # un dividende ne change aucune position
            )
            repository.mark_dividend_done(conn, i.asset_id, i.account_id, i.ex_date, op.id)
    return {"count": len(body.items)}


@router.post("/api/dividends/skip", status_code=204)
def skip(body: DividendsSkipIn) -> None:
    """Dividendes à ne pas proposer (pas reçus, réinvestis par l'assureur...)."""
    with db.connection() as conn:
        _waiting(conn, body.items)
        for i in body.items:
            repository.mark_dividend_done(conn, i.asset_id, i.account_id, i.ex_date, None)


@router.delete("/api/dividends/skipped")
def restore() -> dict:
    """Propose à nouveau tous les dividendes ignorés."""
    with db.connection() as conn:
        return {"count": repository.restore_skipped_dividends(conn)}
