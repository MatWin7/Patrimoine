"""Lanceur multiplateforme (D-118) : Windows, macOS et Linux, avec ou sans WSL.

`python -m app` choisit un port libre (8000 de préférence), refuse un second lancement sur les
mêmes données (il ramène alors l'app déjà ouverte), ouvre la fenêtre d'application (D-125) ou
à défaut le navigateur une fois le serveur prêt, et s'arrête proprement (fenêtre fermée ou
Ctrl+C : fin de la sauvegarde en cours, fichiers de lancement retirés). Le serveur reste lié à
127.0.0.1 (règle 6) : rien ici ne l'expose au réseau.
"""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import IO

HOST = "127.0.0.1"  # jamais toutes les interfaces : joignable depuis cette machine seule
HOST_V6 = "::1"  # l'autre adresse que désigne « localhost » : réservée, jamais servie (D-180)
# Nom donné à la page. macOS ne refuse pas une connexion vers un port réservé, il la laisse
# attendre : la page y prend l'adresse IPv4, sans passer par « localhost » ni par ::1 (D-182).
PAGE_HOST = HOST if sys.platform == "darwin" else "localhost"
DEFAULT_PORT = 8000
PORT_RANGE = range(8000, 8020)  # ports essayés dans l'ordre, après le dernier utilisé
APP_ID = "patrimoine"  # renvoyé par /api/health : reconnaître notre app, pas un autre service
# Durées en millisecondes entières (le code n'a aucun float, règle 7 vérifiée par un test).
POLL_MS = 100
TICKET_FORM = re.compile(r"[A-Za-z0-9_-]{16,100}")  # ticket renvoyé par l'instance (D-167)


# --- Verrou : une seule instance par jeu de données -------------------------------------------
# Un fichier verrouillé par le système (flock sous Linux et macOS, msvcrt sous Windows) : si
# l'app s'arrête mal (fenêtre fermée, coupure), le système relâche le verrou tout seul, il n'y a
# jamais de verrou « fantôme » à effacer à la main. Le port est écrit dans un fichier à côté :
# sous Windows, un octet verrouillé ne peut pas être lu par un autre processus.


class InstanceLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.port_file = path.with_name(path.name + ".port")
        self._handle: IO[bytes] | None = None

    def acquire(self) -> bool:
        """Prend le verrou sans attendre ; False si une autre instance le tient."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")  # gardé ouvert tant que l'app tourne
        try:
            _lock(handle)
        except OSError:
            handle.close()
            return False
        self._handle = handle
        return True

    def release(self, forget_port: bool = True) -> None:
        if self._handle is None:
            return
        if forget_port:
            self.port_file.unlink(missing_ok=True)
        try:
            _unlock(self._handle)
        finally:
            self._handle.close()
            self._handle = None

    def write_port(self, port: int, secret: str | None = None) -> None:
        """Port et secret du lancement (D-167), pour le lanceur suivant du même utilisateur.
        Fichier créé lisible par lui seul (0600 hors Windows ; sous Windows, le dossier des
        données de l'utilisateur est déjà fermé aux autres comptes)."""
        data = {"port": port, "pid": os.getpid()}
        if secret:
            data["secret"] = secret
        self.port_file.touch(mode=0o600)  # créé réservé à l'utilisateur, avant d'y écrire
        if sys.platform != "win32":
            self.port_file.chmod(0o600)  # fichier resté d'un ancien lancement
        self.port_file.write_text(json.dumps(data), encoding="utf-8")

    def _read(self) -> dict:
        try:
            data = json.loads(self.port_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def read(self) -> tuple[int | None, str | None]:
        """Port et secret de l'instance en cours, lus ensemble : deux lectures séparées pourraient
        associer le port d'un lancement au secret d'un autre (D-180). Secret None pour une
        version d'avant D-167."""
        data = self._read()
        port, secret = data.get("port"), data.get("secret")
        return (
            port if isinstance(port, int) and 0 < port < 65536 else None,
            secret if isinstance(secret, str) and 0 < len(secret) <= 200 else None,
        )

    def read_port(self) -> int | None:
        return self.read()[0]

    def read_secret(self) -> str | None:
        return self.read()[1]

    def take_last_port(self) -> int | None:
        """Verrou pris : port du lancement précédent s'il s'est mal arrêté, et fichier retiré.
        Un second lancement ne peut donc lire que ce que l'instance en cours a écrit (D-180)."""
        port = self.read_port()
        try:
            self.port_file.unlink(missing_ok=True)
        except OSError:
            pass  # Windows : un second lancement le lit à cet instant ; write_port le réécrira
        return port


if sys.platform == "win32":
    import msvcrt

    def _lock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)  # OSError si déjà pris

    def _unlock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # OSError si déjà pris

    def _unlock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def lock_path(data_dir: Path, forced_db: str | None) -> Path:
    """Verrou des données lancées : PATRIMOINE_DB a le sien (la démo peut tourner à côté de la
    vraie base), sinon un seul pour data/ (tous les profils sont servis par la même instance)."""
    if forced_db:
        db = Path(forced_db)
        return db.with_name(db.name + ".lancement")
    return data_dir / "lancement.lock"


# --- Port -------------------------------------------------------------------------------------


def candidate_ports(last: int | None) -> list[int]:
    """Dernier port utilisé d'abord, puis 8000 et les suivants. Garder le même port compte : le
    navigateur range les réglages de la page (ordre des onglets, tris) par adresse, port compris."""
    ports = [last] if last else []
    return ports + [p for p in PORT_RANGE if p != last]


class _ServerSocket(socket.socket):
    """Socket du serveur ; la réservation du même port sur ::1 vit et se ferme avec lui."""

    reserved: socket.socket | None = None

    def close(self) -> None:
        if self.reserved is not None:
            self.reserved.close()
        super().close()


# Ordinateur sans IPv6 : ::1 n'existe pas, personne ne peut donc y écouter.
NO_IPV6 = {errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL, errno.EPROTONOSUPPORT}


def reserve_v6(port: int) -> socket.socket | None:
    """Réserve le port sur ::1 sans y écouter (D-180) : la page s'ouvre sur « localhost », qui
    désigne aussi ::1. Port déjà pris là-bas : OSError, le lanceur passe au port suivant. Pas de
    SO_REUSEADDR, qui laisserait un autre programme prendre une adresse réservée sans écoute."""
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    except OSError as err:
        if err.errno in NO_IPV6:
            return None
        raise
    try:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((HOST_V6, port))
    except OSError as err:
        sock.close()
        if err.errno in NO_IPV6:
            return None
        raise
    return sock


def bind_socket(port: int) -> socket.socket:
    """Ouvre le port sur 127.0.0.1. Le socket est passé tel quel à uvicorn : pas d'écart entre
    « le port est libre » et « le serveur l'occupe » où un autre programme pourrait le prendre."""
    sock = _ServerSocket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            # Sous Windows, SO_REUSEADDR laisserait voler un port déjà occupé : l'inverse ici.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # relance immédiate
        sock.bind((HOST, port))
        if PAGE_HOST != HOST:
            sock.reserved = reserve_v6(sock.getsockname()[1])
        sock.listen(2048)
    except OSError:
        sock.close()
        raise
    return sock


def first_free_socket(ports: Iterable[int]) -> socket.socket:
    for port in ports:
        try:
            return bind_socket(port)
        except OSError:
            continue
    raise SystemExit(
        f"Aucun port libre entre {PORT_RANGE.start} et {PORT_RANGE.stop - 1} : "
        "fermer un programme qui les occupe."
    )


# --- Instance déjà ouverte --------------------------------------------------------------------


def url_for(port: int) -> str:
    """« localhost », accepté avec 127.0.0.1 (D-039). Le changer remet à zéro ce que le
    navigateur range par adresse ; ::1, l'autre sens de ce nom, est réservé (reserve_v6). Sous
    macOS, 127.0.0.1 (PAGE_HOST)."""
    return f"http://{PAGE_HOST}:{port}"


def is_patrimoine(port: int, timeout_ms: int = 1000) -> bool:
    """Le port répond-il, et est-ce bien Patrimoine ? (Requête locale seulement.)"""
    try:
        url = f"http://{HOST}:{port}/api/health"
        with urllib.request.urlopen(url, timeout=timeout_ms / 1000) as res:
            return json.loads(res.read().decode("utf-8")).get("app") == APP_ID
    except (OSError, ValueError, AttributeError):
        return False


def wait_for_instance(lock: InstanceLock, seconds: int = 30) -> tuple[int, str | None] | None:
    """Autre instance qui démarre peut-être encore : attendre qu'elle réponde. Renvoie son port
    et son secret, issus de la même lecture."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        port, secret = lock.read()
        if port is not None and is_patrimoine(port):
            return port, secret
        time.sleep(POLL_MS / 1000)
    return None


# --- Navigateur -------------------------------------------------------------------------------


def is_wsl() -> bool:
    if sys.platform != "linux":
        return False
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


def open_browser(url: str) -> bool:
    """Ouvre l'adresse dans le navigateur habituel. Sous WSL, celui de Windows (wslview, sinon
    explorer.exe) ; sous Linux sans écran, rien (le module webbrowser pourrait sinon lancer un
    navigateur texte dans le terminal). Renvoie False si rien n'a été ouvert."""
    if is_wsl():
        for command in ("wslview", "explorer.exe"):
            if shutil.which(command):
                # explorer.exe renvoie 1 même quand tout va bien : code de retour ignoré.
                subprocess.run([command, url], check=False, stdout=subprocess.DEVNULL)
                return True
        return False
    if sys.platform == "linux" and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        return False
    try:
        return webbrowser.open(url)
    except webbrowser.Error:
        return False


def show(url: str, browser: bool, opener: Callable[[str], bool] | None = None) -> None:
    if not (browser and (opener or open_browser)(url)):
        print(f"Ouvrir {url} dans le navigateur.")


# --- Affichage : fenêtre, navigateur ou rien --------------------------------------------------

WINDOW = "fenetre"  # par défaut : fenêtre d'application, le navigateur si elle est impossible
BROWSER = "navigateur"  # --navigateur : toujours le navigateur (conception, outils du développeur)
NOTHING = "aucun"  # --sans-navigateur : rien n'est ouvert, l'adresse est affichée
DISPLAYS = (WINDOW, BROWSER, NOTHING)


def choose_display(wanted: str) -> str:
    """Fenêtre demandée mais impossible ici (Linux, WSL, pywebview absent) : navigateur."""
    from app import window

    if wanted != WINDOW:
        return wanted
    reason = window.unavailable_reason(wsl=is_wsl())
    if reason is None:
        return WINDOW
    if sys.platform in ("win32", "darwin"):  # sous Linux, le navigateur est le mode normal
        print(f"Pas de fenêtre d'application ({reason}).")
    return BROWSER


def _post_local(port: int, path: str, secret: str | None, timeout_ms: int) -> dict:
    """POST vers l'instance déjà lancée (requête locale), avec le secret de son lancement."""
    from app import acces

    headers = {acces.HEADER: secret} if secret else {}
    request = urllib.request.Request(f"http://{HOST}:{port}{path}", method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout_ms / 1000) as res:
            data = json.loads(res.read().decode("utf-8"))
    except (OSError, ValueError, AttributeError):
        return {}
    return data if isinstance(data, dict) else {}


def focus_instance(port: int, secret: str | None = None, timeout_ms: int = 2000) -> bool:
    """Demande à l'instance déjà lancée de ramener sa fenêtre devant (requête locale)."""
    return _post_local(port, "/api/window/focus", secret, timeout_ms).get("focused") is True


def instance_entry_url(port: int, secret: str | None, timeout_ms: int = 2000) -> str:
    """Adresse d'entrée dans l'instance déjà lancée : un ticket neuf demandé avec le secret
    (D-167). Instance d'avant D-167 (pas de secret) : l'adresse simple, qu'elle accepte."""
    from app import acces

    if not secret:
        return url_for(port)
    ticket = _post_local(port, "/api/acces/ticket", secret, timeout_ms).get("ticket")
    if not isinstance(ticket, str) or not TICKET_FORM.fullmatch(ticket):
        return url_for(port)
    return f"{url_for(port)}{acces.ENTRY_PATH}?ticket={ticket}"


# --- Lancement --------------------------------------------------------------------------------

# Erreurs qui ont empêché le démarrage : sans console (Patrimoine.exe), elles sont montrées dans
# une boîte de dialogue en plus du journal (D-126).
startup_errors: list[str] = []


def fail(message: str) -> int:
    """Affiche une erreur de démarrage, la retient et renvoie le code de sortie 1."""
    print(message)
    startup_errors.append(message)
    return 1


def run(display: str = WINDOW) -> int:
    """Lancement complet. Renvoie le code de sortie du programme."""
    import uvicorn

    from app import acces, backup, console, datadir, migrate, profiles, window
    from app.config import FROZEN, load_dotenv, protect_env_file
    from app.db import describe
    from app.version import __version__

    load_dotenv()  # avant tout : PATRIMOINE_DB, PRICE_TTL_MINUTES... peuvent venir de .env
    if protect_env_file():  # clé CoinGecko éventuelle : lisible par le seul utilisateur (D-167)
        print("Fichier .env réservé à ton compte (droits 0600).")
    forced = os.environ.get("PATRIMOINE_DB")
    if not forced:
        datadir.ensure(profiles.DATA_DIR, profiles.DATA_ORIGIN)  # DataDirError : rien créé
    lock = InstanceLock(lock_path(profiles.DATA_DIR, forced))
    if not lock.acquire():
        running = wait_for_instance(lock)
        if running is None:
            return fail("Patrimoine est déjà lancé mais ne répond pas : fermer l'autre fenêtre.")
        port, secret = running
        if display != NOTHING and focus_instance(port, secret):
            print("Patrimoine est déjà ouvert : sa fenêtre est ramenée devant.")
            return 0
        print(f"Patrimoine tourne déjà : {url_for(port)}")
        show(instance_entry_url(port, secret), display != NOTHING)
        return 0

    last_port = lock.take_last_port()
    backups = BackupWorker(lambda: backup.daily(profiles.databases()))
    finished: list[bool] = []

    def finish() -> None:
        """Rangement final, une seule fois : en sortie normale, ou sous macOS quand l'app est
        quittée par Cmd+Q (window.watch_app_quit), où le `finally` ne tournerait pas."""
        if finished:
            return
        finished.append(True)
        backups.stop()  # une sauvegarde en cours va jusqu'au bout, au plus 30 s
        lock.release()
        print("Patrimoine arrêté.")

    try:
        if not forced:
            print(f"Dossier des données ({profiles.DATA_ORIGIN}) : {profiles.DATA_DIR}")
            for message in datadir.adopt_legacy(profiles.DATA_DIR):  # copie de l'ancien data/
                print(message)
            for message in datadir.protect(profiles.DATA_DIR):  # droits des fichiers (D-183)
                print(message)
        paths = profiles.databases()  # une base par profil (D-098), sinon la base unique
        try:  # schéma en retard : copie vérifiée puis mise à jour (D-120)
            for message in migrate.upgrade(paths, one_by_one=len(paths) > 1):
                print(message)
        except migrate.UpgradeError as err:
            return fail(str(err))
        for path in paths:
            print(describe(path))
        for message in backup.daily(paths):
            print(message)
        backups.start()

        sock = first_free_socket(candidate_ports(last_port))
        port = sock.getsockname()[1]
        # Secret de ce lancement (D-167) : donné à la fenêtre ou au navigateur ouvert ici, et au
        # lanceur suivant par le fichier du port. Toute autre requête locale est refusée.
        lock.write_port(port, acces.start())
        url = url_for(port)
        # Patrimoine.exe : pas une ligne par requête dans le journal, que personne ne lit (D-126).
        # Sans console, les erreurs du serveur y sont réduites au type et aux lignes de app/.
        config = uvicorn.Config(
            "app.main:app",
            host=HOST,
            port=port,
            access_log=not FROZEN,
            log_config=console.uvicorn_log_config(),
        )
        server = uvicorn.Server(config)
        display = choose_display(display)
        _exit_cleanly_on_sigterm()
        if display == WINDOW:
            print(f"Patrimoine {__version__} : {url} (fermer la fenêtre pour arrêter)")
            storage = window.storage_dir(profiles.DATA_DIR, forced)
            return _serve_with_window(server, sock, url, storage, profiles.DATA_DIR, finish)
        threading.Thread(
            target=_open_when_ready,
            args=(server, url, display == BROWSER),
            name="navigateur",
            daemon=True,
        ).start()
        print(f"Patrimoine {__version__} : {url} (Ctrl+C pour arrêter)")
        try:
            server.run(sockets=[sock])
        except KeyboardInterrupt:
            pass  # uvicorn a déjà fermé le serveur, puis relancé le Ctrl+C reçu
        return 0
    finally:
        finish()


def _exit_cleanly_on_sigterm() -> None:
    """Après un arrêt propre, uvicorn renvoie le signal reçu au processus. Pour SIGTERM (arrêt
    demandé par le système), le comportement par défaut tuerait l'app avant le rangement final :
    on le remplace par une sortie normale, qui passe par les `finally`."""
    if threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))


def _open_when_ready(server, url: str, browser: bool) -> None:
    """Une fois le serveur prêt : navigateur ouvert sur l'entrée, avec un ticket neuf (D-167).
    Sans navigateur (--sans-navigateur), l'adresse d'entrée est affichée."""
    from app import acces

    if not _wait_started(server):
        return
    entry = acces.entry_url(url)
    if browser:
        show(entry, True)
    else:
        print(
            f"Pour ouvrir la page : {entry} (une seule fois, dans les "
            f"{acces.TICKET_SECONDS // 60} minutes ; relancer Patrimoine en donne une autre)"
        )


def _wait_started(server, alive: Callable[[], bool] = lambda: True) -> bool:
    for _ in range(30_000 // POLL_MS):  # 30 s au plus
        if server.started:
            return True
        if server.should_exit or not alive():
            return False
        time.sleep(POLL_MS / 1000)
    return False


def _serve_with_window(
    server,
    sock: socket.socket,
    url: str,
    storage: Path,
    data_dir: Path,
    finish: Callable[[], None] = lambda: None,
) -> int:
    """Fenêtre au premier plan du programme : elle occupe le fil principal (exigence de macOS),
    le serveur tourne à côté. La fermer arrête le serveur. Si elle ne s'ouvre pas (moteur web
    absent), le navigateur prend le relais et le serveur tourne jusqu'au Ctrl+C."""
    from app import window

    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [sock]}, name="serveur", daemon=True
    )
    thread.start()  # hors du fil principal, uvicorn n'intercepte pas Ctrl+C : géré ici
    try:
        if not _wait_started(server, thread.is_alive):
            return fail("Le serveur n'a pas démarré.")
        try:

            def on_quit() -> None:  # macOS, Cmd+Q : le processus s'arrête juste après
                server.should_exit = True
                thread.join(10)
                finish()

            shown = window.run(
                url, storage, data_dir, open_in_browser=open_browser, on_quit=on_quit
            )
        except Exception as err:  # noqa: BLE001 : moteur web en panne, l'app reste utilisable
            from app import console, diagnostic

            console.print_error(err, "Fenêtre impossible")

            diagnostic.record(err, "ouverture de la fenêtre")
            shown = False
        if not shown:
            from app import acces

            print("Ouverture dans le navigateur (Ctrl+C pour arrêter).")
            show(acces.entry_url(url), True)  # ticket neuf : le navigateur n'a pas le cookie
            while thread.is_alive():
                thread.join(POLL_MS / 1000)
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        server.should_exit = True
        thread.join(10)


HOURLY = 3600  # secondes entre deux vérifications de la sauvegarde du jour (D-114)


class BackupWorker:
    """App laissée ouverte plusieurs jours : la sauvegarde du jour est quand même faite.

    Au plus une copie par jour et par base ; une heure sans changement ne coûte qu'un test.
    À l'arrêt, une sauvegarde commencée va jusqu'au bout au lieu d'être coupée net.
    """

    def __init__(self, job: Callable[[], list[str]], every: float = HOURLY) -> None:
        self.job = job
        self.every = every
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="sauvegarde", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: int = 30) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.wait(self.every):
            try:
                for message in self.job():
                    print(message)
            except Exception as err:  # noqa: BLE001 : ce fil ne doit jamais s'arrêter en silence
                print(f"Attention, sauvegarde automatique impossible : {err}")
                from app import diagnostic

                diagnostic.record(err, "sauvegarde de chaque heure")
