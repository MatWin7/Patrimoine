"""Routes des dettes (D-107). Patrimoine net = actifs − capital restant dû. Calcul hors ligne,
rien ne part sur le réseau."""

import sqlite3
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException

from app import db, debts, defi_sync, prices, repository
from app.api.aave import borrows_report, price_eur
from app.api.common import backup_before_delete, money_or_none, pct, reorder
from app.portfolio import TRADES, ZERO, RateHistory, convert
from app.schemas import DebtBalanceIn, DebtIn, OrderIn, money, plain

router = APIRouter()


# --- Dettes (D-107) -----------------------------------------------------------------------
# Patrimoine net = actifs − capital restant dû. Calcul hors ligne, rien ne part sur le réseau.
DEBT_KINDS = {
    "immobilier": "Crédit immobilier",
    "conso": "Prêt conso",
    "etudiant": "Prêt étudiant",
    "autre": "Autre",
}


def _debt_out(d: debts.Debt, balances: dict[date, Decimal], rates, today: date) -> dict:
    info = debts.summary(d, balances, today)
    return {
        "id": d.id,
        "name": d.name,
        "kind": d.kind,
        "kind_label": DEBT_KINDS[d.kind],
        "institution": d.institution,
        "currency": d.currency,
        "principal": money(d.principal),
        "rate_pct": None if d.rate is None else plain((d.rate * 100).normalize()),
        "start_date": d.start_date.isoformat(),
        "months": d.months,
        "balance": money(info["balance"]),
        "balance_eur": money_or_none(convert(info["balance"], d.currency, "EUR", rates)),
        "payment": money_or_none(info["payment"]),
        "end_date": info["end_date"].isoformat() if info["end_date"] else None,
        "payments_left": info["payments_left"],
        "interest_left": money_or_none(info["interest_left"]),
        "repaid_pct": pct(info["repaid_share"]),
        "balances": [
            {"date": day.isoformat(), "balance": money(v)}
            for day, v in sorted(balances.items(), reverse=True)
        ],
    }


def debts_total_eur(conn: sqlite3.Connection, rates, today: date) -> Decimal | None:
    """Capital restant dû de toutes les dettes en EUR, emprunts Aave compris (D-108) ; None
    sans dette."""
    found = repository.list_debts(conn)
    aave_debt = borrows_report(conn, today)["debt_eur"]
    if not found:
        return aave_debt
    balances = repository.debt_balances(conn)
    rates = {**prices.stored_rates(conn, {d.currency for d in found}), **rates}
    total = ZERO
    for d in found:
        value = convert(
            debts.balance_at(d, balances.get(d.id, {}), today), d.currency, "EUR", rates
        )
        total += value or ZERO
    return total + (aave_debt or ZERO)


def debts_series_eur(conn: sqlite3.Connection, days: list[date]) -> list[Decimal] | None:
    """`debts_total_eur` jour par jour (D-197), aux taux de change et aux cours de chaque jour ;
    `days` croissants. None sans dette."""
    found, borrows = repository.list_debts(conn), defi_sync.list_borrows(conn)
    if not found and not borrows:
        return None
    totals = [ZERO] * len(days)
    balances = repository.debt_balances(conn)
    currencies = {d.currency for d in found} | {a.currency for a in repository.list_assets(conn)}
    rates = prices.stored_rates(conn, currencies | {"USD"})
    fx = RateHistory(rates, prices.rate_series(conn, currencies | {"USD"}))
    for d in found:
        for i, balance in enumerate(debts.balance_series(d, balances.get(d.id, {}), days)):
            if balance:
                totals[i] += fx.to_eur(balance, d.currency, days[i]) or ZERO
    operations = repository.list_operations(conn) if borrows else []
    for b in borrows:
        for i, value in enumerate(_borrow_values(conn, b, days, fx, operations)):
            totals[i] += value
    return totals


def _borrow_values(conn, borrow, days: list[date], fx: RateHistory, operations) -> list[Decimal]:
    """Un emprunt Aave (D-108) en EUR chaque jour : dette du soir × clôture du jeton, sinon
    prix de sa dernière opération, comme les titres ; le dernier jour au dernier cours, comme le
    patrimoine net."""
    daily: dict[date, Decimal] = {}
    defi_sync.estimate_borrow(conn, borrow, days[-1], daily)
    if not daily:  # aucun taux connu : ce qui a été emprunté, moins les remboursements
        balance = ZERO
        for day, quantity in sorted(defi_sync.borrow_flows(conn, borrow.id).items()):
            balance += quantity
            daily[day] = balance
    latest = price_eur(conn, borrow.asset_id, fx.latest, operations)
    known, closes = sorted(daily.items()), prices.load_history(conn, borrow.asset_id)
    if not closes:
        closes = sorted(
            (o.op_date, o.unit_price, o.currency)
            for o in operations
            if o.asset_id == borrow.asset_id and o.op_type in TRADES and o.unit_price
        )
    out, k, c = [], 0, 0
    balance, close = ZERO, None
    for day in days:
        while k < len(known) and known[k][0] <= day:
            balance, k = known[k][1], k + 1
        while c < len(closes) and closes[c][0] <= day:
            close, c = closes[c], c + 1
        price = latest
        if close and day != days[-1]:
            price = fx.to_eur(close[1], close[2], day)
        out.append(max(balance, ZERO) * (price or ZERO))
    return out


def _debt_values(body: DebtIn) -> dict:
    values = body.model_dump()
    rate = values.pop("rate_pct")
    values["rate"] = None if rate is None else rate / 100
    return values


@router.get("/api/debts")
def list_debts() -> dict:
    """Dettes avec capital restant dû du jour, mensualité, fin et intérêts restant à payer."""
    today = date.today()
    with db.connection() as conn:
        found = repository.list_debts(conn)
        balances = repository.debt_balances(conn)
        rates = prices.stored_rates(conn, {d.currency for d in found})
    rows = [_debt_out(d, balances.get(d.id, {}), rates, today) for d in found]
    total = sum((Decimal(r["balance_eur"]) for r in rows if r["balance_eur"]), ZERO)
    # Emprunts Aave (D-108) : rappelés ici en lecture, gérés dans Rendements crypto.
    with db.connection() as conn:
        aave_rows = borrows_report(conn, today)["borrows"]
    total += sum((Decimal(r["value_eur"]) for r in aave_rows if r["value_eur"]), ZERO)
    return {"debts": rows, "aave": aave_rows, "total_eur": money(total)}


@router.post("/api/debts", status_code=201)
def create_debt(body: DebtIn) -> dict:
    with db.connection() as conn:
        debt = repository.create_debt(conn, _debt_values(body))
    return {"id": debt.id}


@router.put("/api/debts/order", status_code=204)
def reorder_debts(body: OrderIn) -> None:
    reorder("debt", body)


@router.put("/api/debts/{debt_id}")
def update_debt(debt_id: int, body: DebtIn) -> dict:
    with db.connection() as conn:
        if repository.update_debt(conn, debt_id, _debt_values(body)) is None:
            raise HTTPException(status_code=404, detail="Dette introuvable. Recharge la page.")
    return {"id": debt_id}


@router.delete("/api/debts/{debt_id}", status_code=204)
def delete_debt(debt_id: int) -> None:
    """Supprime la dette et ses capitaux saisis, sauvegarde de la base juste avant (D-074)."""
    with db.connection() as conn:
        if repository.get_debt(conn, debt_id) is None:
            raise HTTPException(status_code=404, detail="Dette introuvable. Recharge la page.")
    backup_before_delete()
    with db.connection() as conn:
        repository.delete_debt(conn, debt_id)


@router.post("/api/debts/{debt_id}/balances", status_code=201)
def save_debt_balance(debt_id: int, body: DebtBalanceIn) -> None:
    """Capital restant dû lu sur un relevé : les échéances suivantes partent de lui."""
    with db.connection() as conn:
        debt = repository.get_debt(conn, debt_id)
        if debt is None:
            raise HTTPException(status_code=404, detail="Dette introuvable. Recharge la page.")
        if body.balance_date < debt.start_date:
            raise HTTPException(status_code=422, detail="Date antérieure au début du prêt.")
        repository.save_debt_balance(conn, debt_id, body.balance_date, body.balance)


@router.delete("/api/debts/{debt_id}/balances/{balance_date}", status_code=204)
def delete_debt_balance(debt_id: int, balance_date: date) -> None:
    with db.connection() as conn:
        if not repository.delete_debt_balance(conn, debt_id, balance_date):
            raise HTTPException(
                status_code=404, detail="Capital saisi introuvable. Recharge la page."
            )
