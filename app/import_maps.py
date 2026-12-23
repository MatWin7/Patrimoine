"""Correspondances de colonnes retenues pour l'import CSV générique (D-162).

Quand l'utilisateur a réglé « quelle colonne contient quoi » pour un type de fichier, la
correspondance est gardée et reprise la fois suivante, tant que les titres des colonnes sont
les mêmes. Seuls des noms de colonnes et des numéros sont gardés : aucun montant, aucune
quantité, aucune ligne du fichier. Gardées dans la base du profil (D-183) : elles portent le nom
d'un compte, que ni un autre profil ni le fichier commun `reglages.json` n'ont à connaître.
"""

import os
import re
import unicodedata

from app import db, preferences, profiles, settings
from app.importers.csv_generique import FIELDS

SEEN_SECTION = "import_correspondances_reprises"  # {"profils": [ids]}, le temps de la reprise
SECTION = "import_correspondances"  # nom du réglage ; avant D-183, clé de reglages.json
MAX_KEPT = 50  # au-delà, la moins récemment utilisée part
MAX_NAME = 60
MAX_COLUMNS = 100


def signature(header: list[str]) -> str:
    """Titres des colonnes sans accents ni ponctuation, dans l'ordre : « Date d'opération »
    et « DATE D OPERATION » désignent le même type de fichier."""
    plain = [
        re.sub(
            r"[^a-z0-9]+",
            " ",
            unicodedata.normalize("NFKD", h).encode("ascii", "ignore").decode().lower(),
        ).strip()
        for h in header[:MAX_COLUMNS]
    ]
    return "|".join(plain)


def adopt_shared() -> None:
    """Reprend dans le profil ouvert les correspondances de `reglages.json` (avant D-183), puis
    les en retire. Une correspondance va au profil qui a un compte de ce nom, ou au seul profil ;
    les autres attendent que leur profil soit ouvert. Une fois tous les profils passés, ce qui
    reste (compte renommé ou supprimé) est effacé. Jamais pour la démo ni une base forcée."""
    if os.environ.get("PATRIMOINE_DB"):
        return
    shared = settings.read_file().get(SECTION)
    if not isinstance(shared, dict) or not shared:
        return
    waiting: set[str] = set()  # profils pas encore ouverts depuis D-183
    if profiles.enabled():
        registry = {profiles.db_file(p): p.id for p in profiles.load() if not p.demo}
        if (current := registry.get(db.db_path())) is None:
            return
        seen = settings.read_file().get(SEEN_SECTION)
        seen = seen.get("profils") if isinstance(seen, dict) else None
        seen = {*(seen if isinstance(seen, list) else []), current}
        waiting = set(registry.values()) - seen
    alone = not profiles.enabled() or len(registry) == 1
    with db.connection() as conn:
        names = {row["name"] for row in conn.execute("SELECT name FROM account")}
        mine = {
            sig: entry
            for sig, entry in shared.items()
            if alone or (isinstance(entry, dict) and entry.get("name") in names)
        }
        if mine:
            kept = [*{**mine, **preferences.get(conn, SECTION)}.items()][-MAX_KEPT:]
            preferences.put(conn, SECTION, dict(kept))
    with settings.file_lock:  # la base les a : retirées du fichier commun
        left = {s: e for s, e in shared.items() if s not in mine} if waiting else {}
        settings.write_section(SECTION, left)
        settings.write_section(SEEN_SECTION, {"profils": sorted(seen)} if left else {})


def find(conn, header: list[str]) -> tuple[str, dict[str, int | None]] | None:
    """(nom, correspondance) retenue pour ces titres de colonnes, ou None. Une entrée abîmée
    (fichier édité à la main) est ignorée : la correspondance proposée prend le relais."""
    entry = preferences.get(conn, SECTION).get(signature(header))
    if not isinstance(entry, dict) or not isinstance(entry.get("mapping"), dict):
        return None
    mapping: dict[str, int | None] = dict.fromkeys(FIELDS)
    for field, column in entry["mapping"].items():
        ok = isinstance(column, int) and not isinstance(column, bool) and 0 <= column < len(header)
        if field in mapping and ok:
            mapping[field] = column
    name = entry.get("name")
    return (name if isinstance(name, str) else "", mapping)


def remember(conn, header: list[str], mapping: dict[str, int | None], name: str) -> None:
    """Retient la correspondance (remplace celle des mêmes titres) ; la plus ancienne part
    quand la liste dépasse MAX_KEPT."""
    sig = signature(header)
    if not sig.strip("|"):
        return
    stored = preferences.get(conn, SECTION)
    stored.pop(sig, None)  # réinséré en dernier : la liste reste du plus ancien au plus récent
    stored[sig] = {
        "name": name.strip()[:MAX_NAME],
        "mapping": {f: c for f, c in mapping.items() if f in FIELDS and c is not None},
    }
    while len(stored) > MAX_KEPT:
        stored.pop(next(iter(stored)))
    preferences.put(conn, SECTION, stored)


def forget(conn, header: list[str]) -> bool:
    """Oublie la correspondance de ces titres ; False s'il n'y en avait pas."""
    sig = signature(header)
    stored = preferences.get(conn, SECTION)
    if sig not in stored:
        return False
    del stored[sig]
    preferences.put(conn, SECTION, stored)
    return True


def listing(conn) -> list[dict]:
    """Correspondances retenues, pour la liste de Réglages : nom, titres des colonnes (tels que
    comparés : sans accents), nombre d'informations reliées ; la plus récente d'abord."""
    rows = []
    for sig, entry in reversed(list(preferences.get(conn, SECTION).items())):
        if not isinstance(entry, dict) or not isinstance(entry.get("mapping"), dict):
            continue
        name = entry.get("name")
        rows.append(
            {
                "name": name if isinstance(name, str) else "",
                "columns": sig.split("|"),
                "fields": len(entry["mapping"]),
            }
        )
    return rows
