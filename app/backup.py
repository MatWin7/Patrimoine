"""Sauvegarde de la base : `uv run python -m app.backup`, et automatique au lancement.

Copie la base utilisée (PATRIMOINE_DB, sinon la base unique ou celle de chaque profil) dans
sauvegardes/ du dossier des données (D-119), avec la date et l'heure dans le nom. La copie
passe par l'API de sauvegarde de SQLite : elle reste cohérente même si l'app tourne et
écrit en même temps.

Sauvegarde du jour (D-032, D-114) : une copie automatique par base, relue avant d'être gardée,
plus profils.json ; puis, si BACKUP_COPY_DIR est réglé, les copies sont recopiées hors de WSL
(par exemple /mnt/d/Patrimoine-sauvegardes, sur un autre disque que C:). Rien ne quitte la machine.
"""

import argparse
import re
import threading
from collections.abc import Iterable
from contextlib import closing, suppress
from datetime import datetime
from pathlib import Path

from app import datadir, db, private, profiles, settings
from app.config import APP_DIR, backup_copy_dir, backup_keep, load_dotenv

SUBDIR = "sauvegardes"  # dans le dossier des données (D-119)


def backup_dir() -> Path:
    """Dossier des sauvegardes, lu à chaque appel : suit le dossier des données (et celui des
    tests, qui le remplacent)."""
    return profiles.DATA_DIR / SUBDIR


AUTO = "auto"  # repère des copies automatiques : seules elles sont supprimées par la rotation
MONTHS_KEPT = 12  # en plus des copies récentes : la dernière de chacun des 12 derniers mois
REGISTRY_STEM = "profils"  # copie de data/profils.json : profils-auto-<date>.json
ENV_FILE = APP_DIR / ".env"
_copy_lock = threading.Lock()
ENV_COPY = "env-copie.txt"  # réglages (.env) recopiés hors de WSL, dernière version seulement
# Nom d'une copie automatique : <base>-auto-AAAA-MM-JJ-HHMMSS.db (ou .json pour profils.json).
# Tout autre fichier d'un dossier de sauvegarde (copie manuelle, avant-suppression, fichier
# posé à la main) n'est jamais supprimé.
AUTO_NAME = re.compile(
    r"^(?P<stem>.+)-auto-(?P<year>\d{4})-(?P<month>\d{2})-\d{2}-\d{6}\.(?P<ext>db|json)$"
)


class BackupError(RuntimeError):
    """Copie illisible ou dossier de copie introuvable : message montré tel quel."""


def backup(
    source: Path | None = None,
    target_dir: Path | None = None,
    label: str = "",
    now: datetime | None = None,
) -> Path:
    target_dir = backup_dir() if target_dir is None else target_dir
    source = source or db.db_path()
    if not source.is_file():
        raise FileNotFoundError(f"Base introuvable : {source}")
    target_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{source.stem}-{label}-" if label else f"{source.stem}-"
    target = target_dir / f"{prefix}{now or datetime.now():%Y-%m-%d-%H%M%S}.db"
    key = db.key_for(source)
    if key is None and db.is_encrypted(source):
        # Base chiffrée d'un profil verrouillé (D-166) : sans sa clé, personne ne peut y écrire,
        # le fichier est donc cohérent ; il est copié tel quel et reste chiffré.
        private.copy(source, target)
        return target
    # Profil déverrouillé : l'API de sauvegarde, avec la même clé des deux côtés, donne une
    # copie cohérente et chiffrée comme l'original.
    src = db.connect(source, key=key)
    dst = db.connect(target, key=key)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


CIPHER_PAGE = 4096  # taille d'une page SQLCipher 4 : une base chiffrée en est un multiple


def verify(path: Path, key: str | None = None, *, locked_ok: bool = False) -> None:
    """Relit une copie en lecture seule : BackupError si SQLite la trouve abîmée.

    `key` : clé de la base copiée (D-166), la copie chiffrée est alors relue en entier.
    `locked_ok` : copie d'un profil chiffré verrouillé, sans clé en mémoire ; seule sa taille
    se contrôle sans l'ouvrir. Sinon, un fichier sans en-tête SQLite est refusé."""
    key = key or db.key_for(path)
    if key is None and db.is_encrypted(path):
        if not locked_ok:
            raise BackupError(f"Copie illisible : {path.name} (chiffrée, ou abîmée)")
        size = path.stat().st_size
        if size == 0 or size % CIPHER_PAGE:
            raise BackupError(f"Copie chiffrée tronquée : {path.name}")
        return
    try:
        with closing(db.connect(path, readonly=True, key=key)) as conn:
            result = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if result == "ok" and key is not None:  # signature de chaque page chiffrée
                bad = conn.execute("PRAGMA cipher_integrity_check").fetchall()
                result = "ok" if not bad else f"{len(bad)} page(s) refusée(s)"
    except db.DatabaseError as err:
        raise BackupError(f"Copie illisible : {path.name} ({err})") from err
    if result != "ok":
        raise BackupError(f"Copie abîmée : {path.name} ({result})")


def kept_names(names: Iterable[str], keep: int, months: int = MONTHS_KEPT) -> set[str]:
    """Rotation « grand-père, père, fils » (D-114) des copies automatiques d'une même base.

    Garde les `keep` plus récentes, la plus récente de chacun des `months` derniers mois qui
    en ont une, et la plus récente de chaque année, sans limite. Fonction pure.
    """
    # Le nom porte la date au format AAAA-MM-JJ-HHMMSS : l'ordre alphabétique est chronologique.
    newest_first = sorted(names, reverse=True)
    kept = set(newest_first[:keep])
    seen_months: set[str] = set()
    seen_years: set[str] = set()
    for name in newest_first:
        match = AUTO_NAME.match(name)
        if not match:
            continue
        year, month = match["year"], f"{match['year']}-{match['month']}"
        if month not in seen_months and len(seen_months) < months:
            seen_months.add(month)
            kept.add(name)
        if year not in seen_years:
            seen_years.add(year)
            kept.add(name)
    return kept


def rotate(folder: Path, keep: int) -> list[Path]:
    """Supprime les copies automatiques de `folder` que la rotation ne garde pas.

    Chaque base (et profils.json) a sa propre rotation. Renvoie les fichiers supprimés.
    """
    groups: dict[tuple[str, str], list[str]] = {}
    for path in folder.iterdir() if folder.is_dir() else []:
        if match := AUTO_NAME.match(path.name):
            groups.setdefault((match["stem"], match["ext"]), []).append(path.name)
    removed = []
    for names in groups.values():
        kept = kept_names(names, keep)
        for name in names:
            if name not in kept:
                (folder / name).unlink()
                removed.append(folder / name)
    return removed


def _has_copy_of_day(target_dir: Path, stem: str, ext: str, now: datetime) -> bool:
    return target_dir.is_dir() and any(target_dir.glob(f"{stem}-{AUTO}-{now:%Y-%m-%d}-*.{ext}"))


def auto_backup(
    source: Path | None = None,
    target_dir: Path | None = None,
    keep: int | None = None,
    now: datetime | None = None,
) -> Path | None:
    """Sauvegarde du jour d'une base, faite au lancement et toutes les heures (D-032, D-114).

    Au plus une copie automatique par jour et par base, relue avant d'être gardée (une copie
    abîmée est effacée et signalée). Rotation : `keep` dernières (BACKUP_KEEP, 14 par défaut),
    plus une par mois sur 12 mois et une par an. Les sauvegardes manuelles et
    « avant-suppression » ne sont jamais supprimées. Renvoie None si la base n'existe pas
    encore ou si la copie du jour existe.
    """
    target_dir = backup_dir() if target_dir is None else target_dir
    source = source or db.db_path()
    if not source.is_file():
        return None
    now = now or datetime.now()
    keep = backup_keep() if keep is None else keep
    if _has_copy_of_day(target_dir, source.stem, "db", now):
        return None
    key = db.key_for(source)
    locked = key is None and db.is_encrypted(source)  # profil chiffré verrouillé (D-166)
    target = backup(source, target_dir, AUTO, now)
    try:
        verify(target, key=key, locked_ok=locked)
    except BackupError:
        target.unlink()
        raise
    rotate(target_dir, keep)
    return target


def registry_backup(
    target_dir: Path | None = None, keep: int | None = None, now: datetime | None = None
) -> Path | None:
    """Copie du jour de data/profils.json (noms, fichiers et empreintes des codes, D-098).

    Sans elle, les bases des profils survivraient à une perte de WSL mais l'app ne saurait
    plus les lister. Le fichier est écrit d'un coup par l'app (os.replace) : une simple copie
    est cohérente. None si les profils ne sont pas utilisés ou si la copie du jour existe.
    """
    target_dir = backup_dir() if target_dir is None else target_dir
    source = profiles.registry_path()
    if not profiles.enabled() or not source.is_file():
        return None
    now = now or datetime.now()
    if _has_copy_of_day(target_dir, REGISTRY_STEM, "json", now):
        return None
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{REGISTRY_STEM}-{AUTO}-{now:%Y-%m-%d-%H%M%S}.json"
    private.copy(source, target)
    rotate(target_dir, backup_keep() if keep is None else keep)
    return target


def _copy_file(source: Path, target: Path) -> None:
    """Copie sous un nom provisoire puis renomme : jamais de copie à moitié écrite. La copie
    est lisible par le seul utilisateur (0600, D-167), dès sa création (D-183)."""
    partial = target.with_name(target.name + ".partiel")
    private.copy(source, partial)
    partial.replace(target)


def clear_copies(source_dir: Path | None = None) -> list[Path]:
    """Copies automatiques en clair, jamais recopiées sur un autre disque (D-183) : celles d'un
    profil maintenant chiffré, que le ménage (D-168) propose de ranger, et celles d'une base qui
    n'est plus dans la liste (profil supprimé, qui a pu être chiffré)."""
    source_dir = backup_dir() if source_dir is None else source_dir
    if not profiles.enabled() or not source_dir.is_dir():
        return []
    in_clear = {profiles.db_file(p).stem for p in profiles.load() if not p.encrypted}
    return [
        path
        for path in sorted(source_dir.iterdir())
        if path.suffix == ".db"
        and (match := AUTO_NAME.match(path.name))
        and match["stem"] not in in_clear
        and not db.is_encrypted(path)
    ]


def copy_out(
    dest: Path,
    source_dir: Path | None = None,
    env_file: Path | None = None,
    keep: int | None = None,
) -> list[Path]:
    """Recopie hors de WSL les copies automatiques qui n'y sont pas encore (D-114).

    Seules des sauvegardes déjà faites et fermées sont copiées, jamais une base vivante. Un
    disque rebranché après quelques jours reçoit toutes les copies manquantes. Même rotation
    que data/sauvegardes/ ; .env est recopié en dernière version (env-copie.txt).
    Renvoie les fichiers copiés ; BackupError si le dossier est introuvable.
    """
    with _copy_lock:  # sauvegarde horaire et choix du dossier dans la carte Réglages (D-130)
        try:
            return _copy_out(dest, source_dir, env_file, keep)
        finally:  # même arrêtée en route : des copies sont peut-être déjà là (D-183)
            with suppress(OSError):
                if dest.is_dir():
                    settings.remember_copy_dir(dest)


def _copy_out(
    dest: Path, source_dir: Path | None, env_file: Path | None, keep: int | None
) -> list[Path]:
    source_dir = backup_dir() if source_dir is None else source_dir
    try:
        dest.mkdir(exist_ok=True)  # pas de parents : un disque débranché ne se « recrée » pas
    except FileNotFoundError as err:
        message = f"Dossier de copie introuvable : {dest.parent} (disque débranché ?)"
        raise BackupError(message) from err
    copied = []
    skipped = set(clear_copies(source_dir))
    for path in sorted(source_dir.iterdir()) if source_dir.is_dir() else []:
        if not AUTO_NAME.match(path.name) or path in skipped or (dest / path.name).exists():
            continue
        if path.suffix == ".db":
            # Une copie abîmée n'est jamais propagée ; celle d'un profil chiffré n'est relue en
            # entier qu'à sa création, quand la clé est en mémoire (D-166).
            verify(path, locked_ok=True)
        _copy_file(path, dest / path.name)
        copied.append(dest / path.name)
    env_file = ENV_FILE if env_file is None else env_file
    if env_file.is_file():
        target = dest / ENV_COPY
        if not target.is_file() or target.read_bytes() != env_file.read_bytes():
            _copy_file(env_file, target)
    rotate(dest, backup_keep() if keep is None else keep)
    return copied


def daily(
    paths: Iterable[Path], target_dir: Path | None = None, now: datetime | None = None
) -> list[str]:
    """Sauvegarde du jour de chaque base, de profils.json, puis copie hors de WSL.

    Renvoie les messages à afficher. Une erreur est signalée sans arrêter le reste : une
    sauvegarde ratée ne doit pas empêcher de consulter son patrimoine.
    """
    target_dir = backup_dir() if target_dir is None else target_dir
    messages = []
    for path in paths:
        try:
            if saved := auto_backup(path, target_dir, now=now):
                messages.append(f"Sauvegarde du jour : {saved}")
        except (OSError, *db.Error, RuntimeError) as err:
            messages.append(f"Attention, sauvegarde automatique impossible ({path.name}) : {err}")
    try:
        registry_backup(target_dir, now=now)
    except OSError as err:
        messages.append(f"Attention, copie de la liste des profils impossible : {err}")
    try:
        dest = backup_copy_dir()
        if dest is not None:
            if copied := copy_out(dest, target_dir):
                messages.append(f"Copie des sauvegardes : {len(copied)} fichier(s) dans {dest}")
            if clear := clear_copies(target_dir):
                messages.append(
                    f"{len(clear)} ancienne(s) sauvegarde(s) en clair non recopiée(s) (profil "
                    "chiffré ou supprimé). Profil chiffré : à ranger dans Réglages, carte Sécurité."
                )
    except (OSError, *db.Error, RuntimeError) as err:
        messages.append(f"Attention, copie des sauvegardes impossible : {err}")
    return messages


def last_auto_day(stem: str, folder: Path | None = None) -> str | None:
    """Jour (AAAA-MM-JJ) de la dernière copie automatique d'une base, d'après le nom des
    fichiers <base>-auto-AAAA-MM-JJ-HHMMSS.db ; None s'il n'y en a aucune."""
    folder = backup_dir() if folder is None else folder
    if not folder.is_dir():
        return None
    name = re.compile(rf"{re.escape(stem)}-{AUTO}-(\d{{4}}-\d{{2}}-\d{{2}})-\d{{6}}\.db")
    days = [m.group(1) for p in folder.iterdir() if (m := name.fullmatch(p.name))]
    return max(days, default=None)


def describe_copy(path: Path) -> str:
    """Une ligne sur une copie : date, version du schéma, comptes et opérations (aucun montant)."""
    try:
        verify(path, locked_ok=True)
        if db.is_encrypted(path):  # D-166 : rien ne se lit sans la clé, qui n'est pas ici
            return f"OK {path} : copie chiffrée, taille cohérente (contenu non relu)"
        with closing(db.connect(path, readonly=True)) as conn:
            version = db.schema_version(conn)
            accounts = conn.execute("SELECT count(*) FROM account").fetchone()[0]
            operations = conn.execute("SELECT count(*) FROM operation").fetchone()[0]
    except (BackupError, *db.DatabaseError) as err:
        return f"ILLISIBLE {path} : {err}"
    return f"OK {path} : schéma v{version}, {accounts} compte(s), {operations} opération(s)"


def check(paths: Iterable[Path], folders: Iterable[Path]) -> list[str]:
    """Relit la dernière copie automatique de chaque base dans chaque dossier : test de
    restauration en une commande (`uv run python -m app.backup --verifier`)."""
    lines = []
    for folder in folders:
        lines.append(f"Dossier {folder}")
        for path in paths:
            copies = sorted(folder.glob(f"{path.stem}-{AUTO}-*.db")) if folder.is_dir() else []
            copies = [c for c in copies if AUTO_NAME.match(c.name)]
            lines.append(
                f"  {describe_copy(copies[-1])}" if copies else f"  AUCUNE copie de {path.name}"
            )
    return lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.backup", description=__doc__)
    parser.add_argument(
        "--verifier",
        action="store_true",
        help="relit la dernière copie de chaque base (sauvegardes/ et BACKUP_COPY_DIR)",
    )
    args = parser.parse_args(argv)
    load_dotenv()
    try:
        for message in datadir.prepare(profiles.DATA_DIR, profiles.DATA_ORIGIN):
            print(message)
    except datadir.DataDirError as err:
        raise SystemExit(str(err)) from err
    paths = profiles.databases()  # chaque profil (D-098), sinon la base unique
    if args.verifier:
        folders = [backup_dir()]
        try:
            if dest := backup_copy_dir():
                folders.append(dest)
        except RuntimeError as err:
            print(f"Attention : {err}")
        lines = check(paths, folders)
        print("\n".join(lines))
        if any(line.startswith("  ") and not line.startswith("  OK ") for line in lines):
            raise SystemExit(1)  # code de sortie non nul : utilisable dans un script
        return
    try:
        for path in paths:
            print(f"Sauvegarde créée : {backup(path)}")
    except FileNotFoundError as err:
        raise SystemExit(str(err)) from err


if __name__ == "__main__":
    main()
