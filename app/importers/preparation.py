"""Lignes d'un CSV prêtes à enregistrer : actif reconnu, devise, doublons (D-053).

Statuts d'une ligne :
- "ok" : sera importée ;
- "erreur" : illisible ou incohérente (message à l'appui) ;
- "actif_inconnu" : aucun actif enregistré ne correspond (le créer dans « Gérer » d'abord) ;
- "deja_importee" : la même ligne vient d'un import précédent (empreinte identique) ;
- "deja_saisie" : une opération saisie à la main a la même date, le même type, le même actif et
  la même quantité ou le même montant ; ignorée pour ne pas compter deux fois la même chose ;
- "ignoree" : écartée par un profil de plateforme (dépense par carte, virement...), D-071 ;
- "sans_compte" : partie du relevé (PEA, compte-titres...) reliée à aucun compte de l'app ;
- "deja_detenue" : ligne d'un relevé de positions (D-165) que le compte détient déjà ; l'importer
  doublerait la ligne (un relevé plus récent se rapproche avec « Vérifier un relevé », D-063).
"""

import hashlib
import sqlite3
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app import coherence, dividends, repository, valuations
from app.importers.csv_generique import CsvLine
from app.models import Account, Asset, Operation
from app.portfolio import PositionError, RateHistory, compute_positions

SOURCE = "csv"


@dataclass(frozen=True)
class Prepared:
    csv: CsvLine
    status: str
    message: str | None = None
    asset: Asset | None = None
    currency: str | None = None
    import_key: str | None = None
    account: Account | None = None


def find_asset(text: str, assets: list[Asset]) -> Asset | None:
    """ISIN, puis ticker Yahoo ou id CoinGecko, puis nom exact (sans tenir compte de la casse)."""
    key = text.strip()
    for match in (
        lambda a: a.isin and a.isin.upper() == key.upper(),
        lambda a: a.ticker and a.ticker.upper() == key.upper(),
        lambda a: a.coingecko_id and a.coingecko_id.lower() == key.lower(),
        lambda a: a.name.casefold() == key.casefold(),
    ):
        found = [a for a in assets if match(a)]
        if len(found) == 1:
            return found[0]
    return None


def _text(value: Decimal | None) -> str:
    """Écriture canonique d'un nombre : « 10 », « 10.0 » et « 10,00 » donnent la même empreinte."""
    return "" if value is None else format(value.normalize(), "f")


def platform_key(key: str) -> str:
    """Empreinte d'une ligne qui porte l'identifiant de l'opération chez la plateforme : stable
    quel que soit le compte choisi, et sans rien révéler de l'identifiant lui-même."""
    return hashlib.sha256(f"id|{key}".encode()).hexdigest()[:32]


def fingerprint(account_id: int, line: CsvLine, asset_id: int | None, occurrence: int) -> str:
    """Empreinte d'une ligne : la réimporter (ou un relevé qui la contient aussi) ne la double
    pas. `occurrence` distingue deux lignes identiques d'un même fichier (deux achats pareils
    le même jour) : la 2e garde sa place à chaque import du fichier."""
    parts = [
        str(account_id),
        line.op_date.isoformat(),
        line.op_type,
        str(asset_id or ""),
        _text(line.quantity),
        _text(line.unit_price),
        _text(line.amount),
        _text(line.fees),
        str(occurrence),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def _same_manual(op: Operation, line: CsvLine, account_id: int, asset_id: int | None) -> bool:
    if (op.account_id, op.op_date, op.op_type, op.asset_id) != (
        account_id,
        line.op_date,
        line.op_type,
        asset_id,
    ):
        return False
    if line.quantity is not None:
        return op.quantity == line.quantity
    return op.amount == line.amount


def prepare(
    conn: sqlite3.Connection,
    accounts: dict[str | None, Account],
    lines: list[CsvLine],
    assets: list[Asset],
    operations: list[Operation],
    fx: RateHistory | None = None,
    adjusted: list[Operation] | None = None,
) -> list[Prepared]:
    """`accounts` : compte de chaque partie du relevé (clé None pour l'import générique).
    `fx` : taux pour convertir une ligne `convertible` dans la devise de son actif (D-085)."""
    imported = {
        r[0]
        for r in conn.execute(
            "SELECT import_key FROM operation WHERE source = ? AND import_key IS NOT NULL",
            (SOURCE,),
        )
    }
    manual = [op for op in operations if op.source in ("manuel", dividends.SOURCE)]
    held, traded = _held(adjusted if adjusted is not None else operations)
    seen: dict[tuple, int] = {}
    snapshot_seen: set[tuple[int, int]] = set()
    out = []
    for line in lines:
        if line.error:
            out.append(Prepared(line, "erreur", line.error))
            continue
        if line.skip:
            out.append(Prepared(line, "ignoree", line.skip))
            continue
        # Actif d'abord : à la première utilisation, comptes et actifs se créent en même temps.
        account = accounts.get(line.part)
        asset = None
        if line.asset is not None:
            asset = find_asset(line.asset, assets)
            if asset is None and line.asset_name:
                asset = find_asset(line.asset_name, assets)
            if asset is None:
                out.append(
                    Prepared(
                        line, "actif_inconnu", f"actif inconnu « {line.asset} »", account=account
                    )
                )
                continue
        if account is None:
            out.append(Prepared(line, "sans_compte", "choisis le compte de cette partie"))
            continue
        # Devise : celle de l'actif pour un achat, une vente ou un dividende ; du compte sinon.
        currency = asset.currency if asset else account.currency
        if line.currency and line.currency != currency and line.convertible and asset and fx:
            line = convert_line(line, currency, fx)
        if line.currency and line.currency != currency:
            message = f"Devise {line.currency} au lieu de {currency} (celle du compte)"
            if asset and asset.asset_class in ("action", "etf"):
                message += f" : choisis pour cet actif une cotation en {line.currency}"
            elif asset:
                message += (
                    f" : passe la devise de « {asset.name} » à {line.currency} dans « Gérer »"
                    " (ses opérations seront converties)"
                )
            out.append(Prepared(line, "erreur", message, account=account, asset=asset))
            continue
        if found := coherence.line_problem(account, asset, line.op_type, line.op_date):
            message = found[1][0].upper() + found[1][1:]
            out.append(Prepared(line, "erreur", message, asset, account=account))
            continue
        if line.snapshot and line.quantity is None:
            # Valeur saisie (D-056) : le montant devient des parts au dernier prix connu, comme
            # dans le formulaire ; un titre coté doit avoir sa quantité.
            if not asset.manual:
                out.append(Prepared(line, "erreur", "Quantité manquante", asset, account=account))
                continue
            unit = valuations.unit_on(conn, asset.id, line.op_date)
            if unit <= 0:
                message = "Valeur de la part inconnue : saisis d'abord une valeur de cet actif"
                out.append(Prepared(line, "erreur", message, asset, account=account))
                continue
            quantity = (line.amount / unit).quantize(Decimal("0.00000001"))
            line = replace(line, quantity=quantity, unit_price=unit, amount=None)
        if line.key:
            key = platform_key(line.key)
        else:
            base = (line.op_date, line.op_type, asset.id if asset else None, _text(line.quantity))
            base += (_text(line.unit_price), _text(line.amount), _text(line.fees))
            occurrence = seen.get((account.id, *base), 0)
            seen[(account.id, *base)] = occurrence + 1
            key = fingerprint(account.id, line, asset.id if asset else None, occurrence)
        prepared = Prepared(line, "ok", None, asset, currency, key, account)
        if key in imported:
            prepared = replace(prepared, status="deja_importee", message="Déjà importée")
        elif line.snapshot and (account.id, asset.id) in traded:
            # Toute opération sur cette ligne, même soldée depuis : un relevé d'une date passée
            # la doublerait (titres fantômes aujourd'hui). Deuxième ligne du même actif dans le
            # fichier : copier-coller en double plus probable que deux lots.
            if quantity := held.get((account.id, asset.id)):
                message = f"Déjà dans ce compte ({_text(quantity)} parts)"
            elif (account.id, asset.id) in snapshot_seen:
                message = "Même actif plus haut dans le relevé"
            else:
                message = "Ce compte a déjà des opérations sur cet actif"
            prepared = replace(prepared, status="deja_detenue", message=message)
        elif any(_same_manual(op, line, account.id, asset.id if asset else None) for op in manual):
            message = "Une opération identique existe déjà (saisie à la main)"
            prepared = replace(prepared, status="deja_saisie", message=message)
        if line.snapshot and prepared.status == "ok":
            traded.add((account.id, asset.id))
            snapshot_seen.add((account.id, asset.id))
        out.append(prepared)
    out = _validated_dividends(conn, out, operations)
    # Positions d'une fusion : en actions d'aujourd'hui (D-163), comme tous les calculs ;
    # `operations` (telles que saisies) sert aux doublons, comparées aux lignes du relevé.
    out = _price_mergers(out, operations if adjusted is None else adjusted)
    return _orphan_dividends(out, operations)  # en dernier : une fusion refusée n'apporte rien


def _orphan_dividends(prepared: list[Prepared], operations: list[Operation]) -> list[Prepared]:
    """Dividende d'un actif que le compte n'a jamais détenu, ni dans l'app ni dans le fichier."""
    held = {(o.account_id, o.asset_id) for o in operations if o.op_type in coherence.ENTRIES}
    held |= {(o.to_account_id, o.asset_id) for o in operations if o.to_account_id}
    held |= {
        (p.account.id, p.asset.id)
        for p in prepared
        if p.status == "ok" and p.csv.op_type in coherence.ENTRIES
    }
    return [
        replace(p, status="erreur", message=coherence.never_held(p.account, p.asset))
        if p.status == "ok"
        and p.csv.op_type == "dividende"
        and (p.account.id, p.asset.id) not in held
        else p
        for p in prepared
    ]


def _validated_dividends(
    conn: sqlite3.Connection, prepared: list[Prepared], operations: list[Operation]
) -> list[Prepared]:
    """Dividende du relevé déjà validé parmi ceux proposés (D-171) : souvent à une autre date et
    pour un autre montant (brut), `_same_manual` ne le voit pas et il compterait deux fois. Chaque
    validation n'écarte qu'une ligne : un second versement du relevé reste importable."""
    paid_on = {o.id: o.op_date for o in operations if o.source == dividends.SOURCE}
    done: dict[tuple[int, int], dict[date, date]] = {}  # {détachement: jour saisi}
    for asset_id, account_id, day, op_id in repository.list_dividends_done(conn):
        if op_id in paid_on:
            done.setdefault((asset_id, account_id), {})[day] = paid_on[op_id]
    ex_dates: dict[int, set[date]] = {}
    for d in repository.list_dividends(conn):
        ex_dates.setdefault(d.asset_id, set()).add(d.ex_date)
    out = list(prepared)
    for (asset_id, account_id), validated in done.items():
        where = [
            i
            for i, p in enumerate(prepared)
            if p.status in ("ok", "deja_importee", "deja_saisie")
            and p.csv.op_type == "dividende"
            and (p.asset.id, p.account.id) == (asset_id, account_id)
        ]
        known = ex_dates.get(asset_id, set()) | set(validated)
        covered = []
        # Même jour que la validation : c'est lui, quel que soit le montant.
        for ex_date, day in validated.items():
            same = next((i for i in where if prepared[i].csv.op_date == day), None)
            if same is not None:
                covered.append(same)
                where.remove(same)
                known.discard(ex_date)
        left = set(validated) & known
        where.sort(key=lambda i: prepared[i].csv.op_date)
        days = [prepared[i].csv.op_date for i in where]
        for i, ex_date in zip(where, dividends.match(known, days), strict=True):
            if ex_date in left:
                left.remove(ex_date)
                covered.append(i)
        for i in covered:
            if out[i].status == "ok":
                message = "Dividende déjà validé dans « Revenus »"
                out[i] = replace(out[i], status="deja_saisie", message=message)
    return out


def _held(
    operations: list[Operation],
) -> tuple[dict[tuple[int, int], Decimal], set[tuple[int, int]]]:
    """Quantité détenue aujourd'hui par (compte, actif), et lignes qui ont une opération."""
    traded = {(o.account_id, o.asset_id) for o in operations if o.asset_id is not None}
    try:
        positions = compute_positions(operations)
    except PositionError:
        return {}, traded
    return {(p.account_id, p.asset_id): p.quantity for p in positions if p.quantity > 0}, traded


AMOUNTS = ("unit_price", "amount", "fees", "offered", "tax_withheld")


def convert_line(line: CsvLine, currency: str, fx: RateHistory) -> CsvLine:
    """Montants de la ligne dans `currency`, au taux BCE de son jour (D-085). Sans taux, la
    ligne reste dans sa devise : elle sera refusée avec le message habituel."""
    rates = fx.on(line.op_date)
    if line.currency not in rates or currency not in rates:
        return line
    factor = rates[currency] / rates[line.currency]

    def conv(value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return Decimal(format((value * factor).quantize(Decimal("1e-12")).normalize(), "f"))

    return replace(line, currency=currency, **{k: conv(getattr(line, k)) for k in AMOUNTS})


def as_operation(p: Prepared, op_id: int) -> Operation:
    line = p.csv
    return Operation(
        op_id,
        p.account.id,
        p.asset.id if p.asset else None,
        line.op_date,
        line.op_type,
        line.quantity,
        line.unit_price,
        line.amount,
        line.fees,
        p.currency,
        line.note,
    )


def _price_mergers(prepared: list[Prepared], operations: list[Operation]) -> list[Prepared]:
    """Fusion : l'ancien titre est vendu à son prix de revient du jour, le nouveau acheté pour
    ce même total. Ni plus-value ni mouvement d'espèces (D-071)."""
    links = {p.csv.merger for p in prepared if p.csv.merger}
    for link in sorted(
        links, key=lambda k: min(p.csv.op_date for p in prepared if p.csv.merger == k)
    ):
        pair = [i for i, p in enumerate(prepared) if p.csv.merger == link]
        if any(prepared[i].status != "ok" for i in pair):
            for i in pair:
                if prepared[i].status == "ok":
                    message = "Échange incomplet : l'autre ligne n'est pas importable"
                    prepared[i] = replace(prepared[i], status="erreur", message=message)
            continue
        sale = next(i for i in pair if prepared[i].csv.op_type == "vente")
        buy = next(i for i in pair if prepared[i].csv.op_type == "achat")
        day = prepared[sale].csv.op_date
        # Positions la veille de la fusion : base existante + lignes du fichier antérieures.
        before = [o for o in operations if o.op_date <= day]
        before += [
            as_operation(p, 10**9 + n)
            for n, p in enumerate(prepared)
            if p.status == "ok"
            and p.csv.op_date <= day
            and p.csv.unit_price is not None
            and not p.csv.merger
            and p.csv.op_type in ("achat", "vente", "solde_initial", "transfert_sortant")
        ]
        held = None
        try:
            held = next(
                (
                    pos
                    for pos in compute_positions(before)
                    if (pos.account_id, pos.asset_id)
                    == (prepared[sale].account.id, prepared[sale].asset.id)
                ),
                None,
            )
        except PositionError:
            pass
        quantity = prepared[sale].csv.quantity
        if held is None or held.quantity < quantity:
            for i in pair:
                message = (
                    "Échange impossible : tu ne détenais pas assez de l'ancien titre à cette date"
                )
                prepared[i] = replace(prepared[i], status="erreur", message=message)
            continue
        cost = held.cost * quantity / held.quantity
        new_qty = prepared[buy].csv.quantity
        prepared[sale] = replace(
            prepared[sale], csv=replace(prepared[sale].csv, unit_price=cost / quantity)
        )
        prepared[buy] = replace(
            prepared[buy], csv=replace(prepared[buy].csv, unit_price=cost / new_qty)
        )
    return prepared
