"""Ménage des anciennes copies (D-168) : `uv run python -m app.menage` pour la liste.

Chiffrer un profil (D-166) ne touche pas les copies déjà faites. Ce module les retrouve et
propose, sans jamais rien faire seul :
- copies en clair d'un profil maintenant chiffré (sauvegardes/, dossier de copie
  BACKUP_COPY_DIR) : les rechiffrer avec la clé du profil (l'historique des sauvegardes reste),
  ou les supprimer ;
- copies chiffrées avec une ancienne clé, après une nouvelle clé de secours : un secret qui a
  fuité les ouvre encore ; les supprimer ;
- profils supprimés restés en clair dans la corbeille, quand des profils sont chiffrés ;
- anciennes versions mises de côté pendant un chiffrement (`.avant-conversion-*.db`), que
  Windows n'a pas laissé effacer ;
- l'ancien dossier data/ du code (D-119) : copie complète en clair, plus utilisée.

Une copie d'un profil n'est montrée qu'à ce profil ouvert : personne ne range les copies d'un
autre. Les éléments de l'ordinateur (corbeille, ancien dossier, versions mises de côté) sont
montrés à tout profil ouvert. Une demande donne des identifiants, jamais des chemins : la liste
est refaite à chaque fois et seuls ses éléments sont touchés.

Un fichier supprimé n'est pas effacé du disque pour autant (SSD, corbeille du système non
concernée : l'app supprime directement). Seul le chiffrement du disque couvre ces restes.
Aucun montant lu, aucune requête réseau.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sys
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app import backup, datadir, db, profiles, settings

# Fin du nom d'une copie, après « <base>- » : [auto-|avant-…-]AAAA-MM-JJ-HHMMSS.db
COPY_REST = re.compile(
    r"(?:(?:auto|avant-suppression|avant-migration)-)?(?P<day>\d{4}-\d{2}-\d{2})-\d{6}\.db"
)
ANY_COPY = re.compile(
    r"(?P<base>.+?)(?:-(?P<label>auto|avant-suppression|avant-migration))?"
    r"-\d{4}-\d{2}-\d{2}-\d{6}\.db"
)
TRASH_REST = re.compile(r"(?P<day>\d{4}-\d{2}-\d{2})-\d{6}\.db")
# Version mise de côté pendant un chiffrement (D-166), id du profil dans le nom depuis D-168.
ASIDE_NAME = re.compile(r"\.avant-conversion-(?P<id>.+)-[0-9a-f]{16}\.db")
ASIDE_MIN_AGE = 600  # secondes : une conversion en cours n'est jamais proposée
LEGACY_TOPS = (datadir.LIVE_BASE, datadir.REGISTRY, datadir.PROFILES_SUBDIR, "sauvegardes",
               "corbeille")  # fmt: skip
DELETE, REENCRYPT = "supprimer", "rechiffrer"
MACHINE_KINDS = {"corbeille", "ancien-dossier"}  # à l'ordinateur, pas à un profil


class MenageError(RuntimeError):
    """Demande refusée : message montré tel quel."""


@dataclass(frozen=True)
class Item:
    """Une copie à ranger. `kind` : en-clair, ancienne-cle, corbeille, mise-de-cote,
    ancien-dossier ; `place` : sauvegardes, autre-disque, corbeille, profils, donnees,
    ancien-dossier."""

    id: str
    kind: str
    place: str
    path: Path
    size: int
    day: str | None
    actions: tuple[str, ...]
    files: tuple[Path, ...] = ()  # ancien dossier : fichiers prouvés recopiés, supprimés un à un
    kept: int = 0  # ancien dossier : fichiers sans copie identique ici, jamais supprimés

    def public(self) -> dict:
        """Ce que l'API montre : nom du fichier, jamais le chemin complet."""
        return {
            "id": self.id,
            "kind": self.kind,
            "place": self.place,
            "name": self.path.name,
            "size": self.size,
            "day": self.day,
            "files": len(self.files) or 1,
            "kept": self.kept,
            "actions": list(self.actions),
        }


def _day_of(path: Path, match: re.Match | None) -> str | None:
    if match:
        return match["day"]
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
    except OSError:
        return None


def _plain_file(path: Path) -> bool:
    """Fichier ordinaire : un lien symbolique n'est jamais suivi ni rangé (il mènerait ailleurs
    que dans les dossiers de l'app)."""
    return path.is_file() and not path.is_symlink()


def _owner(name: str, stems: Iterable[str], rest: re.Pattern) -> tuple[str, re.Match] | None:
    """Base à qui appartient une copie : nom de base connu suivi d'une fin de nom valable.
    None si deux bases conviennent (D-181) : « marie-auto-2026-…db » est une copie automatique de
    « marie » ou une copie de « marie-auto », le nom seul ne le dit pas. Dans le doute, aucun des
    deux profils ne la range. `profiles._unique_id` ne crée plus deux noms pareils."""
    found = [
        (stem, match)
        for stem in stems
        if name.startswith(f"{stem}-") and (match := rest.fullmatch(name[len(stem) + 1 :]))
    ]
    return found[0] if len(found) == 1 else None


def stems_with_copies(copy_folder: bool = True) -> set[str]:
    """Noms de base qui ont encore une copie dans les dossiers de sauvegarde, la corbeille ou les
    versions mises de côté : un nouveau profil n'en reprend aucun (D-181). `copy_folder` faux :
    sans le dossier de copie, qui peut être un disque lent."""
    folders = [f.path for f in _backup_folders()[0]] if copy_folder else [backup.backup_dir()]
    folders += [
        profiles.DATA_DIR / profiles.TRASH_SUBDIR,
        profiles.DATA_DIR,
        profiles.DATA_DIR / profiles.PROFILES_SUBDIR,
    ]
    stems: set[str] = set()
    for folder in folders:
        try:
            names = [path.name for path in folder.iterdir()] if folder.is_dir() else []
        except OSError:  # disque de copie débranché en route : ce dossier n'est pas lu
            continue
        for name in names:
            if aside := ASIDE_NAME.fullmatch(name):
                stems.add(aside["id"])
            elif copy := ANY_COPY.fullmatch(name):
                stems.add(copy["base"])
                if copy["label"]:  # nom ambigu : les deux lectures sont écartées
                    stems.add(f"{copy['base']}-{copy['label']}")
    return stems


@dataclass(frozen=True)
class Folder:
    """Dossier de sauvegardes. `prefix` : début des identifiants de ses copies, propre à lui."""

    place: str
    prefix: str
    path: Path


def _folder_tag(path: str) -> str:
    return hashlib.sha256(path.encode("utf-8")).hexdigest()[:12]


def _backup_folders() -> tuple[list[Folder], dict[str, bool]]:
    """(dossiers lus, dossiers de copie non lus). Un ancien dossier de copie compte comme
    l'actuel (D-183). Non lu : absent (disque débranché), refusé par les règles, ou en erreur ;
    vrai s'il s'agit d'un ancien, que l'on peut oublier."""
    folders = [Folder("sauvegardes", "sauvegardes", backup.backup_dir())]
    unread: dict[str, bool] = {}
    current: str | None = None
    try:
        if (copy := backup.backup_copy_dir()) is not None:
            current = str(copy)
            if copy.is_dir():
                folders.append(Folder("autre-disque", "autre-disque", copy))
            else:
                unread[current] = False
    except (RuntimeError, OSError):  # la raison est dite dans Réglages et le diagnostic
        if current := current or settings.copy_dir_value():
            unread[current] = False
    for known in settings.known_copy_dirs():
        if known == current:
            continue
        try:
            path = settings.check_copy_dir(known, strict=True, must_exist=False)
            if path.is_dir():
                folders.append(Folder("autre-disque", f"autre-disque-{_folder_tag(known)}", path))
                continue
        except (RuntimeError, OSError):
            pass
        unread[known] = True
    return folders, unread


def _opens_with(path: Path, key: str) -> bool:
    try:
        with closing(db.connect(path, readonly=True, key=key)) as conn:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return True
    except (*db.DatabaseError, ValueError):
        return False


def _copies(
    registry: list[profiles.Profile], current: profiles.Profile | None, everyone: bool
) -> Iterable[Item]:
    """Copies des profils chiffrés dans les dossiers de sauvegarde."""
    stems = {profiles.db_file(p).stem: p for p in registry}
    mine = profiles.db_file(current).stem if current is not None else None
    key = db.key_for(profiles.db_file(current)) if current is not None else None
    for source in _backup_folders()[0]:
        place = source.place
        try:
            paths = sorted(source.path.iterdir()) if source.path.is_dir() else []
        except OSError:  # disque débranché en route
            continue
        for path in paths:
            found = _owner(path.name, stems, COPY_REST) if path.suffix == ".db" else None
            if found is None or not _plain_file(path) or not stems[found[0]].encrypted:
                continue
            stem, match = found
            if not everyone and stem != mine:
                continue  # copie d'un autre profil : jamais montrée ni touchée d'ici
            ident = f"{source.prefix}/{path.name}"
            size, day = path.stat().st_size, _day_of(path, match)
            if not db.is_encrypted(path):
                actions = (REENCRYPT, DELETE) if stem == mine and key else (DELETE,)
                yield Item(ident, "en-clair", place, path, size, day, actions)
            elif stem == mine and key and not _opens_with(path, key):
                yield Item(ident, "ancienne-cle", place, path, size, day, (DELETE,))


def _trash(registry: list[profiles.Profile]) -> Iterable[Item]:
    folder = profiles.DATA_DIR / profiles.TRASH_SUBDIR
    if not any(p.encrypted for p in registry) or not folder.is_dir():
        return
    for path in sorted(folder.glob("*.db")):
        if _plain_file(path) and not db.is_encrypted(path):
            match = re.search(r"-(\d{4}-\d{2}-\d{2}-\d{6}\.db)$", path.name)
            day = _day_of(path, TRASH_REST.fullmatch(match[1]) if match else None)
            yield Item(
                f"corbeille/{path.name}", "corbeille", "corbeille", path, path.stat().st_size,
                day, (DELETE,),
            )  # fmt: skip


def _base_in_service(profile: profiles.Profile, check_key: bool) -> bool:
    """La base du profil est là, dans l'état que dit la liste, et s'ouvre avec la clé en
    mémoire : la version mise de côté n'est alors qu'une ancienne version. Sinon (opération
    coupée en route), elle peut être la seule bonne et n'est jamais proposée."""
    path = profiles.db_file(profile)
    if not path.is_file() or db.is_encrypted(path) != profile.encrypted:
        return False
    if profile.encrypted and check_key:
        key = db.key_for(path)
        return key is not None and _opens_with(path, key)
    return True


def _asides(
    registry: list[profiles.Profile], current: profiles.Profile | None, now: float
) -> Iterable[Item]:
    """Anciennes versions d'une base mises de côté pendant un chiffrement : montrées à leur
    seul profil, ouvert, sa base en service prouvée bonne ; jamais pendant une conversion."""
    by_id = {p.id: p for p in registry}
    for place, folder in (
        ("donnees", profiles.DATA_DIR),
        ("profils", profiles.DATA_DIR / profiles.PROFILES_SUBDIR),
    ):
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            match = ASIDE_NAME.fullmatch(path.name)
            owner = by_id.get(match["id"]) if match else None
            if owner is None or not _plain_file(path):
                continue
            if current is not None and owner.id != current.id:
                continue
            if now - path.stat().st_mtime < ASIDE_MIN_AGE:
                continue
            if not _base_in_service(owner, check_key=current is not None):
                continue
            yield Item(
                f"{place}/{path.name}", "mise-de-cote", place, path, path.stat().st_size,
                _day_of(path, None), (DELETE,),
            )  # fmt: skip


def _same_copy(old: Path, new: Path, live: bool, copied: str | None) -> bool:
    """La copie de `old` est bien dans le dossier actuel : même empreinte pour une sauvegarde
    ou un fichier de la corbeille ; pour une base en service ou la liste des profils (qui ont
    changé depuis), l'original est resté tel que l'app l'a recopié (`copied`, D-181). Une date
    plus récente ne prouvait rien : un autre profil a pu prendre ce nom."""
    if not _plain_file(new):
        return False
    if live:
        journal = old.with_name(old.name + "-wal")  # écritures pas encore dans le fichier
        if journal.is_file() and journal.stat().st_size:
            return False
        return copied is not None and copied == datadir.sha256(old)
    return old.stat().st_size == new.stat().st_size and datadir.sha256(old) == datadir.sha256(new)


def _legacy() -> Iterable[Item]:
    """Ancien data/ du code (D-119) : seulement ses fichiers de données (base, liste et bases
    des profils, sauvegardes, corbeille) dont la copie est prouvée dans le dossier actuel. Ni
    bases de démo, ni fichiers du développeur ; les autres sont comptés et gardés."""
    legacy = datadir.LEGACY_DIR
    if (
        os.environ.get("PATRIMOINE_DB")
        or not legacy.is_dir()
        or legacy.resolve() == profiles.DATA_DIR.resolve()
        or not datadir.has_data(legacy)
        or not datadir.has_data(profiles.DATA_DIR)
    ):
        return
    proven, kept = [], 0
    copied = datadir.copied_files(profiles.DATA_DIR)
    for rel in datadir.data_files(legacy):
        if rel.parts[0] not in LEGACY_TOPS or not _plain_file(old := legacy / rel):
            continue
        live = rel.parts[0] in (datadir.LIVE_BASE, datadir.REGISTRY, datadir.PROFILES_SUBDIR)
        if _same_copy(old, profiles.DATA_DIR / rel, live, copied.get(rel.as_posix())):
            proven.append(old)
        else:
            kept += 1
    if proven:
        size = sum(f.stat().st_size for f in proven)
        yield Item(
            "ancien-dossier", "ancien-dossier", "ancien-dossier", legacy, size, None, (DELETE,),
            tuple(proven), kept,
        )  # fmt: skip


def _machine_allowed(registry: list[profiles.Profile], current: profiles.Profile | None) -> bool:
    """Corbeille et ancien dossier appartiennent à tout l'ordinateur : rangés seulement depuis
    un profil protégé (code ou mot de passe, redemandé au moment d'agir), ou depuis le seul
    profil quand il n'y en a pas d'autre. Jamais depuis la démo."""
    if current is None:
        return True
    if current.demo:
        return False
    return current.has_code or len([p for p in registry if not p.demo]) <= 1


def inventory(current: profiles.Profile | None) -> list[Item]:
    """Copies à ranger. `current` : profil ouvert (ses copies seulement, plus celles de
    l'ordinateur s'il peut les ranger) ; None : tout, pour compter (diagnostic) ou lister
    (terminal), sans action qui demande une clé."""
    if os.environ.get("PATRIMOINE_DB"):
        return []
    registry = profiles.load() if profiles.enabled() else []
    items = [*_copies(registry, current, everyone=current is None)]
    items += _asides(registry, current, datetime.now().timestamp())
    if _machine_allowed(registry, current):
        items += [*_trash(registry), *_legacy()]
    return items


def reminders(platform: str | None = None, current: profiles.Profile | None = None) -> list[dict]:
    """Copies hors de portée de l'app, à faire soi-même : dossier de copie qu'elle n'a pas pu
    lire (D-183) ; Time Machine (Mac), qui garde des copies du dossier des données, en clair si
    elles datent d'avant le chiffrement. `current` : profil ouvert, None pour tous."""
    platform = platform or sys.platform
    registry = profiles.load() if profiles.enabled() else []
    found = []
    if any(p.encrypted for p in registry if current is None or p.id == current.id):
        found += [
            {
                "id": f"dossier-{_folder_tag(folder)}",
                "text": (
                    f"Dossier de copie non vérifié : {folder}. S'il est sur un disque débranché, "
                    "branche-le puis rouvre cette page : il peut contenir des copies en clair."
                ),
                "forget": former,
            }
            for folder, former in _backup_folders()[1].items()
        ]
    if platform == "darwin" and any(p.encrypted for p in registry):
        found += [
            {
                "id": "time-machine",
                "text": (
                    "Time Machine garde des copies du dossier des données ; celles d'avant le "
                    "chiffrement sont en clair. Vérifie que ta sauvegarde Time Machine est "
                    "chiffrée (Réglages Système > Général > Time Machine)."
                ),
            }
        ]
    return found


def forget_folder(ident: str) -> None:
    """« Ne plus vérifier » : oublie un ancien dossier de copie (disque perdu ou effacé). Rien
    n'y est touché. Le dossier de copie actuel, lui, se retire dans la carte Réglages."""
    for folder, former in _backup_folders()[1].items():
        if former and ident == f"dossier-{_folder_tag(folder)}":
            settings.forget_copy_dir(folder)
            return
    raise MenageError("Dossier de copie introuvable ou de nouveau lisible.")


def _reencrypt(item: Item, key: str) -> None:
    """Remplace une copie en clair par la même, chiffrée avec la clé du profil : copie relue
    (lignes, version, signature de chaque page) avant de prendre la place de l'ancienne."""
    tmp = item.path.with_name(f".rechiffrement-{secrets.token_hex(8)}.db")
    try:
        db.convert(item.path, tmp, source_key=None, target_key=key)
        backup.verify(tmp, key=key)
        tmp.chmod(0o600)
        os.replace(tmp, item.path)
    finally:
        tmp.unlink(missing_ok=True)


def _delete(item: Item) -> None:
    if item.kind != "ancien-dossier":
        item.path.unlink()
        return
    for path in item.files:
        path.unlink(missing_ok=True)
    # Dossiers vidés par la suppression (profils/, sauvegardes/…), du plus profond au moins
    # profond ; le dossier data/ lui-même reste (les bases de démo y vivent).
    for folder in sorted({p.parent for p in item.files}, key=lambda p: len(p.parts), reverse=True):
        while folder != item.path and folder.is_relative_to(item.path):
            try:
                folder.rmdir()
            except OSError:
                break  # pas vide : il contient autre chose, gardé
            folder = folder.parent


def apply(current: profiles.Profile, ids: list[str], action: str, code: str = "") -> dict:
    """Range les copies choisies (`ids` de `inventory(current)`) : DELETE ou REENCRYPT.
    Corbeille ou ancien dossier : `code`, le code ou mot de passe du profil ouvert s'il en a un.
    Renvoie {"done": [ids], "errors": [{"id", "error"}]} ; une erreur n'arrête pas le reste."""
    if action not in (DELETE, REENCRYPT):
        raise MenageError("Action inconnue.")
    items = {item.id: item for item in inventory(current)}
    if any(items[i].kind in MACHINE_KINDS for i in ids if i in items):
        profiles.check_code(current.id, code)  # ProfileError si faux, essais ratés comptés
    key = db.key_for(profiles.db_file(current))
    done, errors = [], []
    for ident in dict.fromkeys(ids):  # sans doublon, dans l'ordre reçu
        item = items.get(ident)
        if item is None:
            errors.append({"id": ident, "error": "Copie introuvable ou déjà rangée."})
            continue
        if action not in item.actions:
            errors.append({"id": ident, "error": "Action impossible pour cette copie."})
            continue
        try:
            if action == REENCRYPT:
                _reencrypt(item, key)
            else:
                _delete(item)
        except (OSError, ValueError, RuntimeError, backup.BackupError, *db.Error) as err:
            # Type d'erreur seul : le message d'une erreur de fichier cite son chemin complet.
            errors.append({"id": ident, "error": f"Impossible ({type(err).__name__})."})
            continue
        done.append(ident)
    return {"done": done, "errors": errors}


def main() -> None:
    """Liste seulement : rien n'est supprimé d'ici. Le ménage se fait dans l'app, profil
    ouvert, après avoir vu la liste."""
    try:
        for message in datadir.prepare(profiles.DATA_DIR, profiles.DATA_ORIGIN):
            print(message)
    except datadir.DataDirError as err:
        raise SystemExit(str(err)) from err
    items = inventory(None)
    if not items:
        print("Aucune ancienne copie à ranger.")
    for item in items:
        print(f"{item.kind:<15} {item.day or '':<11} {item.size // 1024:>8} Ko  {item.path}")
    for reminder in reminders():
        print(f"À faire : {reminder['text']}")


if __name__ == "__main__":
    main()
