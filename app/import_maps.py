"""Correspondances de colonnes retenues pour l'import CSV générique (D-162).

Quand l'utilisateur a réglé « quelle colonne contient quoi » pour un type de fichier, la
correspondance est gardée et reprise la fois suivante, tant que les titres des colonnes sont
les mêmes. Seuls des noms de colonnes et des numéros sont gardés : aucun montant, aucune
quantité, aucune ligne du fichier. Réglage de la machine (clé `import_correspondances` de
`reglages.json`) : il survit à un changement de port ou de navigateur, ce que la mémoire du
navigateur ne fait pas ; pas de migration de base.
"""

import re
import unicodedata

from app import settings
from app.importers.csv_generique import FIELDS

SECTION = "import_correspondances"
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


def _stored() -> dict:
    section = settings.read_file().get(SECTION)
    return section if isinstance(section, dict) else {}


def find(header: list[str]) -> tuple[str, dict[str, int | None]] | None:
    """(nom, correspondance) retenue pour ces titres de colonnes, ou None. Une entrée abîmée
    (fichier édité à la main) est ignorée : la correspondance proposée prend le relais."""
    entry = _stored().get(signature(header))
    if not isinstance(entry, dict) or not isinstance(entry.get("mapping"), dict):
        return None
    mapping: dict[str, int | None] = dict.fromkeys(FIELDS)
    for field, column in entry["mapping"].items():
        ok = isinstance(column, int) and not isinstance(column, bool) and 0 <= column < len(header)
        if field in mapping and ok:
            mapping[field] = column
    name = entry.get("name")
    return (name if isinstance(name, str) else "", mapping)


def remember(header: list[str], mapping: dict[str, int | None], name: str) -> None:
    """Retient la correspondance (remplace celle des mêmes titres) ; la plus ancienne part
    quand la liste dépasse MAX_KEPT."""
    sig = signature(header)
    if not sig.strip("|"):
        return
    with settings.file_lock:
        stored = dict(_stored())
        stored.pop(sig, None)  # réinséré en dernier : la liste reste du plus ancien au plus récent
        stored[sig] = {
            "name": name.strip()[:MAX_NAME],
            "mapping": {f: c for f, c in mapping.items() if f in FIELDS and c is not None},
        }
        while len(stored) > MAX_KEPT:
            stored.pop(next(iter(stored)))
        settings.write_section(SECTION, stored)


def forget(header: list[str]) -> bool:
    """Oublie la correspondance de ces titres ; False s'il n'y en avait pas."""
    sig = signature(header)
    with settings.file_lock:
        stored = dict(_stored())
        if sig not in stored:
            return False
        del stored[sig]
        settings.write_section(SECTION, stored)
    return True


def listing() -> list[dict]:
    """Correspondances retenues, pour la liste de Réglages : nom, titres des colonnes (tels que
    comparés : sans accents), nombre d'informations reliées ; la plus récente d'abord."""
    rows = []
    for sig, entry in reversed(list(_stored().items())):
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
