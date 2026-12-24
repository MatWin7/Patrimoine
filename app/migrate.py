"""Mise à jour du schéma des bases : au lancement (D-120), ou `uv run python -m app.migrate`.

Pour chaque base (base unique, ou celle de chaque profil, D-098) en retard sur le code : copie
« avant-migration » dans sauvegardes/ du dossier des données (D-119), relue, puis scripts de
app/migrations/ manquants (D-009). Une base plus récente que le code arrête tout avant la moindre
écriture. Pour la base de démo : `PATRIMOINE_DB=data/demo.db uv run python -m app.migrate`.
"""

import glob
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from app import datadir, db, profiles
from app.backup import BackupError, backup, verify
from app.config import load_dotenv

LABEL = "avant-migration"  # <base>-avant-migration-<date>.db : jamais supprimée par la rotation


# Bases dont la mise à jour a raté à ce lancement, et le message à montrer dans l'app (D-184).
failures: dict[Path, str] = {}


class UpgradeError(RuntimeError):
    """Mise à jour refusée ou ratée : message montré tel quel, le lancement s'arrête."""


def read_version(path: Path, key: str | None = None) -> int:
    """Version du schéma lue en lecture seule (aucun fichier créé ni modifié)."""
    with closing(db.connect(path, readonly=True, key=key)) as conn:
        return db.schema_version(conn)


def pending(paths: Iterable[Path]) -> list[tuple[Path, int]]:
    """Bases à mettre à jour et leur version. Vérifie toutes les bases avant d'en toucher une :
    une base illisible ou plus récente que le code lève UpgradeError, rien n'est modifié."""
    todo = []
    # Profils chiffrés (D-166) d'après profils.json, pas d'après le fichier : une base en clair
    # abîmée ressemble à une base chiffrée et doit toujours être refusée.
    encrypted = {profiles.db_file(p).resolve() for p in profiles.load() if p.encrypted}
    for path in paths:
        if not path.is_file():
            continue  # créée vide au lancement, directement à la bonne version
        if path.resolve() in encrypted and db.key_for(path) is None:
            continue  # profil chiffré verrouillé : mis à jour à son déverrouillage
        try:
            version = read_version(path)
        except db.DatabaseError as err:
            raise UpgradeError(
                f"Base illisible : {path} ({err}). Rien n'a été modifié ; "
                "les sauvegardes sont dans le dossier sauvegardes/."
            ) from err
        if version > db.SCHEMA_VERSION:
            raise UpgradeError(
                f"La base {path} vient d'une version plus récente de Patrimoine (schéma "
                f"{version}, cette version connaît le {db.SCHEMA_VERSION}). Installer la dernière "
                "version de Patrimoine. Rien n'a été modifié."
            )
        if 0 < version < db.SCHEMA_VERSION:  # 0 : fichier vide, créé par init_db au lancement
            todo.append((path, version))
    return todo


def _same_as_before(copy: Path, source: Path) -> Path:
    """Copie à garder : une mise à jour ratée recommence à chaque lancement, et ces copies ne
    sont jamais supprimées. Si une copie précédente de cette base est identique, octet pour
    octet, c'est elle qui sert et la nouvelle, en double, est retirée."""
    for older in sorted(copy.parent.glob(f"{glob.escape(source.stem)}-{LABEL}-*.db")):
        if (
            older != copy
            and older.stat().st_size == copy.stat().st_size
            and datadir.sha256(older) == datadir.sha256(copy)
        ):
            copy.unlink()
            return older
    return copy


def upgrade(paths: Iterable[Path], *, one_by_one: bool = False) -> list[str]:
    """Sauvegarde vérifiée puis mise à jour de chaque base en retard ; renvoie les messages.

    Une sauvegarde ratée laisse la base telle quelle. Une migration ratée est annulée script par
    script (D-009) : la base reste dans une version cohérente, la copie d'avant est nommée.

    `one_by_one` (lancement avec des profils, D-184) : un profil dont la mise à jour rate
    n'empêche pas d'ouvrir les autres. Il reste fermé, avec un message (`main.lifespan`). Si
    toutes les bases échouent, le défaut vient de l'app : le lancement s'arrête comme avant."""
    messages, failed = [], []
    failures.clear()
    paths = list(paths)
    for path, version in pending(paths):
        key = db.key_for(path)  # base chiffrée déverrouillée : sa copie l'est avec la même clé
        try:
            copy = backup(path, label=LABEL)
            verify(copy, key=key)
            if read_version(copy, key=key) != version:
                raise BackupError(f"Copie {copy.name} différente de la base")
            copy = _same_as_before(copy, path)
        except (OSError, *db.Error, BackupError) as err:
            raise UpgradeError(
                f"Sauvegarde impossible avant la mise à jour de {path} ({err}). "
                "La base n'a pas été modifiée (place sur le disque ?)."
            ) from err
        try:
            before, after = db.migrate(path)
        except (*db.Error, RuntimeError) as err:
            problem = f"Mise à jour de {path} ratée ({err}). Copie d'avant la mise à jour : {copy}."
            failed.append(problem)
            if one_by_one and len(failed) < len(paths):
                messages.append(problem)
                failures[path] = (
                    "Ce profil n'a pas pu être mis à jour pour cette version de Patrimoine "
                    f"({type(err).__name__}). Il reste fermé, ses données n'ont pas changé ; "
                    f"copie : sauvegardes/{copy.name}. Installe la dernière version de "
                    "Patrimoine ou signale le problème."
                )
                continue
            raise UpgradeError(problem) from err
        messages.append(f"Base mise à jour : {path} (schéma {before} -> {after}), copie : {copy}")
    return messages


def main() -> None:
    """Chaque profil à son tour (D-098), sinon la base unique."""
    try:
        for message in datadir.prepare(profiles.DATA_DIR, profiles.DATA_ORIGIN):
            print(message)
    except datadir.DataDirError as err:
        raise SystemExit(str(err)) from err
    paths = profiles.databases()
    try:
        late = {path for path, _ in pending(paths)}  # refus avant tout affichage trompeur
        for path in paths:
            if not path.is_file():
                print(f"Base introuvable : {path} (elle sera créée vide au lancement).")
            elif path not in late:
                print(f"{path} est déjà en version {db.SCHEMA_VERSION} : rien à faire.")
        for message in upgrade(paths):
            print(message)
    except UpgradeError as err:
        raise SystemExit(str(err)) from err


if __name__ == "__main__":
    load_dotenv()
    main()
