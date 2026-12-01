"""Exposition géographique (D-156) : liste des pays, modèles d'indices, répartition de chaque
actif (saisie ou devinée), lecture du fichier de positions d'un ETF (D-158). Rien ne part sur
le réseau : tout est calculé ici."""

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app import db, geo, repository, secteurs
from app.api.deps import body_up_to
from app.importers import composition
from app.schemas import plain

router = APIRouter()


def _parts_out(parts: dict) -> list[dict]:
    ordre = sorted(parts.items(), key=lambda kv: (kv[0] == geo.MONDE, -kv[1]))
    return [{"country": code, "weight": plain(weight)} for code, weight in ordre]


def _sector_parts_out(parts: dict) -> list[dict]:
    ordre = sorted(parts.items(), key=lambda kv: (kv[0] == secteurs.AUTRES, -kv[1]))
    return [{"sector": key, "weight": plain(weight)} for key, weight in ordre]


@router.get("/api/geo")
def geo_reference() -> dict:
    """Pays (nom français), modèles des grands indices, et pour chaque actif sa répartition
    saisie (`saved`, vide = aucune) et celle que l'app devine (`guess`, None = rien). Même
    chose par secteur (D-159) : `sectors`, `sector_templates`, `sector_saved`, `sector_guess`
    (`equities` faux : l'actif ne compte pas dans les secteurs)."""
    with db.connection() as conn:
        assets = repository.list_assets(conn)
        saved = repository.list_asset_countries(conn)
        saved_sectors = repository.list_asset_sectors(conn)
    countries = sorted(geo.codes_valides() - {geo.MONDE, geo.ZONE_EURO}, key=geo.nom)
    out_assets = {}
    for asset in assets:
        guess = geo.devine(asset)
        out_assets[str(asset.id)] = {
            "saved": _parts_out(saved.get(asset.id, {})),
            "guess": None if guess is None else {"why": guess[0], "parts": _parts_out(guess[1])},
            "equities": secteurs.en_actions(asset),
            "sector_saved": _sector_parts_out(saved_sectors.get(asset.id, {})),
            "sector_guess": None
            if (sguess := secteurs.devine(asset)) is None
            else {"why": sguess[0], "parts": _sector_parts_out(sguess[1])},
        }
    return {
        "countries": [
            {"code": code, "name": geo.nom(code)} for code in [geo.ZONE_EURO, geo.MONDE, *countries]
        ],
        "templates": [
            {"key": key, "label": label, "parts": _parts_out(parts)}
            for key, (label, parts) in geo.MODELES.items()
        ],
        "sectors": [{"code": key, "name": name} for key, name in secteurs.NOMS.items()],
        "sector_templates": [
            {"key": key, "label": geo.MODELES[key][0], "parts": _sector_parts_out(parts)}
            for key, parts in secteurs.MODELES.items()
        ],
        "assets": out_assets,
    }


# Au-delà, les plus petits pays sont regroupés dans « Autres » (la fiche en garde 80 au plus).
MAX_PAYS_FICHIER = 60


@router.post("/api/geo/composition")
async def geo_composition(request: Request, name: str = "") -> dict:
    """Répartition par pays lue dans le fichier de positions d'un ETF déposé par l'utilisateur
    (D-158). Le fichier est lu ici puis oublié : rien n'est enregistré, rien ne sort. La page
    reporte les parts dans la fiche, enregistrées seulement avec elle. `name` (nom saisi dans la
    fiche) sert à repérer un ETF synthétique."""
    data = await body_up_to(
        request, composition.MAX_FILE_BYTES, "Fichier trop gros (10 Mo au plus)."
    )
    try:
        found = await run_in_threadpool(composition.parse_composition, data)
    except composition.CompositionError as err:
        raise HTTPException(status_code=422, detail=str(err)) from None
    valides = geo.codes_valides()
    parts: dict[str, Decimal] = {}
    for code, share in found.countries.items():
        key = code if code in valides and len(parts) < MAX_PAYS_FICHIER else geo.MONDE
        parts[key] = parts.get(key, Decimal(0)) + share
    name = name[:200]
    substitute = found.synthetic or composition.looks_like_substitute_basket(name, found.countries)
    template = None
    if substitute:
        for source in (found.index_name, found.fund_name, name):
            key = geo.modele_du_nom(source) if source else None
            if key:
                template = {"key": key, "label": geo.MODELES[key][0]}
                break
    # Secteurs (D-159) : ceux du fichier, sauf pour un ETF synthétique (modèle de l'indice).
    sector_template = template if template and template["key"] in secteurs.MODELES else None
    return {
        "format": found.file_format,
        "as_of": found.as_of.isoformat() if found.as_of else None,
        "by_isin": found.by_isin,
        "parts": _parts_out(parts),
        "lines_used": found.lines_used,
        "lines_ignored": found.lines_ignored,
        "weight_ignored": plain(found.weight_ignored),
        "unknown": found.unknown_countries,
        "substitute": substitute,
        # Modèle de l'indice suivi, proposé à la place du panier d'un ETF synthétique.
        "template": template,
        "sectors": [] if substitute else _sector_parts_out(found.sectors),
        "sector_template": sector_template,
        # De quoi remplir la fiche d'un nouvel actif (D-158) : rien de tout ça ne sort d'ici.
        "fund": {"name": found.fund_name, "isin": found.isin, "currency": found.currency},
    }
