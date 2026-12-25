"""Page « Santé des données » (D-164) : contrôles faits à partir de ce qui est déjà en base,
sans appel réseau et sans rien modifier."""

from datetime import date

from fastapi import APIRouter

from app import coherence, db, prices, repository, sante
from app import recurring as dca
from app.api.splits import probable
from app.portfolio import compute_positions

router = APIRouter()

RANK = {sante.ALERTE: 0, sante.INFO: 1}


@router.get("/api/sante")
def data_health() -> dict:
    """Points à regarder, du plus grave au plus léger. Un même contrôle peut y figurer
    plusieurs fois (une ligne par actif, compte ou devise concerné)."""
    today = date.today()
    with db.connection() as conn:
        accounts = repository.list_accounts(conn)
        assets = {a.id: a for a in repository.list_assets(conn)}
        operations = repository.list_operations(conn, as_entered=True)
        positions = compute_positions(repository.list_operations(conn))
        held_ids = {p.asset_id for p in positions}
        last = {i: prices.latest_price(conn, i) for i in held_ids}
        items = repository.list_recurring(conn)
        guessed = probable(conn)
        used: dict[str, date] = {}
        for op in operations:
            if op.currency not in used or op.op_date < used[op.currency]:
                used[op.currency] = op.op_date
        for a in accounts:
            used.setdefault(a.currency, today)
        for i in held_ids:
            used.setdefault(assets[i].currency, today)
        series = prices.rate_series(conn, set(used))
    held = [assets[i] for i in sorted(held_ids, key=lambda i: assets[i].name.lower())]
    last_day = {i: q.fetched_at.date() if q else None for i, q in last.items()}
    due_dates = {
        r["id"]: dca.pending_dates(r["start_date"], r["frequency"], r["day"], r["last_due"], today)
        for r in items
    }
    names = {i: a.name for i, a in assets.items()}
    by_id = {a.id: a for a in accounts}
    on_account = [(p.account_id, assets[p.asset_id]) for p in positions]
    touched = {i for o in operations for i in (o.account_id, o.to_account_id) if i}
    points = [
        *sante.impossible(
            coherence.problems(accounts, assets.values(), operations, items), by_id, assets
        ),
        *sante.pea_outside_eea(coherence.outside_eea(accounts, on_account)),
        *sante.stale_prices(held, last_day, today),
        *sante.missing_rates(used, series),
        *sante.transfers_without_arrival(operations, by_id),
        *sante.probable_divisions(guessed, names),
        *sante.late_recurring(items, due_dates, names, today),
        *sante.empty_accounts(accounts, touched),
        *sante.unreconciled(accounts, {o.account_id for o in operations}, today),
    ]
    points.sort(key=lambda p: RANK[p.severity])
    return {
        "checked": today.isoformat(),
        "alerts": sum(p.severity == sante.ALERTE for p in points),
        "infos": sum(p.severity == sante.INFO for p in points),
        "points": [
            {
                "id": n,
                "check": p.check,
                "severity": p.severity,
                "rank": RANK[p.severity],
                "label": p.label,
                "subject": p.subject,
                "detail": p.detail,
                "page": p.page,
                "page_label": p.page_label,
                "account_id": p.account_id,
                "asset_id": p.asset_id,
                "operation_id": p.operation_id,
                "card": p.card,
            }
            for n, p in enumerate(points)
        ],
    }
