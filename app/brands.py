"""Logos livrés avec l'app (D-193) : grandes sociétés, émetteurs d'ETF, banques et plateformes.

Tout se reconnaît sur la machine, sans requête : ni un titre ni une banque ne sont dits à un tiers.
`app/marques/marques.json` décrit chaque image, sa source et sa licence ; il est fabriqué par
`scripts/marques.py`. Un logo mal attribué trompe plus que des initiales : une société se
reconnaît par son ISIN ou son ticker, jamais par son nom.
"""

import base64
import json
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from app.models import Asset

FOLDER = Path(__file__).parent / "marques"
FUNDS = ("etf", "fonds")


@dataclass(frozen=True)
class Brand:
    file: str
    name: str
    isins: tuple[str, ...] = ()
    tickers: tuple[str, ...] = ()
    funds: tuple[str, ...] = ()  # mots du nom d'un fonds de cet émetteur
    accounts: tuple[str, ...] = ()  # mots du nom ou de l'établissement d'un compte


@cache
def catalogue() -> tuple[Brand, ...]:
    data = json.loads((FOLDER / "marques.json").read_text(encoding="utf-8"))
    keys = ("isins", "tickers", "funds", "accounts")
    return tuple(
        Brand(b["file"], b["name"], **{k: tuple(b.get(k, ())) for k in keys}) for b in data
    )


@cache
def _by_code() -> dict[str, Brand]:
    return {code: b for b in catalogue() for code in (*b.isins, *b.tickers)}


@cache
def _by_words(field: str) -> tuple[tuple[str, Brand], ...]:
    return tuple((_plain(w), b) for b in catalogue() for w in getattr(b, field))


def _plain(text: str) -> str:
    """Minuscules, sans accents ni ponctuation, entre espaces : on y cherche des mots entiers."""
    letters = "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    )
    return f" {' '.join(re.findall('[a-z0-9]+', letters.lower()))} "


def _issuer(name: str) -> Brand | None:
    """Émetteur en tête ou en fin de nom : au milieu, c'est souvent celui d'un indice."""
    plain = _plain(re.sub(r"(?i)^\s*(etf|fcp|sicav|fonds|uc)\b", "", name))
    found = [(len(w), b) for w, b in _by_words("funds") if plain.startswith(w) or plain.endswith(w)]
    return max(found, key=lambda f: f[0])[1] if found else None


def _institution(text: str) -> Brand | None:
    """Établissement cité en premier ; au même endroit, le nom le plus précis."""
    plain = _plain(text)
    found = [(plain.find(w), -len(w), b) for w, b in _by_words("accounts") if w in plain]
    return min(found, key=lambda f: f[:2])[2] if found else None


def of_asset(asset: Asset) -> Brand | None:
    if asset.fictive:  # démo : aucun vrai titre (D-140)
        return None
    for code in (asset.isin, asset.ticker):
        if code and code.upper() in _by_code():
            return _by_code()[code.upper()]
    return _issuer(asset.name) if asset.asset_class in FUNDS else None


def of_account(name: str, institution: str | None) -> Brand | None:
    """L'établissement saisi fait foi ; le nom du compte ne sert que s'il est vide."""
    return _institution(institution if (institution or "").strip() else name)


@cache
def src(brand: Brand) -> str:
    """Image en `data:`, comme les autres logos : la page n'a aucune adresse à demander."""
    data = base64.b64encode((FOLDER / brand.file).read_bytes()).decode("ascii")
    return f"data:image/png;base64,{data}"
