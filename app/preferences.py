"""Réglages de la page et colonnes d'import retenues, dans la base du profil (D-183).

Gardés auparavant dans le navigateur ou dans `reglages.json`, ils y restaient lisibles même pour
un profil chiffré : versement prévu, plafond du PER, noms de comptes. Une ligne par réglage de la
table `preference` : nom, et valeur en JSON. Rien ici n'entre dans un calcul côté serveur.
"""

from __future__ import annotations

import json

# Réglages que la page peut lire et écrire. Un nom nouveau s'ajoute ici.
PAGE_KEYS = (
    "alerte",
    "alerte.fermee",
    "alerte.vue",
    "benchmark",
    "calendrier",
    "carte",
    "cible",
    "disposition",
    "exposition",
    "filtre",
    "fiscalite",
    "fiscalite.plus-values",
    "inflation",
    "liste-suivi",
    "mise-a-jour",
    "onglets",
    "patrimoine",
    "performance",
    "projection",
    "repartition",
    "revenus",
    "tri",
    "vue-compte",
)
MAX_VALUE = 100_000  # caractères de JSON par réglage : largement assez pour une disposition


class PreferenceError(ValueError):
    """Réglage refusé, message montré tel quel."""


def get(conn, key: str) -> dict:
    """Valeur d'un réglage ; {} s'il n'existe pas ou s'il est abîmé."""
    row = conn.execute("SELECT value FROM preference WHERE key = ?", (key,)).fetchone()
    return _parse(row["value"]) if row else {}


def put(conn, key: str, value: dict) -> None:
    text = json.dumps(value, ensure_ascii=False)
    conn.execute(
        "INSERT INTO preference (key, value) VALUES (?, ?)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, text),
    )


def page_values(conn) -> dict[str, dict]:
    rows = conn.execute("SELECT key, value FROM preference").fetchall()
    return {
        r["key"]: value for r in rows if r["key"] in PAGE_KEYS and (value := _parse(r["value"]))
    }


def put_page_values(conn, values: dict[str, dict]) -> None:
    for key, value in values.items():
        if key not in PAGE_KEYS:
            raise PreferenceError("Réglage inconnu.")
        if len(json.dumps(value, ensure_ascii=False)) > MAX_VALUE:
            raise PreferenceError("Réglage trop long.")
        put(conn, key, value)


def _parse(text: str) -> dict:
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
