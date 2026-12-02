"""Patrimoine.exe et Patrimoine.app sans console (D-126, D-137) : journal local et message
d'erreur à l'écran.

Lancé par Patrimoine.exe, le programme n'a pas de fenêtre noire : sys.stdout et sys.stderr
valent None. Patrimoine.app ouverte depuis le Finder ou le Dock écrit dans le vide (/dev/null).
Les messages du lanceur (dossier des données, bases, sauvegardes) et ceux du serveur vont alors
dans un journal, un simple fichier texte dans le dossier de données par défaut de l'utilisateur.
Il n'en sort jamais (règle 2) et ne contient aucun montant : les messages n'affichent que des
chemins, des nombres d'opérations et des erreurs.

Filtré comme le diagnostic (D-167, D-132) : une erreur y est réduite à son type et aux lignes de
app/ (son message peut citer une valeur, un nom d'actif, un chemin), le dossier personnel est
écrit « ~ » et un ticket d'entrée n'y est jamais recopié. Le filtre s'applique à tout ce qui
passe par stdout et stderr : messages de l'app, journaux d'uvicorn et de pywebview, erreurs
non rattrapées des fils.

Une erreur qui empêche le démarrage (dossier des données introuvable, base plus récente que
l'app...) serait sinon invisible : elle est montrée dans une boîte de dialogue (Windows, macOS).
"""

from __future__ import annotations

import copy
import io
import logging
import re
import subprocess
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path
from typing import IO, Any

LOG_NAME = "journal.txt"
OLD_LOG_NAME = "journal-precedent.txt"
MAX_LOG_BYTES = 1_000_000  # au-delà, le journal repart de zéro (l'ancien est gardé à côté)


def needs_log() -> bool:
    """Vrai sans console : print() n'afficherait rien nulle part. Patrimoine.exe n'a pas de
    sortie ; Patrimoine.app en a une, mais vers le vide, sauf lancée depuis un Terminal."""
    if sys.stdout is None or sys.stderr is None:
        return True
    return is_mac_app() and not _is_terminal(sys.stdout)


def is_mac_app() -> bool:
    """Patrimoine.app (PyInstaller sous macOS), pas `python -m app`."""
    return sys.platform == "darwin" and bool(getattr(sys, "frozen", False))


def _is_terminal(stream: IO[str]) -> bool:
    try:
        return stream.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def open_log(folder: Path) -> IO[str]:
    """Journal ouvert en ajout. Trop gros, il est d'abord mis de côté ; s'il est ouvert par une
    instance déjà lancée, Windows refuse le renommage et l'on écrit simplement à la suite."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        folder.chmod(0o700)  # comme le dossier des données : lisible par le seul utilisateur
    path = folder / LOG_NAME
    try:
        if path.stat().st_size > MAX_LOG_BYTES:
            path.replace(folder / OLD_LOG_NAME)
    except OSError:
        pass
    # Ligne par ligne (buffering=1) : un arrêt brutal ne perd pas les derniers messages.
    return open(path, "a", encoding="utf-8", errors="replace", buffering=1)


# --- Filtre du journal (D-167) -----------------------------------------------------------------

# Début d'une trace, groupes d'erreurs compris (« + Exception Group Traceback ... », « | »).
TRACEBACK_START = re.compile(r"[\s|+-]*(?:Exception Group )?Traceback \(most recent call last\):")
CHAIN_LINES = (
    "During handling of the above exception, another exception occurred:",
    "The above exception was the direct cause of the following exception:",
)
GROUP_PREFIX = re.compile(r"[\s|+-]*")  # marge des groupes d'erreurs
FILE_LINE = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<name>.+)')
# Type d'une erreur dans un groupe (ligne en retrait) : un nom d'erreur reconnaissable.
INNER_EXCEPTION = re.compile(
    r"(?P<kind>[A-Za-z_][\w.]*(?:Error|Exception|Group|Warning|Exit|Interrupt|Operation))(?::.*)?"
)
# Lignes connues qui reprennent après une trace : tout le reste, jusqu'à elles, est retiré
# (suite d'un message sur plusieurs lignes, notes ajoutées par add_note).
KNOWN_LINE = re.compile(
    r"(?:--- |INFO:|WARNING:|ERROR:|DEBUG:|CRITICAL:|\[pywebview\]|Patrimoine )"
)
EXCEPTION_LINE = re.compile(r"(?P<kind>[A-Za-z_][\w.]*)(?::.*)?")
TICKET = re.compile(r"(ticket=)[\w-]+")
APP_ROOT = Path(__file__).resolve().parent
HIDDEN = "  (message de l'erreur non recopié dans le journal)"


def safe_error(exc: BaseException) -> str:
    """Une erreur comme le diagnostic la montre : type et lignes de app/, jamais le message."""
    try:
        from app.diagnostic import describe_error

        kind, frames = describe_error(exc)
    except Exception:  # noqa: BLE001 : le journal ne doit jamais empêcher l'app de tourner
        kind, frames = type(exc).__name__, ()
    return f"{kind}" + "".join(f"\n  à {frame}" for frame in frames)


class LogFilter(io.TextIOBase):
    """Flux texte qui écrit dans le journal ligne par ligne, après filtrage.

    Une trace Python (« Traceback ... ») garde ses lignes de app/ et le type de l'erreur ; les
    lignes de code, les chemins des bibliothèques et le message sont retirés. Les autres
    lignes passent, avec le dossier personnel remplacé par « ~ » et les tickets masqués."""

    def __init__(self, target: IO[str], home: str | None = None) -> None:
        super().__init__()
        self.target = target
        self.home = home if home is not None else str(Path.home())
        self._pending = ""
        self._state = "text"  # « trace » : dans une trace ; « apres » : après son type
        self._lock = threading.Lock()

    def writable(self) -> bool:
        return True

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return getattr(self.target, "encoding", "utf-8")

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:
        return self.target.fileno()

    def write(self, text: str) -> int:
        with self._lock:
            self._pending += text
            *lines, self._pending = self._pending.split("\n")
            for line in lines:
                out = self._filter(line)
                if out is not None:
                    self.target.write(out + "\n")
        return len(text)

    def flush(self) -> None:
        if not self.target.closed:
            self.target.flush()

    def close(self) -> None:
        with self._lock:
            if self._pending:
                out = self._filter(self._pending)
                self._pending = ""
                if out is not None:
                    self.target.write(out + "\n")
        self.target.close()
        super().close()

    def _clean(self, line: str) -> str:
        if self.home and len(self.home) > 1:
            line = line.replace(self.home, "~")
        return TICKET.sub(r"\1…", line)

    def _app_frame(self, path: str, line: str, name: str) -> str | None:
        try:
            relative = Path(path).resolve().relative_to(APP_ROOT)
        except (ValueError, OSError):
            return None
        return f"  à app/{relative.as_posix()}:{line} ({name})"

    def _filter(self, line: str) -> str | None:
        """Ligne à écrire, ou None pour la retirer."""
        bare = line.rstrip("\r")
        if TRACEBACK_START.fullmatch(bare):
            self._state = "trace"
            return (
                None if "|" in bare else "Trace (lignes de l'app seulement) :"
            )  # « | » : imbriquée
        if self._state == "text":
            return self._clean(bare)
        if KNOWN_LINE.match(bare):  # le journal reprend
            self._state = "text"
            return self._clean(bare)
        if bare in CHAIN_LINES:
            self._state = "trace"
            return bare
        if self._state == "apres" or not bare:
            return None  # suite du message : retirée
        if bare[:1].isspace() or bare[:1] in ("|", "+"):  # dans la trace, ou dans un groupe
            inner = GROUP_PREFIX.sub("", bare, count=1)
            if match := FILE_LINE.fullmatch(inner):
                return self._app_frame(*match.group("path", "line", "name"))
            if match := INNER_EXCEPTION.fullmatch(inner):
                return f"  {match.group('kind')}"
            return None  # ligne de code, message d'une erreur du groupe
        self._state = "apres"  # ligne du type de l'erreur
        match = EXCEPTION_LINE.fullmatch(bare)
        kind = match.group("kind") if match else "Erreur"
        return f"{kind}\n{HIDDEN}" if kind != bare else kind


class JournalFormatter(logging.Formatter):
    """Journaux d'uvicorn dans le journal : une erreur réduite comme dans le diagnostic."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.pop("use_colors", None)
        super().__init__(*args, **kwargs)

    def formatException(self, ei: Any) -> str:  # noqa: N802 : nom imposé par logging
        exc = ei[1] if isinstance(ei, tuple) else None
        return safe_error(exc) if isinstance(exc, BaseException) else ""

    def formatStack(self, stack_info: str) -> str:  # noqa: N802 : nom imposé par logging
        return ""


_journal: Path | None = None


def journal() -> Path | None:
    """Chemin du journal si stdout et stderr y sont envoyés (pas de console)."""
    return _journal


def uvicorn_log_config() -> dict[str, Any]:
    """Configuration des journaux d'uvicorn : celle par défaut, mais sans console les erreurs
    passent par JournalFormatter (D-167)."""
    from uvicorn.config import LOGGING_CONFIG

    config = copy.deepcopy(LOGGING_CONFIG)
    if _journal is not None:  # journal « uvicorn.error » ; celui des accès n'a pas d'erreur
        config["formatters"]["default"] = {
            "()": "app.console.JournalFormatter",
            "fmt": "%(levelname)s: %(message)s",
        }
    return config


def print_error(exc: BaseException, where: str) -> None:
    """Erreur imprévue écrite sans son message (journal) ; la trace complète en console."""
    if _journal is None:
        print(f"Erreur imprévue ({where}) :")
        traceback.print_exception(exc)
    else:
        print(f"Erreur imprévue ({where}) : {safe_error(exc)}")


def _threads_hook(args: threading.ExceptHookArgs) -> None:
    if args.exc_value is not None:
        name = args.thread.name if args.thread else "?"
        print_error(args.exc_value, f"fil {name}")


def redirect_to_log(folder: Path, version: str) -> Path | None:
    """Sans console, envoie stdout et stderr dans le journal, filtré. Renvoie son chemin (None
    si une console existe, ou si le journal ne peut pas être ouvert : l'app démarre quand même)."""
    global _journal
    if not needs_log():
        return None
    try:
        stream = LogFilter(open_log(folder))
    except OSError:
        return None
    sys.stdout = sys.stderr = stream
    _journal = folder / LOG_NAME
    sys.excepthook = lambda kind, value, tb: print_error(value, "lancement")
    threading.excepthook = _threads_hook
    print(f"--- {datetime.now():%Y-%m-%d %H:%M:%S} · Patrimoine {version} ---")
    return _journal


def startup_error_text(errors: list[str], log: Path | None) -> str:
    """Texte de la boîte de dialogue : les erreurs, puis où lire le journal."""
    lines = ["Patrimoine n'a pas pu démarrer.", "", *errors]
    if log is not None:
        lines += ["", f"Détails : {log}"]
    return "\n".join(lines)


# AppleScript de la boîte d'erreur macOS : le texte arrive en argument (argv), jamais collé
# dans le script, pour qu'aucun caractère du message ne puisse en changer le sens.
MAC_ALERT_SCRIPT = (
    "on run argv",
    'display alert "Patrimoine" message (item 1 of argv) as critical buttons {"OK"}',
    "end run",
)


def mac_alert_command(text: str) -> list[str]:
    command = ["/usr/bin/osascript"]
    for line in MAC_ALERT_SCRIPT:
        command += ["-e", line]
    return [*command, text]


def alert(text: str) -> bool:
    """Boîte de dialogue « erreur » de Windows ou de macOS (rien ailleurs). False si elle n'a
    pas pu s'afficher. MessageBoxW et osascript font partie du système : aucune dépendance."""
    if sys.platform == "darwin":
        try:
            done = subprocess.run(mac_alert_command(text), check=False, timeout=600)
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        style = 0x10 | 0x40000  # MB_ICONERROR | MB_TOPMOST : icône d'erreur, au premier plan
        ctypes.windll.user32.MessageBoxW(None, text, "Patrimoine", style)
    except (AttributeError, OSError):
        return False
    return True
