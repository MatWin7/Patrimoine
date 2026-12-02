"""Jeton de lancement (D-167) : seule la page ouverte par l'app peut parler à son serveur.

Le serveur écoute sur 127.0.0.1 (règle 6), une adresse commune à toutes les sessions du même
ordinateur : une autre session Windows ou macOS, ou n'importe quel programme local, pouvait
appeler l'API et ouvrir un profil sans code. Le contrôle du nom de site et de l'origine (D-039,
D-080) arrête une page web piégée, pas un programme local qui forge ses en-têtes.

À chaque lancement, l'app tire un secret au hasard, connu d'elle seule :
- la fenêtre (ou le navigateur) qu'elle ouvre reçoit un ticket à usage unique dans l'adresse
  /entree?ticket=... ; le serveur l'échange contre un cookie HttpOnly qui porte le secret ;
- le lanceur suivant (second double-clic) lit le secret dans le fichier du port, rangé dans le
  dossier des données (lisible par le seul utilisateur), et l'envoie en en-tête ;
- toute autre requête vers l'API ou la page reçoit un refus.

Un ticket expire vite et ne sert qu'une fois : vu plus tard (historique du navigateur, ligne de
commande du navigateur), il ne vaut plus rien. Le secret change à chaque lancement.
"""

from __future__ import annotations

import secrets
import threading
import time
from urllib.parse import urlencode

COOKIE = "patrimoine_acces"  # suivi du port : voir cookie_name
HEADER = "x-patrimoine-acces"  # lanceur suivant, essais de la CI
ENTRY_PATH = "/entree"
WINDOW_MARK = "fenetre"  # même marqueur que app/window.py : la page sait qu'elle est la fenêtre
TICKET_SECONDS = 120  # le temps que la fenêtre ou le navigateur s'ouvre, même lentement
MAX_TICKETS = 20  # tickets en attente au plus : un appel répété n'en accumule pas sans fin

_lock = threading.Lock()
# Fermé d'office : sans lanceur (essais, `uvicorn app.main:app`), un secret existe aussi et
# rien n'est ouvert. Les tests ouvrent l'accès eux-mêmes (tests/conftest.py, disable()).
_secret: str | None = secrets.token_urlsafe(32)
_tickets: dict[str, int] = {}  # ticket -> échéance (time.monotonic_ns)
_cookie_seen = False  # une requête est venue avec le bon cookie (essai de la fenêtre en CI)


def cookie_name(port: int | None) -> str:
    """Nom du cookie, propre au port : un navigateur range les cookies de localhost sans tenir
    compte du port, et la démo lancée à côté (autre port) écraserait sinon celui de l'app."""
    return f"{COOKIE}_{port}" if port else COOKIE


def start() -> str:
    """Nouveau secret pour ce lancement ; les tickets d'avant ne valent plus rien."""
    global _secret, _cookie_seen
    with _lock:
        _secret = secrets.token_urlsafe(32)
        _tickets.clear()
        _cookie_seen = False
        return _secret


def disable() -> None:
    """Accès ouvert à toute requête locale : tests et instantané de l'API seulement."""
    global _secret, _cookie_seen
    with _lock:
        _secret = None
        _tickets.clear()
        _cookie_seen = False


def enabled() -> bool:
    return _secret is not None


def secret() -> str | None:
    return _secret


def _same(value: str, expected: str) -> bool:
    """Comparaison en temps constant ; un texte non ASCII (en-tête décodé en latin-1, adresse
    piégée) est refusé d'emblée : compare_digest lèverait une erreur, donc une réponse 500."""
    return value.isascii() and secrets.compare_digest(value, expected)


def new_ticket() -> str:
    """Ticket à usage unique, valable TICKET_SECONDS, pour ouvrir la page une fois."""
    ticket = secrets.token_urlsafe(24)
    now = time.monotonic_ns()
    with _lock:
        for old in [t for t, end in _tickets.items() if end <= now]:
            del _tickets[old]
        while len(_tickets) >= MAX_TICKETS:
            del _tickets[next(iter(_tickets))]  # le plus ancien
        _tickets[ticket] = now + TICKET_SECONDS * 1_000_000_000
    return ticket


def use_ticket(ticket: str | None) -> bool:
    """Vrai une seule fois pour un ticket valable ; il est retiré dans tous les cas."""
    if not ticket:
        return False
    with _lock:
        end = None
        for known in list(_tickets):
            if _same(ticket, known):
                end = _tickets.pop(known)
                break
    return end is not None and end > time.monotonic_ns()


def granted(cookie: str | None, header: str | None) -> bool:
    """La requête porte-t-elle le secret de ce lancement (cookie de la page ou en-tête) ?"""
    global _cookie_seen
    current = _secret
    if current is None:
        return True
    if cookie and _same(cookie, current):
        _cookie_seen = True
        return True
    return bool(header) and _same(header, current)


def cookie_seen() -> bool:
    """Une requête de la page est arrivée avec le cookie : la fenêtre a bien franchi l'entrée."""
    return _cookie_seen


def entry_url(base_url: str, window: bool = False) -> str:
    """Adresse à ouvrir : /entree avec un ticket neuf, et le marqueur de la fenêtre au besoin.
    Accès ouvert (tests) : l'adresse de la page, sans ticket."""
    base = base_url.rstrip("/")
    if not enabled():
        return f"{base}/?{WINDOW_MARK}" if window else f"{base}/"
    query = {"ticket": new_ticket()}
    if window:
        query[WINDOW_MARK] = "1"
    return f"{base}{ENTRY_PATH}?{urlencode(query)}"
