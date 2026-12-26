"""Santé des données (D-164) : ce qui, dans les données, fausse ou fragilise un calcul.

Fonctions pures, sans réseau ni base : l'API leur donne ce qu'elle a lu. Chaque contrôle rend
des `Point` (un par chose à regarder) ; la page les range dans un tableau, chaque ligne
renvoyant à l'écran qui corrige. Rien n'est corrigé ici : la page ne fait que montrer.

Deux gravités : « alerte » (un chiffre affiché est probablement faux ou manquant) et « info »
(un repère à garder à jour, sans effet sur un calcul).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app import coherence
from app.models import CASH_ENTERED, Account, Asset, Operation
from app.splits import Probable

ALERTE = "alerte"
INFO = "info"

STALE_DAYS = 3  # jours ouvrés sans cours avant d'alerter (un week-end et un jour férié passent)
LATE_DAYS = 7  # jours de retard d'une échéance d'achat programmé avant d'alerter
STALE_BALANCE_DAYS = 90  # solde d'espèces saisi il y a plus longtemps : à recaler
RATE_GAP_DAYS = 7  # opération plus ancienne que le premier taux connu de plus de ces jours

# Écran qui corrige (ancre de la page, nom affiché) ; « Actualiser » rapporte aussi les taux.
GERER = ("gerer", "Gérer")
COMPTES = ("comptes", "Comptes et actifs")
POSITIONS = ("positions", "Positions")
APERCU = ("apercu", "Vue d'ensemble")


@dataclass(frozen=True)
class Point:
    # Clé stable : cours, taux, transfert, division, echeance, compte, vide, impossible, pea
    check: str
    severity: str
    label: str  # nom court du contrôle, affiché
    subject: str  # actif, compte ou devise concerné
    detail: str
    page: str  # ancre de l'écran qui corrige
    page_label: str
    # Ce que la page ouvre d'un clic (D-198) : l'opération, sinon l'actif, sinon le compte ; à
    # défaut, la carte de l'écran qui corrige.
    account_id: int | None = None
    asset_id: int | None = None
    operation_id: int | None = None
    card: str | None = None


def _point(
    check: str, severity: str, label: str, subject: str, detail: str, where, **target
) -> Point:
    return Point(check, severity, label, subject, detail, *where, **target)


def business_days(since: date, today: date) -> int:
    """Jours ouvrés (lundi à vendredi) écoulés après `since`, jusqu'à `today` compris. Les jours
    fériés ne sont pas connus : ils comptent comme des jours ouvrés."""
    days = (today - since).days
    if days <= 0:
        return 0
    full, extra = divmod(days, 7)
    count = full * 5
    for i in range(1, extra + 1):
        if (since + timedelta(days=i)).weekday() < 5:
            count += 1
    return count


def stale_prices(
    held: Iterable[Asset], last_price: dict[int, date | None], today: date
) -> list[Point]:
    """Lignes détenues dont le dernier cours en ligne a plus de `STALE_DAYS` jours ouvrés, ou
    qui n'en ont aucun. Une valeur saisie (D-056) n'a pas de cours : hors contrôle."""
    out = []
    for asset in held:
        if asset.manual:
            continue
        day = last_price.get(asset.id)
        if day is None:
            detail = "Aucun cours enregistré."
        elif (age := business_days(day, today)) > STALE_DAYS:
            detail = f"Dernier cours du {day.strftime('%d/%m/%Y')} ({age} jours ouvrés)."
        else:
            continue
        target = {"asset_id": asset.id}
        out.append(_point("cours", ALERTE, "Cours périmé", asset.name, detail, COMPTES, **target))
    return out


def missing_rates(
    currencies: dict[str, date],
    series: dict[str, list[tuple[date, Decimal]]],
) -> list[Point]:
    """Devises utilisées sans taux de change enregistré, ou dont les opérations les plus
    anciennes précèdent le premier taux connu (converties alors au plus ancien, D-081).

    `currencies` : devise -> date de la plus ancienne opération dans cette devise (ou
    d'aujourd'hui pour une devise seulement portée par un actif ou un compte).
    `series` : taux enregistrés par devise, triés."""
    out = []
    for currency, first_use in sorted(currencies.items()):
        if currency == "EUR":
            continue
        rates = series.get(currency) or []
        if not rates:
            detail = "Aucun taux enregistré : les montants dans cette devise ne sont pas convertis."
            out.append(_point("taux", ALERTE, "Taux de change", currency, detail, APERCU))
        elif (rates[0][0] - first_use).days > RATE_GAP_DAYS:
            detail = (
                f"Opérations depuis le {first_use.strftime('%d/%m/%Y')}, premier taux du "
                f"{rates[0][0].strftime('%d/%m/%Y')} : les plus anciennes y sont converties."
            )
            out.append(_point("taux", INFO, "Taux de change", currency, detail, APERCU))
    return out


def transfers_without_arrival(
    operations: Iterable[Operation], accounts: dict[int, Account]
) -> list[Point]:
    """Transferts sortants et retraits sans compte d'arrivée ni destination : l'app ne sait pas
    s'ils ont quitté le patrimoine ou rejoint un autre compte (D-085)."""
    out = []
    for op in sorted(operations, key=lambda o: (o.op_date, o.id)):
        if op.op_type not in ("transfert_sortant", "retrait"):
            continue
        if op.to_account_id is not None or (op.destination or "").strip():
            continue
        account = accounts.get(op.account_id)
        what = "Retrait" if op.op_type == "retrait" else "Transfert sortant"
        day = op.op_date.strftime("%d/%m/%Y")
        detail = (
            f"Où est parti ce retrait du {day} ? Indique le compte ou la dépense."
            if op.op_type == "retrait"
            else f"Où sont partis ces titres le {day} ? Indique le compte ou la destination."
        )
        subject = account.name if account else "?"
        target = {"operation_id": op.id}
        out.append(_point("transfert", ALERTE, what, subject, detail, POSITIONS, **target))
    return out


def impossible(
    found: Iterable[coherence.Problem], accounts: dict[int, Account], assets: dict[int, Asset]
) -> list[Point]:
    """Situations impossibles déjà enregistrées (D-189) : l'app les refuse désormais, celles
    d'avant restent telles quelles. Une ligne par règle, compte et actif, la première opération à
    l'appui. Un livret à découvert parce que des titres y ont été « achetés » : seuls les titres
    sont signalés, le reste en découle."""
    found = list(found)
    misplaced = {p.account_id for p in found if p.rule == "classe"}
    groups: dict[tuple, list[coherence.Problem]] = {}
    for p in found:
        if p.rule == "solde" and p.account_id in misplaced:
            continue
        groups.setdefault((p.rule, p.account_id, p.asset_id), []).append(p)
    out = []
    for (rule, account_id, asset_id), items in groups.items():
        if rule == "solde":
            where, target = COMPTES, {"account_id": account_id}
        elif rule == "programme":
            where, target = GERER, {"card": "achats-programmes"}
        else:
            where, target = POSITIONS, {"operation_id": items[0].operation_id}
        subject = assets[asset_id].name if asset_id else accounts[account_id].name
        more = f" (et {len(items) - 1} autres opérations)" if len(items) > 2 else ""
        more = more or (" (et une autre opération)" if len(items) == 2 else "")
        detail = items[0].detail + more
        label = "Opération impossible"
        out.append(_point("impossible", ALERTE, label, subject, detail, where, **target))
    return out


def pea_outside_eea(found: Iterable[tuple[Account, Asset]]) -> list[Point]:
    """Action d'un PEA à l'ISIN d'un pays hors de l'Espace économique européen : non éligible,
    sauf si le siège de la société est ailleurs que ne le dit l'ISIN."""
    return [
        _point(
            "pea",
            INFO,
            "PEA à vérifier",
            asset.name,
            f"ISIN {asset.isin[:2]} sur « {account.name} » : un PEA n'admet que des sociétés de"
            " l'Union européenne ou de l'EEE.",
            COMPTES,
            asset_id=asset.id,
        )
        for account, asset in found
    ]


def late_recurring(
    items: Iterable[dict],
    due_dates: dict[int, list[date]],
    names: dict[int, str],
    today: date,
) -> list[Point]:
    """Achats programmés dont une échéance attend depuis plus de `LATE_DAYS` jours : elle n'est
    ni validée ni ignorée (D-055), l'achat manque aux positions."""
    out = []
    for item in items:
        dues = due_dates.get(item["id"]) or []
        if not dues or (today - dues[0]).days <= LATE_DAYS:
            continue
        many = f" ({len(dues)} échéances)" if len(dues) > 1 else ""
        detail = f"Échéance du {dues[0].strftime('%d/%m/%Y')} à valider ou ignorer{many}."
        subject = names.get(item["asset_id"], "?")
        target = {"card": "achats-programmes"}
        out.append(
            _point("echeance", ALERTE, "Échéance en retard", subject, detail, GERER, **target)
        )
    return out


def unreconciled(
    accounts: Iterable[Account], with_operations: set[int], today: date
) -> list[Point]:
    """Comptes dont le solde d'espèces est saisi (livret, CTO, crypto, autre, D-075) et n'a pas
    été recalé sur la banque depuis `STALE_BALANCE_DAYS` jours, ou jamais. Les autres comptes
    (PEA, assurance-vie, PER) déduisent leurs espèces : la date d'un rapprochement n'y est pas
    gardée, ils ne sont pas contrôlés."""
    out = []
    for account in accounts:
        if account.kind not in CASH_ENTERED:
            continue
        if account.id not in with_operations and not account.cash:
            continue  # compte vide : rien à rapprocher
        day = account.cash_date
        if day is None:
            detail = "Solde des espèces jamais saisi : à comparer à la banque."
        elif (today - day).days > STALE_BALANCE_DAYS:
            detail = f"Solde saisi le {day.strftime('%d/%m/%Y')} ({(today - day).days} jours)."
        else:
            continue
        target = {"account_id": account.id}
        out.append(
            _point("compte", INFO, "Compte à rapprocher", account.name, detail, COMPTES, **target)
        )
    return out


def empty_accounts(accounts: Iterable[Account], used: set[int]) -> list[Point]:
    """Comptes sans opération ni montant saisi (D-195) : ils comptent pour 0 € sans que rien ne
    le dise. `used` : comptes d'une opération, ou qui en reçoivent un transfert. Un compte soldé
    a des opérations : il n'est pas signalé."""
    return [
        _point(
            "vide",
            INFO,
            "Compte vide",
            account.name,
            "Il compte pour 0 € : indique son solde ou ajoute ses placements.",
            COMPTES,
            account_id=account.id,
        )
        for account in accounts
        if account.id not in used and not account.cash and not account.deposits_before
    ]


def probable_divisions(probables: Iterable[Probable], names: dict[int, str]) -> list[Point]:
    """Divisions que les prix saisis laissent deviner (D-163), pas encore réglées."""
    out = []
    for p in probables:
        ratio = f"{p.to_shares.normalize():f} pour {p.from_shares.normalize():f}"
        after = p.after.strftime("%d/%m/%Y")
        detail = f"Prix saisis compatibles avec une division {ratio} après le {after}."
        subject = names.get(p.asset_id, "?")
        target = {"card": "divisions"}
        out.append(
            _point("division", ALERTE, "Division probable", subject, detail, COMPTES, **target)
        )
    return out
