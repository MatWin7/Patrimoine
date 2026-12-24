"""Contrôle du contenu d'une base reçue d'ailleurs, avant de l'accepter (D-184).

`profiles.check_restored` vérifie que le fichier est bien une base de l'app ; ici, ses valeurs.
Ses lignes sont recopiées dans une base neuve, créée par l'app (`rebuild`) : index, contraintes
et valeurs par défaut du fichier reçu, qui peuvent contenir des calculs, ne servent jamais.
Un nombre, une date ou une durée démesurés passent sans bruit dans SQLite (tout y est du texte),
puis bloquent l'app qui les affiche ou les parcourt. Les bornes sont bien plus larges que celles
de la saisie (`schemas`) : une valeur calculée a parfois 28 chiffres, et aucune sauvegarde
ordinaire ne doit être refusée.
"""

import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path

from app import db
from app.schemas import MAX_DATE, MIN_DATE

# Colonnes TEXT de chaque table, par nature. `tests/test_base_check.py` vérifie que toute
# colonne TEXT de schema.sql est rangée ici ou dans FREE : une colonne nouvelle ne s'oublie pas.
NUMBERS: dict[str, tuple[str, ...]] = {
    "account": ("cash", "deposits_before"),
    "asset": ("ter",),
    "operation": (
        "quantity",
        "unit_price",
        "amount",
        "fees",
        "portfolio_value",
        "offered",
        "tax_withheld",
    ),
    "price": ("price",),
    "fx_rate": ("rate",),
    "price_history": ("close",),
    "benchmark": ("rate",),
    "recurring": ("amount",),
    "target": ("pct",),
    "category_target": ("pct",),
    "defi_rate": ("apy",),
    "defi_check": ("quantity",),
    "debt": ("principal", "rate"),
    "debt_balance": ("balance",),
    "defi_borrow_flow": ("quantity",),
    "defi_borrow_check": ("quantity",),
    "defi_reserve": ("liquidation_threshold",),
    "asset_country": ("weight",),
    "asset_sector": ("weight",),
    "split": ("to_shares", "from_shares"),
    "dividend": ("amount",),
}
# Diviseurs dans les calculs : zéro ou négatif n'a pas de sens.
POSITIVE = {("fx_rate", "rate"), ("split", "to_shares"), ("split", "from_shares")}
DATES: dict[str, tuple[str, ...]] = {
    "account": ("cash_date", "opened_on"),
    "operation": ("op_date",),
    "fx_rate": ("rate_date",),
    "price_history": ("price_date",),
    "recurring": ("start_date", "last_due"),
    "defi_rate": ("rate_date",),
    "defi_check": ("check_date",),
    "debt": ("start_date",),
    "debt_balance": ("balance_date",),
    "defi_borrow_flow": ("flow_date",),
    "defi_borrow_check": ("check_date",),
    "defi_reserve": ("fetched_on",),
    "split": ("split_date",),
    "dividend": ("ex_date",),
    "dividend_done": ("ex_date",),
    "dividend_check": ("since",),
}
STAMPS: dict[str, tuple[str, ...]] = {"price": ("fetched_at",)}
STAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# Avant D-138, une année mal tapée (« 0202 ») était enregistrée, et l'app la supporte : refuser
# toute la sauvegarde pour elle ferait perdre l'accès au reste. Pas pour Aave, où elle bloque.
OLDEST = date(2, 1, 1)
MAX_INTEGER = 10**15  # numéros de ligne, positions ; au-delà, la page (JavaScript) les arrondit
MAX_MONTHS = 600  # durée d'une dette, comme à la saisie : une échéance est calculée par mois

MAX_POWER = 20  # partie entière de 20 chiffres au plus (saisie : 10^15)
MIN_POWER = -100  # chiffres après la virgule
MAX_DIGITS = 100


class BadContent(ValueError):
    """Valeur, lien ou structure impossible ; le message ne cite jamais la valeur."""


def _number_ok(text: object, positive: bool) -> bool:
    if not isinstance(text, str):
        return False
    try:
        value = Decimal(text)
    except InvalidOperation:
        return False
    if not value.is_finite() or (positive and value <= 0):
        return False
    _, digits, exponent = value.as_tuple()
    return (
        MIN_POWER <= exponent <= MAX_POWER
        and len(digits) <= MAX_DIGITS
        and value.adjusted() <= MAX_POWER
    )


def _date_ok(text: object, oldest: date) -> bool:
    try:
        day = date.fromisoformat(text)
    except (TypeError, ValueError):
        return False
    return oldest <= day <= MAX_DATE and text == day.isoformat()


def _stamp_ok(text: object) -> bool:
    try:
        return MIN_DATE <= datetime.strptime(text, STAMP_FORMAT).date() <= MAX_DATE
    except (TypeError, ValueError):
        return False


_TOKEN = re.compile(
    r"""'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/|"[^"]*"|`[^`]*`|\[[^\]]*\]|\w+|\S""", re.DOTALL
)


def _calls(sql: str) -> set[str]:
    """Mots suivis d'une parenthèse dans un texte SQL : fonctions appelées, tables, CHECK..."""
    tokens = [t for t in _TOKEN.findall(sql) if not t.startswith(("--", "/*"))]
    return {
        word.strip('"`[]').lower()
        for word, following in zip(tokens, tokens[1:], strict=False)
        if following == "(" and re.match(r"[\w\"`\[]", word)
    }


@cache
def _known_calls() -> frozenset[str]:
    scripts = [db.SCHEMA_PATH, *sorted(db.MIGRATIONS_DIR.glob("*.sql"))]
    return frozenset().union(*(_calls(p.read_text(encoding="utf-8")) for p in scripts))


def check_schema(conn: sqlite3.Connection) -> None:
    """Avant toute lecture du contenu : le schéma reçu n'appelle que les fonctions employées par
    l'app (vérifier l'intégrité recalcule les index et les contraintes de chaque ligne)."""
    for name, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL"):
        if name.startswith("sqlite_"):  # tables internes, nom réservé par SQLite
            continue
        if not _calls(sql) <= _known_calls():
            raise BadContent("des calculs qui ne sont pas ceux de Patrimoine")


def _columns(conn: sqlite3.Connection) -> dict[str, set[tuple[str, int]]]:
    """{table: {(colonne, nature)}} ; nature différente de 0 pour une colonne calculée."""
    tables = [
        name
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        if not name.startswith("sqlite_")
    ]
    return {
        table: {(row[1], row[6]) for row in conn.execute(f'PRAGMA table_xinfo("{table}")')}
        for table in tables
    }


def _expected_columns() -> dict[str, set[tuple[str, int]]]:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(db.SCHEMA_PATH.read_text(encoding="utf-8"))
        return _columns(conn)
    finally:
        conn.close()


def _row_ok(row: tuple) -> bool:
    """Ni float ni octets : l'app n'écrit que du texte et des entiers."""
    return all(
        value is None
        or isinstance(value, str)
        or (isinstance(value, int) and abs(value) <= MAX_INTEGER)
        for value in row
    )


def rebuild(source: Path, target: Path, *, key: str | None, seconds: float) -> None:
    """Recopie les lignes de `source`, déjà à la version actuelle du schéma, dans la base neuve
    `target` (chiffrée avec la même clé), puis contrôle celle-ci. Lève BadContent si une ligne
    ne respecte pas les contraintes du schéma, cite une ligne absente ou a une valeur
    impossible."""
    with (
        closing(db.connect(source, readonly=True, key=key)) as old,
        closing(db.connect(target, key=key)) as new,
    ):
        old.execute("PRAGMA trusted_schema = OFF")
        db.limit(old, seconds)
        tables = _columns(old)
        if tables != _expected_columns():
            raise BadContent("des tables qui ne sont pas celles de Patrimoine")
        new.executescript(db.SCHEMA_PATH.read_text(encoding="utf-8"))
        new.execute("PRAGMA foreign_keys = OFF")  # vérifiées à la fin, dans `check`
        with new:
            for table, columns in tables.items():
                names = ", ".join(f'"{name}"' for name, hidden in sorted(columns) if not hidden)
                marks = ", ".join("?" for _, hidden in columns if not hidden)
                new.execute(f'DELETE FROM "{table}"')  # lignes de départ de schema.sql
                insert = f'INSERT INTO "{table}" ({names}) VALUES ({marks})'
                try:
                    for row in old.execute(f'SELECT {names} FROM "{table}"'):
                        if not _row_ok(tuple(row)):
                            raise BadContent(f"une valeur impossible (table {table})")
                        new.execute(insert, tuple(row))
                except db.IntegrityError as err:
                    raise BadContent(f"une ligne impossible (table {table})") from err
            # Compteurs des numéros jamais réutilisés (opérations, divisions).
            for name, last in old.execute("SELECT name, seq FROM sqlite_sequence").fetchall():
                if isinstance(last, int) and 0 <= last <= MAX_INTEGER:
                    changed = new.execute(
                        "UPDATE sqlite_sequence SET seq = max(seq, ?) WHERE name = ?", (last, name)
                    )
                    if not changed.rowcount and name in tables:
                        new.execute(
                            "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, last)
                        )
        check(new)


def check(conn: sqlite3.Connection) -> None:
    """Lève BadContent si la base, déjà à la version actuelle du schéma, n'a pas la structure
    attendue, cite une ligne absente ou contient une valeur impossible."""
    if _columns(conn) != _expected_columns():
        raise BadContent("des tables qui ne sont pas celles de Patrimoine")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise BadContent("des lignes qui citent un compte ou un actif absent")
    kinds = (
        (NUMBERS, "un nombre impossible"),
        (DATES, "une date impossible"),
        (STAMPS, "une date impossible"),
    )
    for columns, problem in kinds:
        for table, names in columns.items():
            for name in names:
                # Noms écrits dans ce fichier, jamais lus dans la base reçue.
                for (value,) in conn.execute(
                    f'SELECT "{name}" FROM "{table}" WHERE "{name}" IS NOT NULL'
                ):
                    if columns is NUMBERS:
                        ok = _number_ok(value, (table, name) in POSITIVE)
                    elif columns is DATES:
                        ok = _date_ok(value, MIN_DATE if table.startswith("defi_") else OLDEST)
                    else:
                        ok = _stamp_ok(value)
                    if not ok:
                        raise BadContent(f"{problem} (table {table}, colonne {name})")
    for (months,) in conn.execute("SELECT months FROM debt WHERE months IS NOT NULL"):
        if not isinstance(months, int) or not 1 <= months <= MAX_MONTHS:
            raise BadContent("une durée impossible (table debt, colonne months)")
