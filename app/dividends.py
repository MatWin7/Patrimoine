"""Dividendes publiés, proposés à valider (D-171) : fonctions pures.

Yahoo donne le montant brut par action et le jour de détachement : celui à partir duquel un
acheteur n'a plus droit au dividende. Ta part est ce montant × la quantité détenue la veille au
soir, fractions comprises. Le jour du paiement et l'impôt retenu ne sont pas publiés : d'où une
proposition, jamais un enregistrement.

Les montants de Yahoo sont ajustés des divisions, comme ses clôtures : ils se multiplient par des
quantités en actions d'aujourd'hui (`splits.adjust`, D-163).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.models import Operation
from app.portfolio import DUST, RateHistory, convert, quantities_before
from app.splits import WITH_SHARES, Split

SOURCE = "dividende"  # `operation.source` d'une proposition validée
CENT = Decimal("0.01")
WINDOW = 75  # jours au plus entre le détachement et le versement (Londres : 5 à 6 semaines)
MOVED = 5  # jours : date de détachement corrigée par Yahoo après coup
EARLY = 3  # une saisie datée quelques jours avant le détachement est quand même la sienne


@dataclass(frozen=True)
class Dividend:
    asset_id: int
    ex_date: date
    amount: Decimal  # brut, par action d'aujourd'hui
    currency: str


@dataclass(frozen=True)
class Proposal:
    asset_id: int
    account_id: int
    ex_date: date
    per_share: Decimal
    per_share_currency: str
    quantity: Decimal
    amount: Decimal | None  # brut, devise de l'actif ; None : pas de taux de change connu
    # Division proposée et pas encore réglée, après un achat qui compte ici : quantité pas sûre.
    split_pending: bool


def match(ex_dates: Iterable[date], paid: list[date]) -> list[date | None]:
    """Détachement auquel correspond chaque dividende daté de `paid` (None : aucun). Chacun prend
    le plus récent encore libre dans les WINDOW jours qui le précèdent, dans l'ordre des dates :
    deux versements proches ne prennent donc pas le même détachement."""
    known = sorted(ex_dates)
    taken: set[date] = set()
    out: list[date | None] = [None] * len(paid)
    for i in sorted(range(len(paid)), key=lambda i: paid[i]):
        day = paid[i]
        near = [d for d in known if 0 <= (day - d).days <= WINDOW]
        soon = [d for d in known if 0 < (d - day).days <= EARLY and d not in taken]
        free = [d for d in near if d not in taken]
        found = free[-1] if free else soon[0] if soon else near[-1] if near else None
        if found:
            taken.add(found)
            out[i] = found
    return out


def recorded(
    dividends: Iterable[Dividend],
    operations: Iterable[Operation],
    done: Iterable[tuple[int, int, date, int | None]],
) -> set[tuple[int, int, date]]:
    """(actif, compte, détachement) déjà traités : validés, ignorés, ou retrouvés parmi les
    dividendes saisis à la main ou importés. Un détachement traité que Yahoo a déplacé de quelques
    jours reste traité ; introuvable, son opération est rapprochée comme une saisie."""
    ex_dates: dict[int, list[date]] = {}
    for d in dividends:
        ex_dates.setdefault(d.asset_id, []).append(d.ex_date)
    out, linked = set(), set()
    for asset, account, day, op_id in done:
        near = [d for d in ex_dates.get(asset, []) if abs((d - day).days) <= MOVED]
        if near:
            out.add((asset, account, min(near, key=lambda d: abs((d - day).days))))
            linked.add(op_id)
    paid: dict[tuple[int, int], list[date]] = {}
    for op in operations:
        if op.op_type == "dividende" and op.id not in linked and op.asset_id in ex_dates:
            paid.setdefault((op.asset_id, op.account_id), []).append(op.op_date)
    for (asset, account), days in paid.items():
        free = [d for d in ex_dates[asset] if (asset, account, d) not in out]
        out |= {(asset, account, d) for d in match(free, days) if d}
    return out


def proposals(
    dividends: Iterable[Dividend],
    operations: Iterable[Operation],
    splits: Iterable[Split],
    done: Iterable[tuple[int, int, date, int | None]],
    currencies: dict[int, str],
    fx: RateHistory,
    today: date,
) -> list[Proposal]:
    """Dividendes à valider, un par compte qui détenait le titre la veille du détachement.

    `operations` : en actions d'aujourd'hui. `currencies` : devise de chaque actif, celle de
    l'opération à créer."""
    dividends = [d for d in dividends if d.ex_date <= today]
    operations = list(operations)
    first: dict[int, date] = {}  # première opération sur titres de chaque actif
    for op in operations:
        if op.op_type in WITH_SHARES:
            first[op.asset_id] = min(first.get(op.asset_id, op.op_date), op.op_date)
    # Avant le premier achat, une division ne change rien : elle n'est jamais montrée (D-163).
    pending = {
        s.asset_id
        for s in splits
        if s.status == "proposee" and s.asset_id in first and first[s.asset_id] < s.split_date
    }
    treated = recorded(dividends, operations, done)
    held = quantities_before(operations, {d.ex_date for d in dividends})
    out = []
    for d in dividends:
        for (account_id, asset_id), quantity in held[d.ex_date].items():
            if asset_id != d.asset_id or quantity <= DUST:
                continue
            if (asset_id, account_id, d.ex_date) in treated:
                continue
            gross = convert(d.amount * quantity, d.currency, currencies[asset_id], fx.on(d.ex_date))
            if gross is not None:
                gross = gross.quantize(CENT, ROUND_HALF_UP)
                if gross <= 0:  # moins d'un demi-centime : rien n'a été versé
                    continue
            out.append(
                Proposal(
                    asset_id,
                    account_id,
                    d.ex_date,
                    d.amount,
                    d.currency,
                    quantity,
                    gross,
                    asset_id in pending,
                )
            )
    return sorted(out, key=lambda p: (p.ex_date, p.asset_id, p.account_id))
