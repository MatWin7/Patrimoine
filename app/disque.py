"""État du chiffrement du disque (D-169) : lu seulement sur Mac (FileVault), où `fdesetup status`
répond sans droits particuliers. Sous Windows, l'état de BitLocker ou du « Chiffrement de
l'appareil » demande des droits d'administrateur : l'app ne le lit pas et renvoie « inconnu »
(None) plutôt que de deviner. Sous WSL, le disque est celui de
Windows. Aucune sortie du programme : ni chemin, ni nom, ni réseau."""

import subprocess
import sys

FDESETUP = "/usr/bin/fdesetup"


WINDOWS_11_BUILD = 22000  # Windows 11 s'annonce encore « 10.0 » : seul ce numéro les distingue


def platform_name(platform: str | None = None, wsl: bool | None = None) -> str:
    platform = platform or sys.platform
    if platform == "darwin":
        return "mac"
    if platform.startswith("win"):
        return "windows"
    if platform.startswith("linux"):
        if wsl is None:
            from app.launcher import is_wsl

            wsl = is_wsl()
        return "wsl" if wsl else "linux"
    return "autre"


def filevault(run=subprocess.run) -> bool | None:
    """True : FileVault actif ; False : inactif ; None : on ne sait pas (chiffrement en cours,
    commande absente ou qui échoue)."""
    try:
        done = run([FDESETUP, "status"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (done.stdout or "").lower()
    if "filevault is on" in text and "in progress" not in text:
        return True
    if "filevault is off" in text and "in progress" not in text:
        return False
    return None


def guides(name: str, build: int | None = None) -> list[str]:
    """Explications à montrer pour chiffrer le disque (D-192) ; liste vide (système
    inconnu) : toutes. La version de Windows ne se lit pas depuis WSL : ses deux guides."""
    if name == "windows" and build is None and hasattr(sys, "getwindowsversion"):
        build = sys.getwindowsversion().build
    if name in ("windows", "wsl"):
        if name == "wsl" or build is None:
            return ["windows-11", "windows-10"]
        return ["windows-11" if build >= WINDOWS_11_BUILD else "windows-10"]
    return [name] if name in ("mac", "linux") else []


def status(
    platform: str | None = None,
    run=subprocess.run,
    wsl: bool | None = None,
    build: int | None = None,
) -> dict:
    name = platform_name(platform, wsl)
    return {
        "platform": name,
        "encrypted": filevault(run) if name == "mac" else None,
        "guides": guides(name, build),
    }
