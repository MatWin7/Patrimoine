"""Réglages de la page, gardés dans la base du profil ouvert (D-183)."""

import os

from fastapi import APIRouter, HTTPException

from app import db, import_maps, preferences
from app.schemas import PreferencesIn

router = APIRouter()


@router.get("/api/preferences")
def read_preferences() -> dict:
    """Lus une fois à l'ouverture de la page. `keys` : noms connus, pour reprendre ceux que le
    navigateur gardait avant D-183. `adopt` faux sur une base forcée (démo) : ceux du navigateur
    appartiennent aux vrais profils, ils ne sont ni repris ni retirés."""
    try:
        import_maps.adopt_shared()  # colonnes d'import retenues avant D-183
    except (OSError, *db.Error):
        pass  # reprises à la prochaine ouverture ; la page doit s'afficher quand même
    with db.connection() as conn:
        values = preferences.page_values(conn)
    forced = bool(os.environ.get("PATRIMOINE_DB"))
    return {"keys": preferences.PAGE_KEYS, "values": values, "adopt": not forced}


@router.put("/api/preferences", status_code=204)
def write_preferences(body: PreferencesIn) -> None:
    with db.connection() as conn:
        try:
            preferences.put_page_values(conn, body.values)
        except preferences.PreferenceError as err:
            raise HTTPException(422, str(err)) from err
