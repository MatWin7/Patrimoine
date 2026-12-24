"""Accès SQLite : chemin de la base, connexion, création du schéma, conversions Decimal."""

import os
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from decimal import Decimal
from pathlib import Path

from app import private
from app.config import APP_DIR

# SQLCipher (D-166) : SQLite qui chiffre chaque page du fichier. Chargé à part : si sa
# bibliothèque manque ou est bloquée par le système, les profils non chiffrés marchent quand même.
try:
    import sqlcipher3
except (ImportError, OSError):  # pragma: no cover - dépend de l'installation
    sqlcipher3 = None
else:
    # Journal interne de SQLCipher coupé (réglage du processus) : il écrit sinon chaque clé
    # refusée sur la sortie d'erreur, recopiée dans journal.txt par l'app empaquetée (D-126).
    with closing(sqlcipher3.connect(":memory:")) as _quiet:
        _quiet.execute("PRAGMA cipher_log_level = NONE")

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
SCHEMA_VERSION = 28  # doit correspondre au PRAGMA user_version de schema.sql
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# Base du profil de la requête en cours (D-098), posée par le middleware de app.main. Une
# ContextVar est propre à chaque requête : deux onglets sur deux profils ne se mélangent pas.
current_profile_db: ContextVar[Path | None] = ContextVar("current_profile_db", default=None)


class NoProfileSelected(RuntimeError):
    """Profils actifs mais aucun choisi : ne jamais retomber en silence sur une autre base."""


def db_path() -> Path:
    """Base à utiliser : PATRIMOINE_DB (ex. data/demo.db) si définie, sinon celle du profil de
    la requête, sinon data/patrimoine.db quand les profils ne sont pas activés."""
    value = os.environ.get("PATRIMOINE_DB")
    if value:
        path = Path(value)
        return path if path.is_absolute() else APP_DIR / path  # Patrimoine.exe : son dossier
    if (chosen := current_profile_db.get()) is not None:
        return chosen
    from app import profiles  # import ici : profiles importe db

    if profiles.enabled():
        raise NoProfileSelected("Aucun profil choisi pour cette requête.")
    return profiles.DATA_DIR / profiles.LEGACY_FILE


def conn_key(conn: sqlite3.Connection) -> str:
    """Fichier de la base d'une connexion : clé des mémoires de processus (prix de la veille,
    historiques déjà complétés...) pour que deux profils ne partagent pas ces repères (D-098)."""
    return conn.execute("PRAGMA database_list").fetchone()[2] or ":memory:"


# Erreurs des deux modules : une base chiffrée passe par sqlcipher3, dont les classes d'erreur
# ne dérivent pas de celles de sqlite3. `except db.IntegrityError` attrape les deux.
_CIPHER = (sqlcipher3.dbapi2,) if sqlcipher3 is not None else ()
Error = (sqlite3.Error, *(m.Error for m in _CIPHER))
DatabaseError = (sqlite3.DatabaseError, *(m.DatabaseError for m in _CIPHER))
IntegrityError = (sqlite3.IntegrityError, *(m.IntegrityError for m in _CIPHER))
SQLITE_HEADER = b"SQLite format 3\x00"
KEY_PATTERN = re.compile(r"[0-9a-f]{64}")
# Format des bases chiffrées, figé : une version future de SQLCipher qui changerait ses réglages
# par défaut lirait toujours les bases créées aujourd'hui.
CIPHER_COMPATIBILITY = 4


class DatabaseLocked(sqlite3.DatabaseError):
    """Base chiffrée dont la clé n'est pas en mémoire : le profil n'est pas déverrouillé."""


class CipherUnavailable(RuntimeError):
    """Bibliothèque SQLCipher absente ou bloquée : les profils chiffrés ne peuvent pas s'ouvrir."""


# Clés des bases chiffrées déverrouillées (D-166) : chemin résolu -> clé de données en
# hexadécimal. Posées au déverrouillage d'un profil, retirées à son verrouillage. Jamais écrites.
_keys: dict[str, str] = {}
_keys_lock = threading.Lock()


def _key_slot(path: Path) -> str:
    return str(Path(path).resolve())


def remember_key(path: Path, key: bytes) -> None:
    with _keys_lock:
        _keys[_key_slot(path)] = key.hex()


def forget_key(path: Path) -> None:
    with _keys_lock:
        _keys.pop(_key_slot(path), None)


def key_for(path: Path) -> str | None:
    with _keys_lock:
        return _keys.get(_key_slot(path))


def is_encrypted(path: Path) -> bool:
    """Fichier qui n'est pas une base SQLite en clair : une base chiffrée commence par 16 octets
    tirés au hasard au lieu de l'en-tête « SQLite format 3 ». Fichier absent ou vide : non."""
    try:
        with Path(path).open("rb") as f:
            head = f.read(16)
    except FileNotFoundError:
        return False
    return bool(head) and head != SQLITE_HEADER


def cipher_available() -> bool:
    return sqlcipher3 is not None


def _cipher_connect(path: Path, key: str, readonly: bool):
    if sqlcipher3 is None:
        raise CipherUnavailable(
            "Le module de chiffrement (SQLCipher) ne se charge pas sur cet ordinateur : "
            "les profils chiffrés ne peuvent pas s'ouvrir."
        )
    if not KEY_PATTERN.fullmatch(key):  # jamais de texte libre dans le PRAGMA ci-dessous
        raise ValueError("Clé de base invalide.")
    if readonly:
        conn = sqlcipher3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    else:
        conn = sqlcipher3.connect(str(path))
    # Clé brute (x'...') : SQLCipher ne repasse pas par sa propre dérivation lente (PBKDF2, environ
    # 100 ms), déjà faite une fois au déverrouillage par scrypt. Ouvrir coûte alors ~0,1 ms.
    conn.execute(f"PRAGMA key = \"x'{key}'\"")
    conn.execute(f"PRAGMA cipher_compatibility = {CIPHER_COMPATIBILITY}")
    return conn


def connect(path: Path | None = None, *, readonly: bool = False, key: str | None = None):
    """Ouvre une connexion avec les clés étrangères actives (SQLite les désactive par défaut).

    La seule porte vers une base (D-166) : une base chiffrée s'ouvre avec SQLCipher et la clé de
    son profil déverrouillé (ou `key`, en hexadécimal) ; une base en clair, avec sqlite3 comme
    avant. Base chiffrée sans clé connue : DatabaseLocked, jamais une base vide créée à la place.
    `readonly` : rien ne peut être créé ni modifié (mode=ro)."""
    path = path or db_path()
    key = key or key_for(path)
    if not readonly:  # base neuve : réservée au compte avant d'y écrire (D-183)
        try:
            private.create(Path(path))
        except OSError:
            pass  # dossier absent ou en lecture seule : SQLite le dira avec sa propre erreur
    if key is not None:
        conn = _cipher_connect(path, key, readonly)
        conn.row_factory = sqlcipher3.Row
    else:
        if is_encrypted(path):
            raise DatabaseLocked(
                f"Base chiffrée (profil verrouillé) ou illisible : {Path(path).name}"
            )
        if readonly:
            conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
        else:
            conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _table_counts(conn) -> dict[str, int]:
    names = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    return {n: conn.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}


def convert(source: Path, target: Path, *, source_key: str | None, target_key: str | None) -> None:
    """Copie `source` dans le nouveau fichier `target`, chiffrée avec `target_key` ou en clair
    (None), par `sqlcipher_export` (D-166) : la façon prévue par SQLCipher de passer d'une base
    en clair à une base chiffrée et inversement. La copie est relue avant d'être rendue : mêmes
    tables, même nombre de lignes dans chacune, même version du schéma, intégrité vérifiée.
    Le fichier `source` n'est jamais modifié. ValueError si la relecture échoue."""
    if sqlcipher3 is None:
        raise CipherUnavailable("Le module de chiffrement (SQLCipher) ne se charge pas ici.")
    if Path(target).exists():
        raise FileExistsError(target)
    for key in (source_key, target_key):
        if key is not None and not KEY_PATTERN.fullmatch(key):
            raise ValueError("Clé de base invalide.")
    private.create(Path(target))
    if source_key is not None:
        src = _cipher_connect(source, source_key, readonly=False)
    else:
        src = sqlcipher3.connect(str(source))  # sans PRAGMA key : base en clair
    try:
        # ATTACH est interdit pendant une transaction : d'abord la copie rattachée, puis une
        # transaction de lecture qui fige la base d'origine le temps de l'export.
        attach_key = f"x'{target_key}'" if target_key is not None else ""
        src.execute("ATTACH DATABASE ? AS copie KEY ?", (str(target), attach_key))
        try:
            src.execute("BEGIN")
            version = schema_version(src)
            expected = _table_counts(src)
            src.execute("SELECT sqlcipher_export('copie')")
            # sqlcipher_export ne recopie pas user_version : la version du schéma est reposée.
            src.execute(f"PRAGMA copie.user_version = {int(version)}")
            src.commit()
        finally:
            if src.in_transaction:
                src.rollback()
            src.execute("DETACH DATABASE copie")
    finally:
        src.close()
    check = connect(target, readonly=True, key=target_key) if target_key else None
    if check is None:
        check = sqlite3.connect(f"{Path(target).resolve().as_uri()}?mode=ro", uri=True)
    try:
        ok = (
            check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            and schema_version(check) == version
            and _table_counts(check) == expected
        )
        if ok and target_key is not None:  # signature (HMAC) de chaque page de la copie
            ok = not check.execute("PRAGMA cipher_integrity_check").fetchall()
    finally:
        check.close()
    if not ok:
        raise ValueError("La copie relue ne correspond pas à la base d'origine.")


@contextmanager
def connection(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Connexion fermée à la sortie du bloc, même sur une erreur : la forme à employer partout.

    `with sqlite3.connect(...) as conn` valide ou annule la transaction mais ne ferme pas : la
    connexion se référence elle-même (cache de requêtes) et n'est libérée qu'au passage du
    ramasse-miettes ; sous Windows, son fichier reste verrouillé jusque-là. Ici, même
    validation ou annulation, puis `close()`. La connexion rendue est ordinaire : une fonction
    qui la reçoit peut ouvrir sa propre transaction (`with conn:`) sans la fermer.
    """
    conn = connect(path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def describe(path: Path | None = None) -> str:
    """Base utilisée et nombre d'opérations, affichés au lancement (D-039).

    Une faute dans PATRIMOINE_DB créerait sinon une base vide sans prévenir. Seul un
    nombre d'opérations est affiché, jamais un montant.
    """
    path = path or db_path()
    if not path.is_file():
        return f"Base utilisée : {path} (absente : elle va être créée vide)"
    if is_encrypted(path) and key_for(path) is None:
        return f"Base utilisée : {path} (chiffrée, ou illisible)"
    try:
        with closing(connect(path, readonly=True)) as conn:
            count = conn.execute("SELECT count(*) FROM operation").fetchone()[0]
    except DatabaseError:  # base sans table operation, ou fichier qui n'en est pas une
        return f"Base utilisée : {path} (illisible ou sans table des opérations)"
    return f"Base utilisée : {path} ({count} opération{'s' if count > 1 else ''})"


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def init_db(path: Path | None = None) -> int:
    """Crée la base depuis schema.sql si elle est vide ; renvoie la version du schéma.

    Ne migre pas : le lanceur l'a fait juste avant, sauvegarde comprise (app.migrate, D-120).
    Une base restée plus ancienne ou plus récente que le code provoque une erreur.

    Base chiffrée encore verrouillée (D-166) : rien à faire ici, elle ne se lit pas sans sa clé.
    Sa version est vérifiée, et sa mise à jour faite, au déverrouillage du profil. Renvoie 0.
    """
    path = path or db_path()
    if is_encrypted(path) and key_for(path) is None:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with connection(path) as conn:
        version = schema_version(conn)
        if version == 0:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            version = schema_version(conn)
    if version != SCHEMA_VERSION:
        raise RuntimeError(
            f"Base {path} en version {version}, le code attend {SCHEMA_VERSION} : "
            "relancer Patrimoine ou `uv run python -m app.migrate` (sauvegarde puis mise à jour)."
        )
    return version


def pending_migrations(version: int) -> list[Path]:
    """Scripts NNN_nom.sql à appliquer pour passer de `version` à SCHEMA_VERSION, dans l'ordre."""
    scripts = sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    return [s for s in scripts if version < int(s.name[:3]) <= SCHEMA_VERSION]


def limit(conn, seconds: float) -> None:
    """Bornes d'une base reçue d'ailleurs (D-184) : `db.Error` si une requête tourne encore après
    `seconds`, ou si une valeur dépasse 10 Mo (SQLite permet d'écrire dans le schéma des calculs
    refaits à chaque ligne)."""
    end = time.monotonic() + seconds
    conn.set_progress_handler(lambda: time.monotonic() > end, 10_000)
    if hasattr(conn, "setlimit"):  # absent de sqlcipher3
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 10_000_000)


def migrate(path: Path | None = None, *, seconds: float | None = None) -> tuple[int, int]:
    """Applique les migrations en attente ; renvoie (ancienne version, nouvelle version).
    `seconds` : durée permise, pour une base reçue d'ailleurs (`limit`).

    Chaque script tourne dans une transaction : une erreur annule tout le script. La sauvegarde
    préalable est faite par app.migrate, pas ici.
    """
    path = path or db_path()
    conn = connect(path)
    try:
        if seconds is not None:
            limit(conn, seconds)
        before = schema_version(conn)
        if before == 0:
            raise RuntimeError(f"Base {path} vide : elle sera créée au lancement de l'app.")
        if before > SCHEMA_VERSION:
            raise RuntimeError(f"Base {path} en version {before}, plus récente que le code.")
        # Clés étrangères coupées pendant les migrations : recréer une table référencée (pour
        # changer une contrainte CHECK) effacerait sinon en cascade les lignes qui la citent.
        # Elles sont vérifiées avant de valider chaque script (procédure conseillée par SQLite).
        conn.execute("PRAGMA foreign_keys = OFF")
        for script in pending_migrations(before):
            conn.executescript(f"BEGIN;\n{script.read_text(encoding='utf-8')}")
            if conn.execute("PRAGMA foreign_key_check").fetchall():
                raise RuntimeError(f"Migration {script.name} : références incohérentes, annulée.")
            conn.commit()
        return before, schema_version(conn)
    except (*Error, RuntimeError):
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def to_db(value: Decimal | None) -> str | None:
    """Decimal -> TEXT. Refuse les float pour ne jamais perdre en précision (D-002)."""
    if value is None:
        return None
    if not isinstance(value, Decimal):
        raise TypeError(f"Decimal attendu, reçu {type(value).__name__}")
    return str(value)


def from_db(value: str | None) -> Decimal | None:
    """TEXT -> Decimal."""
    return None if value is None else Decimal(value)
