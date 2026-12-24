"""Routes des profils (D-098) : liste, ajout, ouverture, verrouillage, nom, code, photo, export,
restauration, suppression, chiffrement (D-166). La logique est dans `app/profiles.py`."""

import os
from datetime import date
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app import menage, profiles
from app.api.deps import SESSION_COOKIE, body_up_to
from app.schemas import (
    CopiesIn,
    CopyFolderIn,
    ProfileCodeIn,
    ProfileDeleteIn,
    ProfileEncryptIn,
    ProfileIn,
    ProfileOpenIn,
    ProfilePasswordIn,
    ProfilePatchIn,
    ProfilePhotoIn,
)

router = APIRouter()
SECRET_MAX = 200  # mot de passe (64 au plus) ou clé de secours, encodés


def _set_session(response: Response, token: str) -> None:
    # HttpOnly : le JavaScript de la page ne lit pas le jeton ; SameSite=Strict : un autre site
    # ne peut pas l'envoyer. Cookie de session : oublié à la fermeture du navigateur.
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", path="/")


def _open_first(response: Response, code: str = "") -> None:
    """Premier profil de l'ordinateur : ouvert d'office pour qui vient de l'ajouter, avec le code
    qu'il vient de choisir. Ce code est vérifié (D-181) : deux ajouts au même instant ne donnent
    pas à l'un le profil protégé de l'autre ; il reste alors sur l'écran de choix."""
    try:
        _set_session(response, profiles.open_session(profiles.load()[0].id, code))
    except profiles.ProfileError:
        pass


def _current(request: Request) -> profiles.Profile | None:
    return getattr(request.state, "profile", None)


def _profile_error(err: profiles.ProfileError) -> HTTPException:
    return HTTPException(
        status_code=429 if isinstance(err, profiles.LockedOut) else 400, detail=str(err)
    )


@router.get("/api/profiles")
def list_profiles(request: Request) -> dict:
    """Profils de l'ordinateur (nom, couleur, code ou non) : jamais d'empreinte ni de chemin."""
    current = _current(request)
    return {
        "enabled": profiles.enabled(),
        "current": current.public() if current else None,
        "profiles": [p.public() for p in profiles.load()] if profiles.enabled() else [],
        "lock_minutes": int(profiles.idle_limit().total_seconds() // 60),
    }


@router.post("/api/profiles", status_code=201)
def create_profile(body: ProfileIn, request: Request, response: Response) -> dict:
    """Ajoute un profil. Il faut être dans un profil ouvert, sauf au tout premier ajout : la base
    actuelle devient alors le profil « Principal », ouvert d'office pour ce navigateur."""
    if os.environ.get("PATRIMOINE_DB"):
        raise HTTPException(409, "Les profils sont désactivés sur cette installation.")
    first = not profiles.enabled()
    recovery = None
    try:
        if body.encrypt:  # D-166 : la clé de secours n'est montrée qu'ici, une seule fois
            profile, recovery = profiles.create_encrypted(
                body.name, body.code or "", adopt_empty=body.adopt_empty
            )
        else:
            profile = profiles.create(body.name, body.code or None, adopt_empty=body.adopt_empty)
        if first:
            _open_first(response, body.code or "")
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    out = profile.public()
    if recovery is not None:
        out["recovery_key"] = recovery
    return out


@router.post("/api/profiles/demo", status_code=201)
def create_demo_profile(response: Response) -> dict:
    """Ajoute le profil Démo (données fictives), ou le remet à neuf s'il existe (D-098)."""
    if os.environ.get("PATRIMOINE_DB"):
        raise HTTPException(409, "Les profils sont désactivés sur cette installation.")
    first = not profiles.enabled()
    try:
        profile = profiles.create_demo()
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    if first:
        _open_first(response)
    return profile.public()


@router.post("/api/profiles/{profile_id}/open")
def open_profile(profile_id: str, body: ProfileOpenIn, request: Request, response: Response):
    if not profiles.enabled():
        raise HTTPException(404, "Profils non activés.")
    try:
        if body.recovery_key is not None:  # mot de passe oublié d'un profil chiffré (D-166)
            token = profiles.recover(profile_id, body.recovery_key, body.new_code)
        else:
            token = profiles.open_session(profile_id, body.code)
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    profiles.close_session(request.cookies.get(SESSION_COOKIE))  # l'ancien jeton ne sert plus
    _set_session(response, token)
    return profiles.get(profile_id).public()


@router.post("/api/profiles/lock", status_code=204)
def lock_profile(request: Request, response: Response) -> None:
    """Verrouiller : le jeton est oublié par le serveur et effacé du navigateur."""
    profiles.close_session(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.patch("/api/profiles/{profile_id}")
def patch_profile(profile_id: str, body: ProfilePatchIn, request: Request) -> dict:
    """Renommer un profil depuis n'importe quel profil ouvert ; celui d'un autre profil protégé
    demande son code, comme la suppression (D-154). « Tutoriel vu » : son propre profil seul."""
    current = _current(request)
    try:
        if body.tutorial_done is not None:
            if current is None or current.id != profile_id:
                raise HTTPException(403, "Tu ne peux changer ce réglage que sur le profil ouvert.")
            profiles.set_tutorial_done(profile_id, body.tutorial_done)
        if body.name is not None:
            mine = current is not None and current.id == profile_id
            profiles.rename(profile_id, body.name, code=None if mine else body.code)
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    return profiles.get(profile_id).public()


@router.put("/api/profiles/{profile_id}/code")
def set_profile_code(profile_id: str, body: ProfileCodeIn, request: Request) -> dict:
    """Seul le profil ouvert change son code ; l'ancien est redemandé. Un code oublié se retire
    dans le terminal (`uv run python -m app.profiles sans-code <id>`), jamais depuis l'app."""
    _profile_or_403(request, profile_id, "changer son code")
    try:
        profile = profiles.set_code(
            profile_id, body.new or None, body.current, keep=request.cookies.get(SESSION_COOKIE)
        )
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    return profile.public()


@router.put("/api/profiles/{profile_id}/photo")
def set_profile_photo(profile_id: str, body: ProfilePhotoIn, request: Request) -> dict:
    """Seul le profil ouvert change sa photo."""
    _profile_or_403(request, profile_id, "changer sa photo")
    try:
        profile = profiles.set_photo(profile_id, body.photo)
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    return profile.public()


@router.post("/api/profiles/{profile_id}/encrypt")
def encrypt_profile(profile_id: str, body: ProfileEncryptIn, request: Request) -> dict:
    """« Chiffrer ce profil » (D-166), le sien seulement. La clé de secours n'est montrée que
    dans cette réponse : elle n'est gardée nulle part en clair."""
    _profile_or_403(request, profile_id, "se chiffrer")
    try:
        recovery = profiles.encrypt(
            profile_id, body.password, body.current, keep=request.cookies.get(SESSION_COOKIE)
        )
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    return {"profile": profiles.get(profile_id).public(), "recovery_key": recovery}


@router.post("/api/profiles/{profile_id}/decrypt")
def decrypt_profile(profile_id: str, body: ProfilePasswordIn, request: Request) -> dict:
    """« Ne plus chiffrer » (D-166) : la base repasse en clair, le mot de passe reste son code."""
    _profile_or_403(request, profile_id, "retirer son chiffrement")
    try:
        profile = profiles.decrypt(
            profile_id, body.password, keep=request.cookies.get(SESSION_COOKIE)
        )
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    return profile.public()


@router.post("/api/profiles/{profile_id}/recovery-key")
def renew_recovery_key(profile_id: str, body: ProfilePasswordIn, request: Request) -> dict:
    """Nouvelle clé de secours d'un profil chiffré ; l'ancienne ne sert plus (D-166)."""
    _profile_or_403(request, profile_id, "changer sa clé de secours")
    try:
        recovery = profiles.new_recovery_key(
            profile_id, body.password, keep=request.cookies.get(SESSION_COOKIE)
        )
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    return {"recovery_key": recovery}


@router.get("/api/profiles/{profile_id}/copies")
def list_copies(profile_id: str, request: Request) -> dict:
    """Anciennes copies à ranger (D-168) : celles du profil ouvert, plus celles de l'ordinateur
    (corbeille, ancien dossier data/). Rien n'est fait ici."""
    _profile_or_403(request, profile_id, "voir ses anciennes copies")
    current = _current(request)
    return {
        "items": [item.public() for item in menage.inventory(current)],
        "reminders": menage.reminders(current=current),
    }


@router.post("/api/profiles/{profile_id}/copies/forget")
def forget_copy_folder(profile_id: str, body: CopyFolderIn, request: Request) -> dict:
    """Ne plus vérifier un ancien dossier de copie injoignable (D-183). Rien n'y est touché."""
    _profile_or_403(request, profile_id, "oublier un ancien dossier de copie")
    if not _current(request).encrypted:  # le rappel n'est montré qu'à un profil chiffré
        raise HTTPException(403, "Seul un profil chiffré peut oublier un ancien dossier de copie.")
    try:
        menage.forget_folder(body.id)
    except menage.MenageError as err:
        raise HTTPException(400, str(err)) from err
    return {"reminders": menage.reminders(current=_current(request))}


@router.post("/api/profiles/{profile_id}/copies")
def tidy_copies(profile_id: str, body: CopiesIn, request: Request) -> dict:
    """Rechiffre ou supprime les copies choisies dans la liste, avec l'accord de la personne :
    la page le demande avant d'envoyer. Seuls des éléments de la liste refaite ici sont touchés."""
    _profile_or_403(request, profile_id, "ranger ses anciennes copies")
    current = _current(request)
    try:
        result = menage.apply(current, body.ids, body.action, body.code)
    except menage.MenageError as err:
        raise HTTPException(400, str(err)) from err
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    result["items"] = [item.public() for item in menage.inventory(current)]
    result["reminders"] = menage.reminders(current=current)
    return result


def _profile_or_403(request: Request, profile_id: str, action: str) -> None:
    current = _current(request)
    if current is None or current.id != profile_id:
        raise HTTPException(403, f"Seul le profil ouvert peut {action}.")


@router.get("/api/profiles/{profile_id}/export")
def export_profile(profile_id: str, request: Request) -> Response:
    """Copie de la base de son propre profil, téléchargée par le navigateur : elle reste sur la
    machine tant que la personne ne la déplace pas. Jamais celle d'un autre profil."""
    _profile_or_403(request, profile_id, "exporter ses données")
    try:
        data, encrypted = profiles.export(profile_id)
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    # Profil chiffré (D-168) : base chiffrée et ses enveloppes, un fichier qui n'est plus un .db.
    suffix = profiles.EXPORT_SUFFIX if encrypted else ".db"
    name = f"patrimoine-{profile_id}-{date.today().isoformat()}{suffix}"
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/api/profiles/restore", status_code=201)
async def restore_profile(request: Request, response: Response, name: str = Query(max_length=40)):
    """Nouveau profil à partir d'une base exportée (corps de la requête = le fichier .db),
    vérifiée avant d'être acceptée (D-098). Jamais par-dessus un profil existant.

    Fichier chiffré (D-168) : mot de passe ou clé de secours dans l'en-tête X-Restore-Secret,
    nouveau mot de passe dans X-Restore-New-Password, encodés comme une adresse
    (encodeURIComponent). Des en-têtes, pas l'adresse : celle-ci peut finir dans un journal.
    Réponse 400 avec l'en-tête X-Restore (« secret », « new-password ») : ce qui manque."""
    if os.environ.get("PATRIMOINE_DB"):
        raise HTTPException(409, "Les profils sont désactivés sur cette installation.")
    too_big = "Fichier trop gros pour une base de l'app."
    data = await body_up_to(request, profiles.RESTORE_MAX_BYTES, too_big)
    secret = _secret_header(request, "x-restore-secret")
    new_password = _secret_header(request, "x-restore-new-password")
    first = not profiles.enabled()
    try:
        profile, recovery = await run_in_threadpool(
            profiles.restore, name, data, secret, new_password
        )
    except profiles.SecretRequired as err:
        raise HTTPException(400, str(err), headers={"X-Restore": err.need}) from err
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    if first:
        _open_first(response)
    out = profile.public()
    if recovery is not None:  # copie rechiffrée (D-168) : clé de secours montrée ici seulement
        out["recovery_key"] = recovery
    elif data.startswith(profiles.EXPORT_MAGIC):  # clé de secours du jour de l'export (D-184)
        out["recovery_from_export"] = True
    return out


def _secret_header(request: Request, name: str) -> str:
    raw = request.headers.get(name, "")
    try:
        value = unquote(raw, errors="strict")
    except UnicodeDecodeError as err:
        raise HTTPException(400, "Mot de passe ou clé de secours mal transmis.") from err
    if len(raw) > 12 * SECRET_MAX:  # un caractère encodé : 4 octets au plus, %XX chacun
        raise HTTPException(400, "Mot de passe ou clé de secours trop long.")
    if len(value) > SECRET_MAX:
        raise HTTPException(400, "Mot de passe ou clé de secours trop long.")
    return value


@router.delete("/api/profiles/{profile_id}", status_code=204)
def delete_profile(
    profile_id: str, body: ProfileDeleteIn, request: Request, response: Response
) -> None:
    """Supprimer un profil : nom retapé et code demandés ; sauvegarde puis corbeille (D-098)."""
    current = _current(request)
    try:
        profiles.delete(profile_id, body.confirm, body.code)
    except profiles.ProfileError as err:
        raise _profile_error(err) from err
    if current is not None and current.id == profile_id:
        response.delete_cookie(SESSION_COOKIE, path="/")
