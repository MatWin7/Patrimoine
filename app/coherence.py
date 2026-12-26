"""Opérations possibles ou non (D-189) : ce qu'un compte peut contenir et ce qu'il peut recevoir.

Une seule table (`ACCEPTS`) et une seule liste de contrôles (`problems`) servent partout : à
l'écriture (`guard`, dans chaque route qui touche une opération, un compte ou un actif), à
l'aperçu d'un import, aux listes des formulaires (`accepts` de /api/accounts) et à la page
« Santé des données » pour ce qui était déjà enregistré.

N'est refusé que ce qui ne peut pas exister (un ETF sur un livret). Ce qui dépend du contrat ou
que l'app ne peut pas savoir (éligibilité exacte au PEA, supports d'une assurance-vie) passe.
"""

import sqlite3
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import repository
from app.models import CASH_ENTERED, Account, Asset, Operation
from app.portfolio import CENT, ZERO, PositionError

CLASSES = (
    "action", "etf", "fonds", "crypto", "obligation", "fonds_euros", "scpi", "or", "immobilier",
    "autre",
)  # fmt: skip

# Classes d'actif admises par type de compte. Larges exprès : au moindre doute, la classe passe.
# PEA : obligations convertibles d'un PEA-PME, bons de souscription (« Divers »). Crypto : jeton
# adossé à l'or, NFT ; une action « tokenisée » est une crypto. Assurance-vie et PER : parts de
# SCI (« Immobilier »). Immobilier : financement participatif (obligations), OPCI (fonds).
ACCEPTS: dict[str, tuple[str, ...]] = {
    "livret": (),
    "pea": ("action", "etf", "fonds", "obligation", "autre"),
    "cto": ("action", "etf", "fonds", "obligation", "scpi", "or", "autre"),
    "crypto": ("crypto", "or", "autre"),
    "assurance_vie": tuple(c for c in CLASSES if c != "crypto"),
    "per": tuple(c for c in CLASSES if c != "crypto"),
    "immobilier": ("immobilier", "scpi", "fonds", "obligation", "autre"),
    "autre": CLASSES,
}

KIND_NAMES = {
    "livret": "un livret",
    "pea": "un PEA",
    "cto": "un compte-titres",
    "crypto": "un compte crypto",
    "assurance_vie": "une assurance-vie",
    "per": "un PER",
    "immobilier": "un compte immobilier",
    "autre": "un compte « Autre »",
}
CLASS_NAMES = {
    "action": "une action",
    "etf": "un ETF",
    "fonds": "un fonds",
    "crypto": "une crypto",
    "obligation": "une obligation",
    "fonds_euros": "un fonds euros",
    "scpi": "une SCPI",
    "or": "de l'or",
    "immobilier": "un bien immobilier",
    "autre": "un actif divers",
}
# Où ranger la classe, dit dans le message de refus.
HOMES = {
    "action": "un PEA ou un compte-titres",
    "etf": "un PEA ou un compte-titres",
    "fonds": "un compte-titres ou une assurance-vie",
    "crypto": "un compte crypto",
    "obligation": "un compte-titres",
    "fonds_euros": "une assurance-vie ou un PER",
    "scpi": "un compte immobilier ou une assurance-vie",
    "or": "un compte-titres ou un compte « Autre »",
    "immobilier": "un compte immobilier",
    "autre": "un compte « Autre »",
}

OP_NAMES = {
    "achat": "Achat",
    "vente": "Vente",
    "solde_initial": "Déjà détenu",
    "transfert_sortant": "Transfert",
    "dividende": "Dividende",
    "frais": "Frais",
    "versement": "Versement",
    "retrait": "Retrait",
}
ENTRIES = ("achat", "solde_initial")  # font entrer un actif sur le compte
CASH_OPS = ("versement", "retrait", "frais")

# États de l'EEE (UE, Islande, Liechtenstein, Norvège) : une action de PEA vient d'une société
# qui y a son siège. L'ISIN n'en donne qu'un indice : signalé, jamais refusé.
EEE = frozenset(
    "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK"
    .split()
)  # fmt: skip


class CoherenceError(PositionError):
    """Opération, compte ou actif qui créerait une situation impossible (réponse 422)."""


@dataclass(frozen=True)
class Problem:
    # classe, ouverture, dividende, orphelin, pea, portefeuille, devise, solde, programme
    rule: str
    key: tuple  # même situation avant et après une écriture : même clé
    detail: str  # ce qui ne va pas et quoi faire
    account_id: int
    asset_id: int | None = None
    operation_id: int | None = None
    depth: Decimal = ZERO  # découvert certain d'un livret : l'aggraver est refusé aussi


def accepts(kind: str) -> tuple[str, ...]:
    return ACCEPTS[kind]


def _day(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def _what(op_type: str, day: date) -> str:
    name = "Ligne déjà détenue" if op_type == "solde_initial" else OP_NAMES[op_type]
    return f"{name} du {_day(day)}"


def class_problem(account: Account, asset: Asset) -> str | None:
    if asset.asset_class in ACCEPTS[account.kind]:
        return None
    home = HOMES[asset.asset_class]
    if account.kind == "livret":
        return (
            f"un livret ne contient que de l'argent, « {asset.name} » ne peut pas être sur"
            f" « {account.name} ». Choisis {home}."
        )
    return (
        f"{KIND_NAMES[account.kind]} ne peut pas contenir {CLASS_NAMES[asset.asset_class]}"
        f" (« {asset.name} » sur « {account.name} »). Choisis {home}."
    )


def line_problem(
    account: Account, asset: Asset | None, op_type: str, day: date, *, funded: bool = False
) -> tuple[str, str] | None:
    """(règle, message) d'une opération impossible sur ce compte, vue seule : sans les autres
    opérations. `funded` : retrait payé par une vente faite sur ce compte. `op_type` : celui qui
    arrive sur le compte (l'arrivée d'un transfert se contrôle comme « titres déjà détenus »,
    celle d'un retrait comme un versement)."""
    if asset is not None and op_type in ENTRIES:
        if message := class_problem(account, asset):
            return "classe", message
    if asset is not None and op_type == "dividende" and asset.asset_class == "crypto":
        return "dividende", (
            f"une crypto (« {asset.name} ») ne verse pas de dividende. Une récompense se saisit"
            " comme un achat, avec sa part offerte."
        )
    if account.custody == "wallet" and (
        op_type == "versement" or op_type == "retrait" and not funded
    ):
        return "portefeuille", (
            f"« {account.name} » est un portefeuille personnel, il ne contient pas d'argent"
            " en banque"
            + (", sauf le produit d'une vente. " if op_type == "retrait" else ". ")
            + "Choisis la plateforme ou la banque concernée."
        )
    # Titres déjà détenus : ils ont pu être achetés ailleurs, avant l'ouverture de ce compte.
    if account.opened_on and day < account.opened_on and op_type != "solde_initial":
        return "ouverture", (
            f"« {account.name} » n'a été ouvert que le {_day(account.opened_on)}. Corrige la date"
            " de l'opération, ou la date d'ouverture du compte."
        )
    return None


def never_held(account: Account, asset: Asset) -> str:
    return (
        f"« {asset.name} » n'a jamais été détenu sur « {account.name} ». Il y faut d'abord un"
        " achat, ou des titres déjà détenus."
    )


def arrival_problem(
    source: Account | None,
    dest: Account,
    asset: Asset | None,
    op_type: str,
    currency: str,
    day: date,
) -> tuple[str, str] | None:
    """(règle, message) d'un transfert de titres ou d'un retrait vers `dest`, un autre compte de
    l'app. `source` ou `asset` inconnu (aperçu d'un import) : contrôlé sans lui."""
    cash = op_type == "retrait"
    if found := line_problem(dest, asset, "versement" if cash else "solde_initial", day):
        return found
    if cash and dest.kind != "crypto" and currency != dest.currency:
        return "devise", (
            f"montant en {currency}, alors que « {dest.name} » est en {dest.currency}."
            " Saisis un retrait hors de l'app, puis un versement du montant reçu."
        )
    # « Autre » : ce peut être un PEA d'une autre banque.
    if not cash and dest.kind == "pea" and source and source.kind not in ("pea", "autre"):
        return "pea", (
            "un PEA ne reçoit que de l'argent, ou les titres d'un autre PEA :"
            f" « {asset.name if asset else 'ce titre'} » ne peut pas passer de « {source.name} »"
            f" à « {dest.name} ». Saisis une vente, un versement, puis un achat."
        )
    return None


def problems(
    accounts: Iterable[Account],
    assets: Iterable[Asset],
    operations: Iterable[Operation],
    recurring: Iterable[dict] = (),
) -> list[Problem]:
    """Toutes les situations impossibles des données, dans l'ordre des opérations."""
    by_id = {a.id: a for a in accounts}
    assets_by_id = {a.id: a for a in assets}
    ops = list(operations)
    held = {
        (o.account_id if o.op_type in ENTRIES else o.to_account_id, o.asset_id)
        for o in ops
        if o.op_type in (*ENTRIES, "transfert_sortant")
    }
    out: list[Problem] = []

    def add(op: Operation, account: Account, rule: str, message: str) -> None:
        # Seulement ce qui fait la situation : si cela change en restant impossible (livret changé
        # en compte crypto), c'est une nouvelle erreur ; un changement sans rapport, non.
        key = (rule, op.id, account.id)
        if rule == "classe":
            key += (account.kind, assets_by_id[op.asset_id].asset_class)
        elif rule == "devise":
            key += (account.currency,)
        detail = f"{_what(op.op_type, op.op_date)} : {message}"
        out.append(Problem(rule, key, detail, account.id, op.asset_id, op.id))

    for op in ops:
        account, asset = by_id[op.account_id], assets_by_id.get(op.asset_id)
        funded = op.id not in account.unfunded
        if found := line_problem(account, asset, op.op_type, op.op_date, funded=funded):
            add(op, account, *found)
        elif op.op_type == "dividende" and (account.id, op.asset_id) not in held:
            add(op, account, "orphelin", never_held(account, asset))
        # Une opération d'argent est dans la devise de son compte. Sur un compte crypto, elle est
        # convertie (D-085) ; ailleurs, elle ne compterait plus dans les espèces.
        if op.op_type in CASH_OPS and account.kind != "crypto" and op.currency != account.currency:
            message = (
                f"montant en {op.currency}, alors que « {account.name} » est en"
                f" {account.currency} : il ne compterait plus dans ses espèces. Garde la devise"
                " du compte, ou crée un autre compte."
            )
            add(op, account, "devise", message)
        if dest := by_id.get(op.to_account_id):
            args = (account, dest, asset, op.op_type, op.currency, op.op_date)
            if found := arrival_problem(*args):
                add(op, dest, *found)

    for account in by_id.values():
        if account.kind == "livret" and account.cash < 0:
            detail = (
                f"Le solde de « {account.name} » passe sous zéro ({account.cash:.2f}"
                f" {account.currency}) : il manque un versement, ou un retrait était déjà compris"
                " dans le solde saisi (ressaisis-le alors)."
            )
            # Retrait daté d'avant le solde saisi : ce solde le comprenait peut-être déjà. Le
            # découvert n'est certain que si le compte est négatif avec ou sans ces opérations.
            depth = -max(account.cash, account.cash - account.cash_backdated)
            out.append(Problem("solde", ("solde", account.id), detail, account.id, depth=depth))

    for r in recurring:
        account, asset = by_id[r["account_id"]], assets_by_id[r["asset_id"]]
        if message := class_problem(account, asset):
            key = ("programme", r["id"], account.id, asset.id, account.kind, asset.asset_class)
            detail = f"Achat programmé : {message}"
            out.append(Problem("programme", key, detail, account.id, asset.id))
    return out


def current(conn: sqlite3.Connection) -> list[Problem]:
    """Situations impossibles de la base ouverte."""
    return problems(
        repository.list_accounts(conn),
        repository.list_assets(conn),
        repository.list_operations(conn, as_entered=True),
        repository.list_recurring(conn),
    )


@contextmanager
def guard(
    conn: sqlite3.Connection, *, rewritten: Collection[int] = (), ignore: Collection[str] = ()
) -> Iterator[None]:
    """Refuse (`CoherenceError`) une écriture qui crée une situation impossible ; l'appelant
    annule alors la transaction. Ce qui l'était déjà ne bloque pas le reste. `rewritten` :
    opérations réécrites, contrôlées comme des nouvelles. `ignore` : règles à laisser passer
    pour les autres opérations."""
    before = {p.key: p.depth for p in current(conn) if p.operation_id not in rewritten}
    yield
    for p in current(conn):
        if p.rule in ignore and p.operation_id not in rewritten:
            continue
        # Solde d'un livret : seul un découvert certain (`depth` > 0) et nouveau compte.
        if p.rule == "solde":
            new = p.depth > max(before.get(p.key, ZERO), ZERO)
        else:
            new = p.key not in before
        if new:
            raise CoherenceError(p.detail)


def keep_cash(conn: sqlite3.Connection, old: Account, new: Account) -> None:
    """Changement de type ou de devise vers un compte dont les espèces se déduisent des versements
    (D-191) : refuse (`CoherenceError`) qu'elles changent sans que l'utilisateur ait indiqué
    combien il a versé. Un champ « Versements » modifié l'emporte : c'est le total de sa banque."""
    if new.kind in CASH_ENTERED:
        return  # le solde du formulaire devient la référence
    if old.currency != new.currency:
        counted = (o for o in repository.list_operations(conn) if o.account_id == new.id)
        if any(o.currency == old.currency for o in counted):
            raise CoherenceError(
                f"« {old.name} » a des opérations en {old.currency}, qui ne compteraient plus dans"
                f" ses espèces. Change d'abord la devise de ses actifs, ou crée un autre compte en"
                f" {new.currency}."
            )
    if old.kind == new.kind or abs(new.cash - old.cash) < CENT:
        return
    if new.deposits_before not in (ZERO, old.deposits_before):
        return
    change = f"Les espèces de « {old.name} » passeraient de {old.cash:.2f} à {new.cash:.2f}"
    if new.cash > old.cash:
        raise CoherenceError(
            f"{change} {new.currency} : sur ce type de compte, elles se déduisent des opérations."
            " Il manque sans doute un retrait : enregistre-le d'abord."
        )
    if new.kind == "immobilier":
        raise CoherenceError(
            f"{change} {new.currency} : un compte immobilier n'a pas de solde à saisir."
            " Enregistre d'abord un retrait, par exemple vers un autre de tes comptes."
        )
    raise CoherenceError(
        f"{change} {new.currency} : sur ce type de compte, elles se déduisent de ce que tu as"
        " versé. Remplis « Versements » avec le total lu à ta banque, ou"
        f" {repository.deposits_for(new, old.cash):.2f} {new.currency} pour garder ces espèces."
    )


def outside_eea(accounts: Iterable[Account], held: Iterable[tuple[int, Asset]]) -> list[tuple]:
    """Actions d'un PEA dont l'ISIN est d'un pays hors de l'EEE : (compte, actif). Un indice
    seulement, à vérifier par l'utilisateur."""
    peas = {a.id: a for a in accounts if a.kind == "pea"}
    return [
        (peas[account_id], asset)
        for account_id, asset in held
        if account_id in peas
        and asset.asset_class == "action"
        and asset.isin
        and asset.isin[:2] not in EEE
    ]
