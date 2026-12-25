"""Profils : plusieurs personnes sur le même ordinateur, une base SQLite chacune (D-098).

La liste vit dans profils.json (nom affiché, fichier de la base, empreinte du code), dans le
dossier des données hors du code (D-119), noté data/ ci-dessous. Tant
que ce fichier n'existe pas, l'app garde une seule base, data/patrimoine.db, comme avant. Le
premier profil ajouté enregistre cette base comme profil « Principal », sans la déplacer.

Le code d'un profil est facultatif et n'est jamais gardé en clair : seule son empreinte scrypt
(module standard hashlib) est écrite. Il protège de la curiosité dans l'app, pas de la lecture
du fichier .db, qui n'est pas chiffré. Aucun montant ni aucune quantité dans profils.json.

Profil chiffré (D-166) : sa base est chiffrée par SQLCipher avec une clé de données tirée au
hasard. profils.json garde cette clé deux fois, enveloppée : par le mot de passe du profil et par
une clé de secours montrée une seule fois. Sans l'un ou l'autre, la base est illisible, par l'app
comme par n'importe quel outil. La clé n'est en mémoire que tant qu'une session du profil vit.
"""

import base64
import gc
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import unicodedata
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app import base_check, datadir, db, private

# Dossier des données de l'utilisateur, hors du code (D-119) : lu une fois au démarrage.
DATA_DIR, DATA_ORIGIN = datadir.resolve()
REGISTRY_NAME = "profils.json"
PROFILES_SUBDIR = "profils"
LEGACY_FILE = "patrimoine.db"  # relatif à DATA_DIR : la base d'avant les profils
ID_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?")
NAME_MAX = 40
CODE_MIN, CODE_MAX = 4, 64
# scrypt : coût choisi pour ~50 ms par essai, ce qui freine les essais en série sans gêner.
SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
MAX_FAILURES = 5
LOCKOUT = timedelta(minutes=1)
# Noms de fichier déjà pris dans data/ : une sauvegarde est nommée d'après le fichier de la base,
# un profil « Patrimoine » mélangerait sinon ses copies avec celles de la base d'origine.
# « demonstration » (DEMO_ID) : « Recréer » la démo remplace la base de cet identifiant (D-181).
RESERVED_IDS = {
    "patrimoine",
    "demo",
    "demo-grand",
    "demonstration",
    "sauvegardes",
    "corbeille",
}
# Fins de nom des copies de sauvegarde (backup.backup, `label`) : la base « marie-auto » aurait des
# copies au même nom que les copies automatiques de « marie » (D-181).
RESERVED_ENDS = ("-auto", "-avant-suppression", "-avant-migration")
COLORS = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#b07aa1", "#76b7b2", "#edc948"]


class ProfileError(ValueError):
    """Demande impossible (nom vide, code trop court...) : message montré tel quel."""


class LockedOut(ProfileError):
    """Trop d'essais de code ratés : attendre avant de recommencer."""


@dataclass
class Profile:
    id: str
    name: str
    file: str  # chemin relatif à DATA_DIR, jamais saisi par l'utilisateur
    color: str
    created: str
    code: dict | None = None  # {"salt", "hash"} en hexadécimal, ou None
    tutorial_done: bool = False
    demo: bool = False  # profil Démo : données fictives, recréable (étape 4)
    photo: str | None = None  # petite image (data URL JPEG/PNG/WebP), gardée dans profils.json
    # Profil chiffré (D-166) : {"version", "password": enveloppe, "recovery": enveloppe}. Le mot
    # de passe tient alors lieu de code : `code` reste None.
    encryption: dict | None = None

    @property
    def has_code(self) -> bool:
        return self.code is not None or self.encryption is not None

    @property
    def encrypted(self) -> bool:
        return self.encryption is not None

    def public(self) -> dict:
        """Ce que l'API montre : jamais l'empreinte ni le chemin du fichier."""
        return {
            "id": self.id,
            "name": self.name,
            "color": self.color,
            "has_code": self.has_code,
            "tutorial_done": self.tutorial_done,
            "demo": self.demo,
            "photo": self.photo,
            "encrypted": self.encrypted,
        }


_lock = threading.Lock()  # lecture-écriture de profils.json, sessions, essais ratés


def registry_path() -> Path:
    return DATA_DIR / REGISTRY_NAME


def enabled() -> bool:
    """Profils actifs : profils.json existe et PATRIMOINE_DB ne force pas une base unique."""
    return not os.environ.get("PATRIMOINE_DB") and registry_path().is_file()


def load() -> list[Profile]:
    path = registry_path()
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    profiles = [Profile(**item) for item in data.get("profiles", [])]
    for p in profiles:  # fichier modifié à la main : refuser tout chemin hors de data/
        if not ID_PATTERN.fullmatch(p.id) or not _safe_file(p.file):
            raise RuntimeError(f"{path} : profil {p.id!r} invalide, fichier non lu.")
    return profiles


def _safe_file(file: str) -> bool:
    return file == LEGACY_FILE or re.fullmatch(rf"{PROFILES_SUBDIR}/{ID_PATTERN.pattern}\.db", file)


def _save(profiles: list[Profile]) -> None:
    """Écriture atomique (fichier temporaire puis remplacement) : jamais de liste à demi écrite."""
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    body = {"version": 1, "profiles": [asdict(p) for p in profiles]}
    private.create(tmp)
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.chmod(0o600)  # lisible par le seul utilisateur Linux qui lance l'app
    os.replace(tmp, path)


def db_file(profile: Profile) -> Path:
    return DATA_DIR / profile.file


def databases() -> list[Path]:
    """Bases à sauvegarder ou migrer : celle de chaque profil, sinon la base unique."""
    if enabled():
        return [db_file(p) for p in load()]
    return [db.db_path()]


def get(profile_id: str) -> Profile | None:
    return next((p for p in load() if p.id == profile_id), None)


def _clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ProfileError("Nom du profil obligatoire.")
    if len(name) > NAME_MAX:
        raise ProfileError(f"Nom du profil : {NAME_MAX} caractères au plus.")
    return name


def slug(name: str) -> str:
    """Identifiant du fichier tiré du nom : « Élodie M. » -> « elodie-m »."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:32].strip("-")
    return text or "profil"


def _unique_id(base: str, taken: set[str]) -> str:
    """Premier identifiant libre. Ni une fin réservée, ni un nom dont les copies se confondraient
    avec celles d'un identifiant déjà pris : « marie » quand « marie-auto » existe (D-181)."""

    def refused(pid: str) -> bool:
        return (
            pid in taken
            or pid.endswith(RESERVED_ENDS)
            or any(pid + end in taken for end in RESERVED_ENDS)
        )

    candidate, n = base, 2
    while refused(candidate):
        suffix = f"-{n}"
        candidate, n = base[: 32 - len(suffix)].rstrip("-") + suffix, n + 1
    return candidate


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def _base_is_empty(path: Path) -> bool:
    """Base absente ou sans compte, actif ni opération (premier lancement, rien de saisi)."""
    if not path.is_file():
        return True
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as con:
            return not any(
                con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                for table in ("account", "asset", "operation")
            )
    except sqlite3.Error:
        return False  # illisible ou inconnue : ne jamais la prendre pour vide


def create(
    name: str,
    code: str | None = None,
    source: Path | None = None,
    *,
    pid: str | None = None,
    demo: bool = False,
    adopt_empty: bool = False,
    encryption: dict | None = None,
) -> Profile:
    """Ajoute un profil et crée sa base vide, ou y range `source` (base restaurée, déjà
    vérifiée par `check_restored`). Le premier ajout enregistre d'abord la base actuelle
    (data/patrimoine.db) comme profil « Principal », renommable ensuite.

    `adopt_empty` (tutoriel de premier lancement) : si cette base est encore vide, elle devient
    directement le profil demandé, sans « Principal » inutile à côté.

    `encryption` : enveloppes d'une base chiffrée restaurée (D-168), écrites dans la liste en
    même temps que le profil : jamais une base chiffrée sans sa clé."""
    from app import menage  # import ici : menage importe ce module

    name = _clean_name(name)
    # Copies restées d'un profil supprimé : son identifiant ne resert pas, le nouveau profil en
    # deviendrait propriétaire (D-181). Lu avant le verrou : le dossier de copie peut être lent.
    unavailable = RESERVED_IDS | menage.stems_with_copies()
    with _lock:
        # Dossiers de l'app relus sous le verrou : un profil a pu être supprimé entre-temps.
        unavailable |= menage.stems_with_copies(copy_folder=False)
        profiles = load()
        if (
            not profiles
            and adopt_empty
            and source is None
            and _base_is_empty(DATA_DIR / LEGACY_FILE)
        ):
            pid = _unique_id(slug(name), unavailable)
            profile = Profile(
                pid, name, LEGACY_FILE, COLORS[0], _today(), _hash(code) if code else None
            )
            db.init_db(DATA_DIR / LEGACY_FILE)  # sans effet si la base existe déjà
            _save([profile])
            return profile
        # Premier ajout : la base actuelle devient « Principal », sauf si elle est vide et que le
        # profil ajouté est la démo (« Explorer avec la démo » au premier lancement) : la démo
        # reste alors seule, sans profil vide à côté. Une base qui contient des données est
        # toujours gardée.
        if not profiles and not (demo and _base_is_empty(DATA_DIR / LEGACY_FILE)):
            profiles.append(Profile("principal", "Principal", LEGACY_FILE, COLORS[0], _today()))
            db.init_db(DATA_DIR / LEGACY_FILE)  # sans effet si la base existe déjà
        if any(p.name.casefold() == name.casefold() for p in profiles):
            raise ProfileError("Un profil porte déjà ce nom.")
        taken = {p.id for p in profiles}
        if pid in taken:
            raise ProfileError("Ce profil existe déjà.")
        pid = pid or _unique_id(slug(name), taken | unavailable)
        profile = Profile(
            pid,
            name,
            f"{PROFILES_SUBDIR}/{pid}.db",
            COLORS[len(profiles) % len(COLORS)],
            _today(),
            _hash(code) if code else None,
            demo=demo,
            encryption=encryption,
        )
        path = db_file(profile)
        if path.exists():  # reste d'un profil effacé à la main : ne jamais le reprendre
            raise ProfileError("Une base porte déjà ce nom dans le dossier des profils.")
        if source is None:
            db.init_db(path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(source, path)
        path.chmod(0o600)
        profiles.append(profile)
        _save(profiles)
        return profile


def _update(profile_id: str, **changes) -> Profile:
    with _lock:
        profiles = load()
        profile = next((p for p in profiles if p.id == profile_id), None)
        if profile is None:
            raise ProfileError("Profil inconnu.")
        for key, value in changes.items():
            setattr(profile, key, value)
        _save(profiles)
        return profile


def rename(profile_id: str, name: str, code: str | None = None) -> Profile:
    """Renomme un profil. `code` (D-154) : renommer un AUTRE profil que celui ouvert demande son
    code s'il en a un, comme le supprimer ; None = profil ouvert, déjà passé par son code."""
    name = _clean_name(name)
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    if name == profile.name:
        return profile  # rien ne change : pas d'essai de code compté
    others = [p for p in load() if p.id != profile_id]
    if any(p.name.casefold() == name.casefold() for p in others):
        raise ProfileError("Un profil porte déjà ce nom.")
    if code is not None:
        _verify_code(profile, code)
    return _update(profile_id, name=name)


PHOTO_MAX_CHARS = 60_000  # ~45 Ko d'image : une vignette, pas une photo d'appareil
PHOTO_TYPES = {
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/webp": b"RIFF",
}


def set_photo(profile_id: str, photo: str | None) -> Profile:
    """Pose ou retire la photo d'un profil. Vérifiée : type d'image connu, taille bornée, et
    l'en-tête du fichier correspond au type annoncé (le serveur ne fait confiance à rien)."""
    if photo:
        match = re.fullmatch(r"data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/]+={0,2})", photo)
        if not match or len(photo) > PHOTO_MAX_CHARS:
            raise ProfileError("Photo refusée : utilise une petite image JPEG, PNG ou WebP.")
        try:
            raw = base64.b64decode(match.group(2), validate=True)
        except ValueError as err:
            raise ProfileError("Photo illisible.") from err
        if not raw.startswith(PHOTO_TYPES[match.group(1)]):
            raise ProfileError("Photo illisible.")
    return _update(profile_id, photo=photo or None)


def set_tutorial_done(profile_id: str, done: bool = True) -> Profile:
    return _update(profile_id, tutorial_done=done)


# --- Exporter, restaurer, supprimer (D-098, étape 3) -------------------------------------------

RESTORE_MAX_BYTES = 200 * 1024 * 1024
TRASH_SUBDIR = "corbeille"
SQLITE_HEADER = b"SQLite format 3\x00"


def _known_tables() -> set[str]:
    """Tables qu'une base de l'app peut contenir : schéma actuel et anciennes versions."""
    sources = [db.SCHEMA_PATH, *sorted(db.MIGRATIONS_DIR.glob("*.sql"))]
    pattern = re.compile(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)", re.IGNORECASE)
    return {m.lower() for f in sources for m in pattern.findall(f.read_text(encoding="utf-8"))}


def check_restored(path: Path, key: bytes | None = None) -> int:
    """Vérifie qu'un fichier reçu est bien une base de l'app avant de l'accepter, puis la met
    à jour si elle est plus ancienne. Un fichier .db peut contenir du code SQL qui s'exécute
    tout seul (déclencheurs, vues) : il est refusé, comme toute table inconnue. Renvoie la
    version du schéma d'origine.

    `key` : clé de données d'une base chiffrée (D-168), relue alors avec SQLCipher, signature
    de chaque page comprise."""
    if key is None:
        with path.open("rb") as f:
            if f.read(16) != SQLITE_HEADER:
                raise ProfileError("Ce fichier n'est pas une base de l'app (.db).")
    try:
        conn = db.connect(path, readonly=True, key=key.hex() if key else None)
    except db.DatabaseError as err:
        raise ProfileError("Ce fichier n'est pas une base de l'app (.db).") from err
    try:
        conn.execute("PRAGMA trusted_schema = OFF")
        db.limit(conn, RESTORE_SECONDS)
        base_check.check_schema(conn)
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ProfileError("Ce fichier est abîmé : la restauration est refusée.")
        if key is not None and conn.execute("PRAGMA cipher_integrity_check").fetchall():
            raise ProfileError("Ce fichier est abîmé : la restauration est refusée.")
        rows = conn.execute("SELECT type, name FROM sqlite_master").fetchall()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    except base_check.BadContent as err:
        raise ProfileError(f"Restauration refusée : cette base contient {err}.") from err
    except db.DatabaseError as err:
        raise ProfileError("Ce fichier n'est pas une base de l'app (.db).") from err
    finally:
        conn.close()
    if any(kind in ("trigger", "view") for kind, _ in rows):
        raise ProfileError("Ce fichier n'est pas une sauvegarde valide de Patrimoine.")
    known = _known_tables()
    unknown = {n for kind, n in rows if kind == "table" and not n.startswith("sqlite_")} - known
    if unknown:
        raise ProfileError("Ce fichier n'est pas une sauvegarde de Patrimoine.")
    if not 1 <= version <= db.SCHEMA_VERSION:
        raise ProfileError(
            "Cette sauvegarde vient d'une version plus récente de Patrimoine. "
            "Mets l'app à jour d'abord."
        )
    if version < db.SCHEMA_VERSION:
        if key is not None:
            db.remember_key(path, key)  # le temps de la mise à jour : db.migrate ouvre seul
        try:
            db.migrate(path, seconds=RESTORE_SECONDS)
        except (*db.Error, RuntimeError) as err:
            raise ProfileError(
                "Restauration refusée : cette base ancienne ne peut pas être mise à jour."
            ) from err
        finally:
            if key is not None:
                db.forget_key(path)
    # Après la mise à jour seulement : toutes les colonnes existent, sous leur nom actuel (D-184).
    clean = path.with_name(f"{path.stem}-neuve.db")
    try:
        base_check.rebuild(path, clean, key=key.hex() if key else None, seconds=RESTORE_SECONDS)
        os.replace(clean, path)
    except base_check.BadContent as err:
        raise ProfileError(f"Restauration refusée : cette base contient {err}.") from err
    finally:
        clean.unlink(missing_ok=True)
    return version


# Profil chiffré exporté (D-168) : la base seule ne suffirait pas, sa clé est enveloppée dans
# profils.json. Le fichier exporté porte donc ses deux enveloppes, devant la base chiffrée :
# EXPORT_MAGIC, longueur de l'en-tête (4 octets), en-tête JSON, puis la base telle quelle. Rien
# n'y est en clair : sans le mot de passe ou la clé de secours, les enveloppes ne disent rien.
EXPORT_MAGIC = b"Patrimoine profil chiffre v1\n"
EXPORT_SUFFIX = ".patrimoine"
EXPORT_HEADER_MAX = 16 * 1024
RESTORE_SECONDS = 120  # par étape : une vraie base se vérifie en quelques secondes
RESTORE_SLOT = ":restauration"  # compteur d'essais ratés des restaurations (jamais un id)
RESTORE_CANDIDATES_MAX = 12  # enveloppes essayées pour une copie sans les siennes (~0,4 s chacune)


class SecretRequired(ProfileError):
    """Fichier chiffré : il faut le mot de passe, ou la clé de secours et un nouveau mot de
    passe (`need` : "secret" ou "new-password"), pour le restaurer."""

    def __init__(self, message: str, need: str):
        super().__init__(message)
        self.need = need


def pack_export(encryption: dict, base: bytes) -> bytes:
    header = json.dumps({"format": 1, "encryption": encryption}, separators=(",", ":"))
    raw = header.encode("utf-8")
    return EXPORT_MAGIC + len(raw).to_bytes(4, "big") + raw + base


def unpack_export(data: bytes) -> tuple[dict | None, bytes]:
    """(enveloppes, base) d'un export chiffré ; (None, data) pour tout autre fichier."""
    if not data.startswith(EXPORT_MAGIC):
        return None, data
    start = len(EXPORT_MAGIC) + 4
    size = int.from_bytes(data[len(EXPORT_MAGIC) : start], "big")
    if size > EXPORT_HEADER_MAX or len(data) < start + size:
        raise ProfileError("Ce fichier chiffré est incomplet ou abîmé.")
    try:
        header = json.loads(data[start : start + size].decode("utf-8"))
        encryption = header["encryption"]
        if header.get("format") != 1 or not isinstance(encryption, dict):
            raise ValueError
        for part in ("password", "recovery"):
            if clean_envelope(encryption.get(part)) is None:
                raise ValueError
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as err:
        raise ProfileError("Ce fichier chiffré est incomplet ou abîmé.") from err
    return encryption, data[start + size :]


def _known_encryptions() -> list[dict]:
    """Enveloppes connues sur cet ordinateur, pour restaurer une copie chiffrée qui n'a pas les
    siennes (sauvegarde d'un profil, D-168) : liste des profils, puis ses copies quotidiennes
    (sauvegardes/profils-auto-*.json), qui gardent celles d'avant une nouvelle clé de secours.
    Sans doublon, les plus récentes d'abord."""
    from app import backup  # import ici : backup importe ce module

    sources = [registry_path()]
    folder = backup.backup_dir()
    if folder.is_dir():
        sources += sorted(folder.glob(f"{backup.REGISTRY_STEM}-{backup.AUTO}-*.json"), reverse=True)
    found: list[dict] = []
    for source in sources:
        try:
            items = json.loads(source.read_text(encoding="utf-8")).get("profiles", [])
        except (OSError, ValueError, AttributeError):
            continue
        for item in items if isinstance(items, list) else []:
            enc = item.get("encryption") if isinstance(item, dict) else None
            if isinstance(enc, dict) and enc not in found:
                found.append(enc)
    return found


def _recovery_replaced(encryption: dict) -> bool:
    """Clé de secours qu'un profil de cet ordinateur a eue et n'a plus (D-184) : elle a été
    refaite, peut-être parce que quelqu'un l'avait vue. Un export d'avant la porte encore."""
    old = clean_envelope(encryption.get("recovery"))
    if old is None or any(
        old == clean_envelope(p.encryption["recovery"]) for p in load() if p.encrypted
    ):
        return False
    return any(old == clean_envelope(known.get("recovery")) for known in _known_encryptions())


def _opens(path: Path, key: bytes) -> bool:
    try:
        with closing(db.connect(path, readonly=True, key=key.hex())) as conn:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return True
    except db.DatabaseError:
        return False


def _restore_key(
    path: Path, candidates: list[dict], secret: str, new_password: str
) -> tuple[bytes, dict, str]:
    """Clé de données d'une copie chiffrée, enveloppes qui l'ont ouverte, et mot de passe du
    profil restauré : celui tapé, ou, avec la clé de secours (mot de passe oublié), le nouveau.
    Un texte est toujours essayé comme mot de passe, même s'il a la forme d'une clé de secours.
    Essais ratés comptés comme pour ouvrir un profil : cinq de suite ferment la restauration une
    minute."""
    if not db.cipher_available():
        raise ProfileError("Le module de chiffrement (SQLCipher) ne se charge pas ici.")
    if not secret:
        raise SecretRequired(
            "Fichier chiffré : tape le mot de passe du profil exporté, ou sa clé de secours.",
            "secret",
        )
    _attempt(RESTORE_SLOT)
    for encryption in candidates:
        key = _unwrap(encryption.get("password"), _secret(secret))
        if key is not None and _opens(path, key):
            _succeeded(RESTORE_SLOT)
            return key, encryption, secret
    if (recovery := _recovery_secret(secret)) is not None:
        for encryption in candidates:
            key = _unwrap(encryption.get("recovery"), recovery)
            if key is not None and _opens(path, key):
                _succeeded(RESTORE_SLOT)
                if not new_password:
                    raise SecretRequired(
                        "Avec la clé de secours, choisis aussi un nouveau mot de passe.",
                        "new-password",
                    )
                _check_password(new_password)
                return key, encryption, new_password
    raise ProfileError("Mot de passe ou clé de secours incorrect pour ce fichier.")


def restore(
    name: str, data: bytes, secret: str = "", new_password: str = ""
) -> tuple[Profile, str | None]:
    """Nouveau profil à partir d'une base exportée : jamais par-dessus un profil existant.
    Renvoie (profil, nouvelle clé de secours ou None).

    Base en clair : comme avant (D-098). Export chiffré (D-168) : ses enveloppes et le mot de
    passe, ou la clé de secours et un nouveau mot de passe. Copie chiffrée sans enveloppes
    (sauvegarde d'un profil chiffré) : les enveloppes connues sur cet ordinateur sont essayées.
    Le profil restauré reste chiffré. Si les enveloppes qui l'ouvrent ne sont plus celles d'un
    profil (clé de secours refaite depuis, peut-être parce qu'elle avait fuité), la copie est
    rechiffrée avec une nouvelle clé de données et une nouvelle clé de secours, rendue ici. Un
    export l'est aussi quand cet ordinateur sait que sa clé de secours a été refaite (D-184) ;
    sinon, il garde la clé notée ce jour-là, et la page le dit."""
    if len(data) > RESTORE_MAX_BYTES:
        raise ProfileError("Fichier trop gros pour une base de l'app.")
    encryption, base = unpack_export(data)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(8)
    tmp = DATA_DIR / f".restauration-{token}.db"
    fresh = DATA_DIR / f".restauration-{token}-cle.db"
    try:
        private.create(tmp)
        tmp.write_bytes(base)
        tmp.chmod(0o600)
        if encryption is None and not db.is_encrypted(tmp):
            check_restored(tmp)
            return create(name, source=tmp), None
        candidates = (
            [encryption]
            if encryption is not None
            else _known_encryptions()[:RESTORE_CANDIDATES_MAX]
        )
        if not candidates:
            raise ProfileError(
                "Ce fichier n'est pas une base de l'app, ou une copie chiffrée dont la clé "
                "n'est pas sur cet ordinateur : restaure plutôt un profil exporté par l'app."
            )
        key, found, password = _restore_key(tmp, candidates, secret, new_password)
        check_restored(tmp, key=key)
        current = [p.encryption for p in load() if p.encryption]
        if (encryption is None and found not in current) or _recovery_replaced(found):
            data_key = secrets.token_bytes(DATA_KEY_BYTES)
            recovery = secrets.token_bytes(RECOVERY_BYTES)
            db.convert(tmp, fresh, source_key=key.hex(), target_key=data_key.hex())
            fresh.chmod(0o600)
            envelopes = _envelopes(data_key, password, recovery)
            return create(name, source=fresh, encryption=envelopes), format_recovery_key(recovery)
        envelopes = {
            "version": ENCRYPTION_VERSION,
            "cipher": f"sqlcipher{db.CIPHER_COMPATIBILITY}",
            "password": _wrap(key, _secret(password), PASSWORD_SCRYPT)
            if password != secret
            else clean_envelope(found["password"]),
            "recovery": clean_envelope(found.get("recovery")),
        }
        if envelopes["recovery"] is None:
            raise ProfileError("Ce fichier chiffré est incomplet ou abîmé.")
        return create(name, source=tmp, encryption=envelopes), None
    except (ValueError, OSError, *db.Error) as err:
        if isinstance(err, ProfileError):
            raise
        raise ProfileError(f"Restauration impossible : {type(err).__name__}.") from err
    finally:
        tmp.unlink(missing_ok=True)
        fresh.unlink(missing_ok=True)


def export(profile_id: str) -> tuple[bytes, bool]:
    """Copie cohérente de la base d'un profil (API de sauvegarde de SQLite), en mémoire.
    Renvoie (contenu, chiffré). Profil chiffré (D-166, D-168) : la copie l'est avec la même clé
    et porte ses deux enveloppes ; elle ne sort jamais en clair."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    key = db.key_for(db_file(profile))
    if profile.encrypted and key is None:
        raise ProfileError("Profil chiffré verrouillé : ouvre-le avant d'exporter.")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DATA_DIR / f".export-{secrets.token_hex(8)}.db"
    src, dst = db.connect(db_file(profile), key=key), db.connect(tmp, key=key)
    try:
        src.backup(dst)
        dst.close()
        data = tmp.read_bytes()
    finally:
        dst.close()
        src.close()
        tmp.unlink(missing_ok=True)
    if key is None:
        return data, False
    if (now := get(profile_id)) is None or now.encryption != profile.encryption:
        raise ProfileError("Le profil a changé pendant l'export : recommence.")  # autre onglet
    return pack_export(profile.encryption, data), True


def delete(profile_id: str, confirm: str, code: str = "") -> Path:
    """Retire un profil de la liste : sauvegarde, puis sa base part dans data/corbeille/ (rien
    n'est effacé). Il faut retaper son nom, et son code s'il en a un. Le dernier profil reste.
    Renvoie le chemin de la base dans la corbeille."""
    from app import backup  # import ici : backup importe db, comme ce module

    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    if " ".join(confirm.split()).casefold() != profile.name.casefold():
        raise ProfileError("Retape exactement le nom du profil pour confirmer.")
    _verify_code(profile, code)
    with _lock:
        profiles = load()
        if len(profiles) < 2:
            raise ProfileError("Impossible de supprimer le seul profil.")
        source = db_file(profile)
        trash = DATA_DIR / TRASH_SUBDIR
        trash.mkdir(parents=True, exist_ok=True)
        target = trash / f"{profile.id}-{datetime.now():%Y-%m-%d-%H%M%S}.db"
        if source.is_file():
            backup.backup(source, DATA_DIR / "sauvegardes", label="avant-suppression")
            release_connections()
            shutil.move(source, target)
            target.chmod(0o600)
        _save([p for p in profiles if p.id != profile_id])
        for token in [t for t, sess in _sessions.items() if sess.profile_id == profile_id]:
            del _sessions[token]
        _unlocked.pop(profile_id, None)
        db.forget_key(source)
        return target


def release_connections() -> None:
    """Ferme les connexions SQLite que plus rien n'utilise, avant de remplacer ou déplacer la
    base d'un profil. Une connexion de CPython se référence elle-même (son cache de requêtes) :
    sans `close()`, elle ne se ferme qu'au passage du ramasse-miettes. Sous Windows, un fichier
    encore ouvert ne peut être ni remplacé ni déplacé (« Recréer » la démo, supprimer un profil
    juste après l'avoir utilisé)."""
    gc.collect()


# --- Profil Démo (D-098, étape 4) --------------------------------------------------------------

DEMO_ID = "demonstration"
DEMO_NAME = "Démo"


def create_demo() -> Profile:
    """Profil Démo rempli des données fictives de app.demo, pour découvrir l'app sans rien saisir.
    S'il existe déjà, sa base est remplacée par une base neuve (« Recréer ») : tout y est fictif.
    Le profil remplacé est reconnu à sa marque `demo`, jamais à son seul identifiant : un vrai
    profil nommé « Démonstration » avant D-181 porte le même."""
    from app import demo, menage  # import ici : ils importent db, repository ou ce module

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DATA_DIR / f".demo-{secrets.token_hex(8)}.db"
    try:
        db.init_db(tmp)
        with db.connection(tmp) as conn:
            demo.fill_demo(conn)
        everyone = load()
        existing = next((p for p in everyone if p.demo), None)
        if existing is not None:
            os.replace(tmp, db_file(existing))
            db_file(existing).chmod(0o600)
            return existing
        pid = _unique_id(DEMO_ID, {p.id for p in everyone} | menage.stems_with_copies())
        return create(DEMO_NAME, source=tmp, pid=pid, demo=True)
    finally:
        tmp.unlink(missing_ok=True)


# --- Code ---------------------------------------------------------------------------------


def _check_code(code: str) -> None:
    if not CODE_MIN <= len(code) <= CODE_MAX:
        raise ProfileError(f"Code : de {CODE_MIN} à {CODE_MAX} caractères.")


def _hash(code: str, salt: bytes | None = None) -> dict:
    _check_code(code)
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(code.encode("utf-8"), salt=salt, **SCRYPT)
    return {"salt": salt.hex(), "hash": digest.hex()}


def _matches(profile: Profile, code: str) -> bool:
    if profile.code is None:
        return True
    expected = bytes.fromhex(profile.code["hash"])
    salt = bytes.fromhex(profile.code["salt"])
    digest = hashlib.scrypt(code.encode("utf-8"), salt=salt, **SCRYPT)
    return hmac.compare_digest(digest, expected)  # même durée quel que soit l'écart


def set_code(
    profile_id: str, new_code: str | None, current_code: str = "", keep: str | None = None
) -> Profile:
    """Pose, change ou retire le code d'un profil ; l'ancien code est demandé s'il y en a un.
    Les autres sessions du profil sont fermées, sauf `keep`, celle qui fait la demande (D-180)."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    if profile.demo and new_code:
        raise ProfileError("Le profil Démo n'a pas de code : ses données sont fictives.")
    if profile.encrypted:
        # Profil chiffré (D-166) : seule l'enveloppe du mot de passe est refaite, la base ne
        # change pas. Pas de profil chiffré sans mot de passe : « Ne plus chiffrer » d'abord.
        if not new_code:
            raise ProfileError("Un profil chiffré garde un mot de passe : déchiffre-le d'abord.")
        # La clé de la base reste la même : l'ancien mot de passe ouvre encore les copies de
        # profils.json déjà sauvegardées. Une nouvelle clé de secours rechiffre la base.
        _check_password(new_code)
        key = _verify_code(profile, current_code, "Mot de passe actuel incorrect.")
        envelope = _wrap(key, _secret(new_code), PASSWORD_SCRYPT)
        changed = _commit_encryption(profile, {**profile.encryption, "password": envelope})
    else:
        _verify_code(profile, current_code, "Code actuel incorrect.")
        changed = _update(profile_id, code=_hash(new_code) if new_code else None)
    _close_other_sessions(profile_id, keep)
    return changed


def remove_code(profile_id: str) -> Profile:
    """Code oublié : retiré depuis le terminal seulement (`uv run python -m app.profiles`).
    Impossible pour un profil chiffré (D-166) : sans le mot de passe ni la clé de secours, la
    clé de la base est perdue ; avec la clé de secours, l'écran du profil en choisit un autre."""
    profile = get(profile_id)
    if profile is not None and profile.encrypted:
        raise ProfileError(
            "Profil chiffré : son mot de passe ne se retire pas. Mot de passe oublié : ouvre le "
            "profil avec sa clé de secours pour en choisir un nouveau."
        )
    return _update(profile_id, code=None)


# --- Sessions -----------------------------------------------------------------------------
# Le cookie ne contient pas le nom du profil (on pourrait le changer à la main et passer
# l'écran du code) mais un jeton tiré au hasard, connu du seul serveur, en mémoire : il
# disparaît quand l'app s'arrête.


@dataclass
class _Session:
    profile_id: str
    last_seen: datetime


@dataclass
class _Failures:
    count: int = 0
    until: datetime | None = None


_sessions: dict[str, _Session] = {}
_failures: dict[str, _Failures] = {}


def _verify_code(
    profile: Profile, code: str, message: str | None = None, *, recovery: bool = False
) -> bytes | None:
    """Vérifie le code d'un profil en comptant les essais ratés : cinq de suite ferment toutes
    les portes une minute (ouvrir, renommer depuis un autre profil, supprimer, changer le code).
    Avant D-138, seule l'ouverture comptait : la suppression laissait essayer des codes sans
    limite. Sans code : rien à faire.

    Profil chiffré (D-166) : le mot de passe (ou la clé de secours, `recovery`) est bon s'il
    ouvre son enveloppe ; la clé de données ainsi retrouvée est renvoyée. Sinon None."""
    if not profile.has_code:
        return None
    _attempt(profile.id)
    key = None
    if profile.encrypted:
        envelope = profile.encryption["recovery" if recovery else "password"]
        secret = _recovery_secret(code) if recovery else _secret(code)
        key = _unwrap(envelope, secret) if secret is not None else None
        ok = key is not None
    else:
        ok = _matches(profile, code)
    if ok:
        _succeeded(profile.id)
        return key
    raise ProfileError(
        message or ("Mot de passe incorrect." if profile.encrypted else "Code incorrect.")
    )


def check_code(profile_id: str, code: str) -> None:
    """Code ou mot de passe redemandé avant une action sur tout l'ordinateur (ménage des
    copies, D-168) ; essais ratés comptés comme pour ouvrir le profil. Sans code : rien."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    _verify_code(profile, code, "Code ou mot de passe incorrect.")


def _attempt(slot: str) -> None:
    """Compte un essai de code ou de mot de passe (`slot` : id du profil, ou RESTORE_SLOT) :
    cinq de suite sans succès ferment la porte une minute. L'essai est compté avant la
    comparaison, qui est lente exprès (scrypt) : des essais lancés en même temps passaient tous
    avant que le premier échec soit compté."""
    now = _now()
    with _lock:
        fails = _failures.setdefault(slot, _Failures())
        if fails.until and now < fails.until:
            seconds = int((fails.until - now).total_seconds()) + 1
            raise LockedOut(f"Trop d'essais. Réessaie dans {seconds} secondes.")
        fails.count += 1
        if fails.count >= MAX_FAILURES:
            fails.count, fails.until = 0, now + LOCKOUT


def _succeeded(slot: str) -> None:
    with _lock:
        _failures.pop(slot, None)  # bon code : compteur et délai effacés


def idle_limit() -> timedelta:
    """Verrouillage après ce temps sans activité : .env, sinon carte Réglages (D-130)."""
    from app import settings  # import ici : settings importe ce module

    return timedelta(minutes=settings.number("profile_lock_minutes"))


def _now() -> datetime:
    return datetime.now(UTC)


def open_session(profile_id: str, code: str = "") -> str:
    """Vérifie le code (s'il y en a un) et renvoie un nouveau jeton de session.

    Profil chiffré (D-166) : le mot de passe déverrouille la clé de la base, gardée en mémoire
    tant qu'une session du profil vit ; la base est mise à jour ici si elle est en retard."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    key = _verify_code(profile, code)
    if profile.encrypted and key is None and db.key_for(db_file(profile)) is None:
        raise ProfileError("Profil chiffré : mot de passe nécessaire.")
    return _start_session(profile, key)


def _check_unchanged(profile: Profile) -> None:
    """Sous `_lock` : code ou enveloppes changés depuis la lecture de `profile`, pendant la
    vérification de l'ancien secret (scrypt, lent) : ni session, ni clé en mémoire (D-180)."""
    current = get(profile.id)
    if current is None or (current.code, current.encryption) != (profile.code, profile.encryption):
        raise ProfileError("Le profil a changé entre-temps : recommence.")


def _start_session(profile: Profile, key: bytes | None) -> str:
    # La session existe avant le déverrouillage : le balayage (D-166) ne voit jamais un profil
    # déverrouillé sans session pendant sa mise à jour, et n'oublie pas sa clé en route.
    token = secrets.token_urlsafe(32)
    with _lock:
        _check_unchanged(profile)
        _failures.pop(profile.id, None)
        _sessions[token] = _Session(profile.id, _now())
    if key is not None:
        try:
            _unlock(profile, key)
        except BaseException:
            close_session(token)
            raise
    return token


def session_profile(token: str | None, touch: bool = True) -> Profile | None:
    """Profil d'un jeton encore valide. None si absent, inconnu, expiré. `touch` prolonge la
    session : faux pour les appels que la page lance seule sans que personne n'y touche
    (état du serveur chaque minute, cours actualisés), qui la gardaient ouverte sans fin (D-161)."""
    _sweep()
    if not token:
        return None
    now = _now()
    with _lock:
        session = _sessions.get(token)
        if session is None:
            return None
        if now - session.last_seen > idle_limit():
            del _sessions[token]
            return None
        if touch:
            session.last_seen = now
    profile = get(session.profile_id)
    if profile is None:  # profil retiré de la liste pendant la session
        close_session(token)
    return profile


def close_session(token: str | None) -> None:
    with _lock:
        _sessions.pop(token or "", None)
    _sweep()  # dernière session d'un profil chiffré : sa clé est oubliée tout de suite


def _close_other_sessions(profile_id: str, keep: str | None) -> None:
    """Protection d'un profil changée (code, mot de passe, chiffrement, clé de secours) : ses
    sessions ouvertes avant sont fermées, sauf `keep` (D-180). On change souvent un code parce
    que quelqu'un le connaît : cette personne ne doit pas garder le profil ouvert."""
    with _lock:
        others = [t for t, s in _sessions.items() if s.profile_id == profile_id and t != keep]
        for token in others:
            del _sessions[token]


def reset_sessions() -> None:
    """Pour les tests : oublie sessions, essais ratés et clés des profils chiffrés."""
    with _lock:
        _sessions.clear()
        _failures.clear()
        paths = list(_unlocked.values())
        _unlocked.clear()
    for path in paths:
        db.forget_key(path)


# --- Chiffrement (D-166) -----------------------------------------------------------------------
# Schéma des coffres (BitLocker, LUKS) : une clé de données tirée au hasard chiffre la base et ne
# change jamais ; elle est rangée deux fois dans profils.json, « enveloppée » par le mot de passe
# et par la clé de secours. Changer de mot de passe refait une enveloppe, pas la base.
#
# Enveloppe, avec la seule bibliothèque standard : scrypt tire 64 octets du secret et d'un sel
# neuf ; les 32 premiers masquent la clé (OU exclusif), les 32 suivants signent le résultat
# (HMAC-SHA256). Un sel neuf à chaque enveloppe : un masque ne sert jamais deux fois, ce qui rend
# le OU exclusif aussi sûr qu'un chiffrement. La signature dit si le secret est le bon.

PASSWORD_MIN = 12  # un profil chiffré se vole avec son fichier : essais hors de l'app, sans limite
PASSWORD_MAX = 64  # = ProfileCode de app/schemas.py
DATA_KEY_BYTES = 32  # AES-256
RECOVERY_BYTES = 20  # 160 bits tirés au hasard : 32 caractères à taper
ENCRYPTION_VERSION = 1
# Mot de passe : réglage conseillé par l'OWASP pour scrypt (N=2^17, r=8, p=1), environ 0,4 s et
# 128 Mo par essai. Payé une fois au déverrouillage, jamais à chaque requête.
PASSWORD_SCRYPT = {"n": 2**17, "r": 8, "p": 1}
# Clé de secours : 160 bits de hasard, rien à deviner ; la lenteur n'y ajouterait rien.
RECOVERY_SCRYPT = {"n": 2**14, "r": 8, "p": 1}
SCRYPT_MAXMEM = 2**28  # 256 Mo : la mémoire de N=2^17 dépasse la limite par défaut (32 Mo)
WRAP_LABEL = b"patrimoine/cle-de-donnees/v1"
B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
SWEEP_SECONDS = 30

# Profils déverrouillés : id -> fichier de la base (sa clé est dans le registre de app.db).
_unlocked: dict[str, Path] = {}
_sweeper: threading.Thread | None = None


def _check_password(password: str) -> None:
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise ProfileError(
            f"Mot de passe d'un profil chiffré : de {PASSWORD_MIN} à {PASSWORD_MAX} caractères "
            "(une phrase de quatre mots convient)."
        )


def _secret(password: str) -> bytes:
    """Forme unique (NFC) d'un mot de passe : un « é » tapé sous Mac ou sous Windows peut
    arriver décomposé ou non ; sans cette étape, le même mot de passe serait refusé."""
    return unicodedata.normalize("NFC", password).encode("utf-8")


def format_recovery_key(raw: bytes) -> str:
    """Clé de secours lisible : base32 (lettres et chiffres 2 à 7), groupes de quatre."""
    bits = int.from_bytes(raw, "big")
    chars = [B32[(bits >> (5 * i)) & 31] for i in reversed(range(len(raw) * 8 // 5))]
    return "-".join("".join(chars[i : i + 4]) for i in range(0, len(chars), 4))


def _recovery_secret(text: str) -> bytes | None:
    """Clé de secours tapée -> octets ; tirets, espaces et minuscules acceptés, 0 et 1 lus O et I
    (absents de l'alphabet, souvent tapés à leur place). None si ce n'est pas une clé."""
    clean = "".join(text.split()).replace("-", "").upper().replace("0", "O").replace("1", "I")
    if len(clean) != RECOVERY_BYTES * 8 // 5 or any(c not in B32 for c in clean):
        return None
    bits = 0
    for c in clean:
        bits = (bits << 5) | B32.index(c)
    return bits.to_bytes(RECOVERY_BYTES, "big")


def _stream(secret: bytes, salt: bytes, params: dict) -> tuple[bytes, bytes]:
    out = hashlib.scrypt(secret, salt=salt, dklen=64, maxmem=SCRYPT_MAXMEM, **params)
    return out[:32], out[32:]


def _wrap(data_key: bytes, secret: bytes, params: dict) -> dict:
    salt = secrets.token_bytes(16)
    mask, mac_key = _stream(secret, salt, params)
    wrapped = bytes(a ^ b for a, b in zip(data_key, mask, strict=True))
    tag = hmac.new(mac_key, WRAP_LABEL + wrapped, hashlib.sha256).digest()
    return {"kdf": "scrypt", **params, "salt": salt.hex(), "key": wrapped.hex(), "tag": tag.hex()}


def clean_envelope(envelope) -> dict | None:
    """Enveloppe réduite à ses seuls champs, réglages bornés ; None si elle est mal formée.
    Un fichier modifié à la main ne fait pas tourner scrypt avec un coût démesuré, et un
    fichier restauré n'ajoute rien d'autre à la liste des profils (D-168)."""
    try:
        params = {k: int(envelope[k]) for k in ("n", "r", "p")}
        salt, wrapped, tag = (bytes.fromhex(envelope[k]) for k in ("salt", "key", "tag"))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if (
        envelope.get("kdf") != "scrypt"
        or params["n"] not in (2**14, 2**15, 2**16, 2**17, 2**18)
        or not 1 <= params["r"] <= 16
        or params["p"] != 1
        or 128 * params["r"] * params["n"] > SCRYPT_MAXMEM // 2  # mémoire demandée par scrypt
        or len(wrapped) != DATA_KEY_BYTES
        or len(salt) != 16
        or len(tag) != 32
    ):
        return None
    return {"kdf": "scrypt", **params, "salt": salt.hex(), "key": wrapped.hex(), "tag": tag.hex()}


def _unwrap(envelope: dict, secret: bytes) -> bytes | None:
    """Clé de données si `secret` ouvre l'enveloppe, sinon None. Réglages bornés : un fichier
    modifié à la main ne fait pas tourner scrypt avec un coût démesuré."""
    if (clean := clean_envelope(envelope)) is None:
        return None
    params = {k: clean[k] for k in ("n", "r", "p")}
    salt, wrapped, tag = (bytes.fromhex(clean[k]) for k in ("salt", "key", "tag"))
    try:
        mask, mac_key = _stream(secret, salt, params)
    except (ValueError, MemoryError):
        return None
    expected = hmac.new(mac_key, WRAP_LABEL + wrapped, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        return None
    return bytes(a ^ b for a, b in zip(wrapped, mask, strict=True))


def _envelopes(data_key: bytes, password: str, recovery: bytes) -> dict:
    return {
        "version": ENCRYPTION_VERSION,
        "cipher": f"sqlcipher{db.CIPHER_COMPATIBILITY}",
        "password": _wrap(data_key, _secret(password), PASSWORD_SCRYPT),
        "recovery": _wrap(data_key, recovery, RECOVERY_SCRYPT),
    }


def _unlock(profile: Profile, key: bytes) -> None:
    """Clé en mémoire, puis base mise à jour si elle est en retard (sauvegarde chiffrée et
    relue avant, comme au lancement, D-120) : un profil verrouillé n'a pas pu l'être au lancement.
    Une base illisible avec cette clé, ou une mise à jour ratée : la clé est oubliée."""
    from app import migrate  # import ici : migrate importe ce module

    path = db_file(profile)
    with _lock:
        _check_unchanged(profile)  # sinon l'ancienne clé remplacerait celle qui vient d'être tirée
        first = profile.id not in _unlocked
        db.remember_key(path, key)
        _unlocked[profile.id] = path
    _start_sweeper()
    if not first:
        return
    try:
        migrate.upgrade([path])
        db.init_db(path)
    except (migrate.UpgradeError, RuntimeError, *db.Error) as err:
        with _lock:
            _unlocked.pop(profile.id, None)
            db.forget_key(path)
        raise ProfileError(f"Profil chiffré impossible à ouvrir : {err}") from err


def _sweep() -> None:
    """Oublie les sessions expirées, puis la clé de chaque profil chiffré qui n'a plus aucune
    session : verrouillage (bouton ou inactivité, D-161) = clé effacée de la mémoire de l'app."""
    if not _unlocked:
        return
    limit, now = idle_limit(), _now()
    with _lock:
        for token in [t for t, s in _sessions.items() if now - s.last_seen > limit]:
            del _sessions[token]
        alive = {s.profile_id for s in _sessions.values()}
        # Sous le verrou : un déverrouillage du même profil ne peut pas se glisser entre les deux.
        for pid in [pid for pid in _unlocked if pid not in alive]:
            db.forget_key(_unlocked.pop(pid))


def _sweep_forever() -> None:
    while True:
        time.sleep(SWEEP_SECONDS)
        try:
            _sweep()
        except Exception:  # noqa: BLE001 - le balayage ne doit jamais s'arrêter
            pass


def _start_sweeper() -> None:
    """Balayage toutes les 30 s : la clé part même si plus aucune page n'appelle le serveur."""
    global _sweeper
    with _lock:
        if _sweeper is None:
            _sweeper = threading.Thread(target=_sweep_forever, name="verrou-profils", daemon=True)
            _sweeper.start()


def _replace_base(profile: Profile, convert, *, key_after: bytes | None, **changes) -> Profile:
    """Remplace la base d'un profil par sa version convertie (chiffrée ou en clair) et enregistre
    `changes` dans profils.json, les deux ensemble ou aucun.

    La copie est faite et relue à côté (app.db.convert). Ensuite seulement, l'original est mis de
    côté, la copie prend sa place et la liste des profils est écrite ; si cette écriture échoue,
    l'original revient. Une base chiffrée sans ses enveloppes serait perdue pour de bon. Une
    écriture arrivée pendant la copie (date ou taille du fichier changée) annule tout."""
    path = db_file(profile)
    token = secrets.token_hex(8)
    # Id du profil dans le nom (D-168) : le ménage ne propose une version mise de côté qu'à son
    # profil, une fois sa base en service prouvée bonne.
    tmp = path.with_name(f".conversion-{profile.id}-{token}.db")
    aside = path.with_name(f".avant-conversion-{profile.id}-{token}.db")
    release_connections()
    before = path.stat()
    try:
        convert(path, tmp)
        tmp.chmod(0o600)
        with _lock:
            after = path.stat()
            if (after.st_mtime_ns, after.st_size) != (before.st_mtime_ns, before.st_size):
                raise ProfileError("La base a changé pendant l'opération : recommence.")
            release_connections()  # Windows : un fichier encore ouvert ne se remplace pas
            os.replace(path, aside)
            try:
                os.replace(tmp, path)
                profiles = load()
                target = next((p for p in profiles if p.id == profile.id), None)
                if target is None or target.encryption != profile.encryption:
                    raise ProfileError("Le profil a changé entre-temps : recommence.")
                for key, value in changes.items():
                    setattr(target, key, value)
                _save(profiles)
            except BaseException as err:
                try:
                    os.replace(aside, path)
                except OSError as lost:
                    raise ProfileError(
                        f"Opération ratée ({err}) et base d'origine non remise en place : elle "
                        f"est gardée à côté, sous le nom {aside.name}. Ne supprime rien."
                    ) from lost
                raise
            if key_after is not None:
                db.remember_key(path, key_after)
                _unlocked[profile.id] = path
            else:
                db.forget_key(path)
                _unlocked.pop(profile.id, None)
    except (ValueError, OSError, *db.Error) as err:
        if isinstance(err, ProfileError) and "non remise en place" in str(err):
            raise
        raise ProfileError(f"Opération annulée, la base n'a pas changé : {err}") from err
    finally:
        tmp.unlink(missing_ok=True)
    # Ancienne version mise de côté, effacée seulement maintenant ; sous Windows une connexion
    # encore ouverte peut l'empêcher : elle reste alors sous ce nom caché, sans rien défaire.
    for _ in range(2):
        try:
            aside.unlink()
            break
        except OSError:
            release_connections()
    return target


def _encryptable(profile: Profile) -> None:
    if profile.demo:
        raise ProfileError("Le profil Démo n'est jamais chiffré : ses données sont fictives.")
    if profile.encrypted:
        raise ProfileError("Ce profil est déjà chiffré.")
    if os.environ.get("PATRIMOINE_DB"):
        raise ProfileError("Chiffrement impossible : une base unique est imposée (PATRIMOINE_DB).")
    if not db.cipher_available():
        raise ProfileError("Le module de chiffrement (SQLCipher) ne se charge pas ici.")


def encrypt(profile_id: str, password: str, current_code: str = "", keep: str | None = None) -> str:
    """« Chiffrer ce profil » : sa base passe en SQLCipher, le mot de passe remplace le code.
    `current_code` : code actuel du profil s'il en a un. Renvoie la clé de secours, à montrer
    une seule fois : elle n'est gardée nulle part en clair."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    _encryptable(profile)
    _check_password(password)
    _verify_code(profile, current_code, "Code actuel incorrect.")
    data_key = secrets.token_bytes(DATA_KEY_BYTES)
    recovery = secrets.token_bytes(RECOVERY_BYTES)
    envelopes = _envelopes(data_key, password, recovery)  # avant la conversion : ~0,4 s
    _replace_base(
        profile,
        lambda src, dst: db.convert(src, dst, source_key=None, target_key=data_key.hex()),
        key_after=data_key,
        encryption=envelopes,
        code=None,
    )
    _close_other_sessions(profile_id, keep)
    _start_sweeper()
    return format_recovery_key(recovery)


def decrypt(profile_id: str, password: str, keep: str | None = None) -> Profile:
    """« Ne plus chiffrer » : la base repasse en clair ; le mot de passe reste comme code du
    profil (même protection dans l'app, plus aucune hors de l'app)."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    if not profile.encrypted:
        raise ProfileError("Ce profil n'est pas chiffré.")
    key = _verify_code(profile, password, "Mot de passe incorrect.")
    code = _hash(password)
    changed = _replace_base(
        profile,
        lambda src, dst: db.convert(src, dst, source_key=key.hex(), target_key=None),
        key_after=None,
        encryption=None,
        code=code,
    )
    _close_other_sessions(profile_id, keep)
    return changed


def recover(profile_id: str, recovery_key: str, new_password: str) -> str:
    """Mot de passe oublié : la clé de secours ouvre le profil et un nouveau mot de passe est
    choisi. La clé de secours reste la même. Les sessions déjà ouvertes sont fermées (D-180).
    Renvoie un jeton de session."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    if not profile.encrypted:
        raise ProfileError("Ce profil n'est pas chiffré : il n'a pas de clé de secours.")
    _check_password(new_password)
    key = _verify_code(profile, recovery_key, "Clé de secours incorrecte.", recovery=True)
    envelope = _wrap(key, _secret(new_password), PASSWORD_SCRYPT)
    profile = _commit_encryption(profile, {**profile.encryption, "password": envelope})
    _close_other_sessions(profile_id, keep=None)
    return _start_session(profile, key)


def _commit_encryption(profile: Profile, encryption: dict) -> Profile:
    """Écrit de nouvelles enveloppes, seulement si celles lues avant le calcul (scrypt, ~0,4 s)
    n'ont pas changé entre-temps : un « Ne plus chiffrer » ou un autre changement lancé depuis un
    autre onglet n'est jamais écrasé."""
    with _lock:
        profiles = load()
        target = next((p for p in profiles if p.id == profile.id), None)
        if target is None or target.encryption != profile.encryption:
            raise ProfileError("Le profil a changé entre-temps : recommence.")
        target.encryption = encryption
        _save(profiles)
        return target


def new_recovery_key(profile_id: str, password: str, keep: str | None = None) -> str:
    """Nouvelle clé de secours : la base est rechiffrée avec une nouvelle clé de données, que
    le mot de passe et la nouvelle clé de secours enveloppent. L'ancienne clé de secours, perdue
    ou vue par un autre, n'ouvre plus la base. Elle ouvre encore les anciennes copies de
    sauvegarde (base et profils.json d'avant), qui gardent l'ancienne clé."""
    profile = get(profile_id)
    if profile is None:
        raise ProfileError("Profil inconnu.")
    if not profile.encrypted:
        raise ProfileError("Ce profil n'est pas chiffré.")
    old_key = _verify_code(profile, password, "Mot de passe incorrect.")
    data_key = secrets.token_bytes(DATA_KEY_BYTES)
    recovery = secrets.token_bytes(RECOVERY_BYTES)
    envelopes = _envelopes(data_key, password, recovery)
    _replace_base(
        profile,
        lambda src, dst: db.convert(src, dst, source_key=old_key.hex(), target_key=data_key.hex()),
        key_after=data_key,
        encryption=envelopes,
    )
    _close_other_sessions(profile_id, keep)
    return format_recovery_key(recovery)


def create_encrypted(name: str, password: str, *, adopt_empty: bool = False) -> tuple[Profile, str]:
    """Nouveau profil chiffré dès sa création (case « Chiffrer ce profil », D-166) : profil
    vide créé, puis chiffré. Renvoie le profil et sa clé de secours. Si le chiffrement échoue
    quand même, le profil garde ce mot de passe comme code et l'erreur le dit."""
    _check_password(password)
    if not db.cipher_available():
        raise ProfileError("Le module de chiffrement (SQLCipher) ne se charge pas ici.")
    profile = create(name, None, adopt_empty=adopt_empty)
    try:
        recovery = encrypt(profile.id, password)
    except ProfileError as err:
        _update(profile.id, code=_hash(password))
        raise ProfileError(f"Profil créé avec ce mot de passe, mais non chiffré : {err}") from err
    _sweep()  # personne n'a encore ouvert ce profil : sa clé ne reste pas en mémoire
    return get(profile.id), recovery


def main(argv: list[str] | None = None) -> None:
    """`uv run python -m app.profiles` : liste ; `... sans-code <id>` : retire un code oublié."""
    import sys

    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["sans-code"] and len(args) == 2:
        try:
            profile = remove_code(args[1])
        except ProfileError as err:
            raise SystemExit(str(err)) from err
        print(f"Code retiré du profil {profile.name} ({profile.id}).")
        return
    if args:
        raise SystemExit("Usage : python -m app.profiles [sans-code <id>]")
    items = load()
    if not items:
        print(f"Aucun profil : base unique {DATA_DIR / LEGACY_FILE}.")
    for p in items:
        print(f"{p.id:<20} {p.name:<24} {'code' if p.has_code else 'sans code':<10} {p.file}")


if __name__ == "__main__":
    main()
