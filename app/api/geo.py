"""Exposition géographique (D-156) : liste des pays, modèles d'indices, répartition de chaque
actif (saisie ou devinée). Rien ne part sur le réseau : tout est calculé ici."""

from fastapi import APIRouter

from app import db, geo, repository
from app.schemas import plain

router = APIRouter()


def _parts_out(parts: dict) -> list[dict]:
    ordre = sorted(parts.items(), key=lambda kv: (kv[0] == geo.MONDE, -kv[1]))
    return [{"country": code, "weight": plain(weight)} for code, weight in ordre]


@router.get("/api/geo")
def geo_reference() -> dict:
    """Pays (nom français), modèles des grands indices, et pour chaque actif sa répartition
    saisie (`saved`, vide = aucune) et celle que l'app devine (`guess`, None = rien)."""
    with db.connection() as conn:
        assets = repository.list_assets(conn)
        saved = repository.list_asset_countries(conn)
    countries = sorted(geo.codes_valides() - {geo.MONDE, geo.ZONE_EURO}, key=geo.nom)
    out_assets = {}
    for asset in assets:
        guess = geo.devine(asset)
        out_assets[str(asset.id)] = {
            "saved": _parts_out(saved.get(asset.id, {})),
            "guess": None if guess is None else {"why": guess[0], "parts": _parts_out(guess[1])},
        }
    return {
        "countries": [
            {"code": code, "name": geo.nom(code)} for code in [geo.ZONE_EURO, geo.MONDE, *countries]
        ],
        "templates": [
            {"key": key, "label": label, "parts": _parts_out(parts)}
            for key, (label, parts) in geo.MODELES.items()
        ],
        "assets": out_assets,
    }
