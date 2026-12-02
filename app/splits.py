"""Divisions et regroupements d'actions (D-163) : fonctions pures.

Une division (« split ») de 10 pour 1 change chaque action en 10 actions qui valent chacune
dix fois moins : la valeur détenue et le prix de revient total ne bougent pas, il n'y a ni
achat, ni vente, ni impôt. Un regroupement (« reverse split ») fait l'inverse.

Les opérations restent telles que saisies (ce qu'affiche le relevé du courtier). Les calculs
lisent une version ajustée : avant la date d'une division appliquée, quantité × rapport et
prix ÷ rapport. C'est aussi ce que fait Yahoo pour ses clôtures passées, déjà ajustées : la
courbe de valeur reste juste avant comme après la division.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.models import Operation

STATUSES = ("appliquee", "proposee", "ignoree")
# Types d'opération qui portent une quantité de titres (dividendes et frais : un montant seul).
WITH_SHARES = frozenset({"solde_initial", "achat", "vente", "transfert_sortant"})
PRICED = frozenset({"achat", "vente"})  # au cours du jour, comparables à la clôture


@dataclass(frozen=True)
class Split:
    id: int | None
    asset_id: int
    split_date: date  # premier jour coté après la division
    to_shares: Decimal  # 10 dans « 10 pour 1 »
    from_shares: Decimal  # 1 dans « 10 pour 1 »
    status: str = "appliquee"
    source: str = "manuel"

    @property
    def factor(self) -> Decimal:
        """Nombre d'actions nouvelles pour une ancienne (0,1 pour un regroupement 1 pour 10)."""
        return self.to_shares / self.from_shares


def factor_before(splits: Iterable[Split], asset_id: int, day: date) -> Decimal:
    """Facteur qui ramène une quantité du jour `day` en actions d'aujourd'hui : produit des
    divisions appliquées de cet actif datées après `day`."""
    factor = Decimal(1)
    for s in splits:
        if s.asset_id == asset_id and s.status == "appliquee" and s.split_date > day:
            factor *= s.factor
    return factor


def adjust(operations: Iterable[Operation], splits: Iterable[Split]) -> list[Operation]:
    """Opérations lues en actions d'aujourd'hui (D-163).

    Avant la date d'une division appliquée : quantité × facteur, prix unitaire ÷ facteur. Le
    montant (quantité × prix), les frais, la part offerte et les dates ne changent pas : les
    espèces, le prix de revient et les plus-values restent les mêmes. Une opération du jour même
    de la division est déjà en actions nouvelles. Sans division, la liste est rendue telle
    quelle."""
    ops = list(operations)
    applied = [s for s in splits if s.status == "appliquee"]
    if not applied:
        return ops
    out = []
    for op in ops:
        if op.op_type in WITH_SHARES and op.asset_id is not None:
            factor = factor_before(applied, op.asset_id, op.op_date)
            if factor != 1:
                op = replace(op, quantity=op.quantity * factor, unit_price=op.unit_price / factor)
        out.append(op)
    return out


# --- Division probable (D-163, réutilisée par la page « Santé des données », D-164) ---------

# Rapports qu'on rencontre en bourse, (nouvelles, anciennes) : 2 pour 1, 3 pour 2, 10 pour 1...
# Leurs inverses sont les regroupements (1 pour 10).
NICE_PAIRS = tuple(
    (Decimal(t), Decimal(f))
    for t, f in (
        (4, 3), (3, 2), (2, 1), (5, 2), (3, 1), (4, 1), (5, 1), (6, 1), (8, 1), (10, 1),
        (15, 1), (20, 1), (25, 1), (30, 1), (40, 1), (50, 1), (100, 1),
    )
)  # fmt: skip
TOLERANCE = Decimal("0.12")  # écart admis entre le prix d'une opération et la clôture du jour
# Rapports proches de 1 (4 pour 3, 3 pour 2) : tolérance resserrée, sinon un cours agité ou un
# rapport voisin passerait pour une division.
CLOSE_TOLERANCE = Decimal("0.05")


@dataclass(frozen=True)
class Probable:
    """Division que les prix laissent deviner, pas encore enregistrée."""

    asset_id: int
    after: date  # dernière opération au prix d'avant la division
    before: date | None  # première opération au prix d'après (None : aucune depuis)
    to_shares: Decimal
    from_shares: Decimal

    @property
    def earliest(self) -> date:
        """Premier jour possible de la division : le lendemain de `after`. Tout jour jusqu'à
        `before` compris donne le même calcul, faute d'opération entre les deux."""
        return date.fromordinal(self.after.toordinal() + 1)


def nice_ratio(k: Decimal) -> tuple[Decimal, Decimal] | None:
    """(to, from) si `k` (prix saisi ÷ clôture ajustée) est proche d'un rapport de division,
    sinon None. k ≈ 10 : 10 pour 1 ; k ≈ 0,1 : regroupement 1 pour 10 ; k ≈ 1,5 : 3 pour 2.
    Le rapport le plus proche l'emporte ; sous 2 (et au-dessus de 1/2), 5 % d'écart au plus."""
    if k <= 0:
        return None
    best = None
    for t, f in NICE_PAIRS:
        for pair in ((t, f), (f, t)):
            gap = abs(k / (pair[0] / pair[1]) - 1)
            tol = CLOSE_TOLERANCE if t / f < 2 else TOLERANCE
            if gap <= tol and (best is None or gap < best[0]):
                best = (gap, pair)
    return best[1] if best else None


def _close_on(series: list[tuple[date, Decimal, str]], day: date):
    """Clôture du jour, ou de la veille cotée la plus proche (5 jours au plus)."""
    best = None
    for d, close, currency in series:
        if d > day:
            break
        best = (d, close, currency)
    if best and (day - best[0]).days <= 5:
        return best[1], best[2]
    return None


def probable_splits(
    operations: Iterable[Operation],
    closes: dict[int, list[tuple[date, Decimal, str]]],
    splits: Iterable[Split],
    to_eur: Callable[[Decimal, str, date], Decimal | None],
) -> list[Probable]:
    """Divisions que les prix saisis laissent deviner, par actif (sans réseau).

    Les clôtures de Yahoo sont déjà ajustées des divisions : un achat saisi avant une division
    de 10 pour 1 a un prix environ dix fois plus haut que la clôture de son jour. Pour chaque
    actif, on compare le prix de chaque achat, vente ou solde initial (ajusté des divisions déjà
    appliquées) à la clôture du jour, en euros. La division probable se place entre la dernière
    opération dont le rapport est celui d'une division et la première d'après au bon prix. Une
    division déjà enregistrée (appliquée, proposée ou ignorée) dans cet intervalle, ou la même
    proposée par Yahoo, ne revient pas. Une seule division par actif à la fois : la suivante
    apparaît quand celle-ci est réglée.

    `closes` : clôtures par actif, triées (jour, clôture, devise), comme `prices.load_history`.
    `to_eur` : conversion au taux du jour (`RateHistory.to_eur`).
    """
    all_splits = list(splits)
    ops = adjust(operations, all_splits)
    out = []
    by_asset: dict[int, list[tuple[date, tuple[Decimal, Decimal] | None]]] = {}
    for op in sorted(ops, key=lambda o: (o.op_date, o.id)):
        # Un solde initial porte un prix de revient moyen, pas le cours du jour (D-049).
        if op.op_type not in PRICED or op.asset_id is None or not op.unit_price:
            continue
        found = _close_on(closes.get(op.asset_id, []), op.op_date)
        if not found:
            continue
        paid = to_eur(op.unit_price, op.currency, op.op_date)
        close = to_eur(found[0], found[1], op.op_date)
        if not paid or not close:
            continue
        k = paid / close
        # None : au bon prix ; (to, from) : au prix d'avant une division ; prix inexplicable
        # (cours très agité, erreur de saisie) : l'opération ne compte pas.
        mark = None if abs(k - 1) <= TOLERANCE else nice_ratio(k)
        if mark is not None or abs(k - 1) <= TOLERANCE:
            by_asset.setdefault(op.asset_id, []).append((op.op_date, mark))
    for asset_id, marks in by_asset.items():
        # Dernière opération « au prix d'avant » ; toutes celles d'après sont au bon prix.
        flagged = [i for i, (_, pair) in enumerate(marks) if pair is not None]
        if not flagged:
            continue
        day, pair = marks[flagged[-1]]
        later = [d for d, _ in marks[flagged[-1] + 1 :]]
        probable = Probable(asset_id, day, later[0] if later else None, *pair)
        known = any(
            s.asset_id == asset_id
            and s.split_date > probable.after
            and (probable.before is None or s.split_date <= probable.before)
            for s in all_splits
        )
        if not known:
            out.append(probable)
    return out


def pending(splits: Iterable[Split], first_trade: dict[int, date]) -> list[Split]:
    """Divisions proposées qui changeraient quelque chose : l'actif a une opération avant la
    date (`first_trade` : premier jour d'opération par actif). Les autres restent en base, au
    cas où une opération plus ancienne serait saisie plus tard."""
    return [
        s
        for s in splits
        if s.status == "proposee"
        and s.asset_id in first_trade
        and first_trade[s.asset_id] < s.split_date
    ]
