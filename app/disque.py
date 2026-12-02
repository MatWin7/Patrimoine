"""État du chiffrement du disque (D-169) : lu seulement sur Mac (FileVault), où `fdesetup status`
répond sans droits particuliers. Sous Windows, l'état de BitLocker ou du « Chiffrement de
l'appareil » demande des droits d'administrateur : l'app ne le lit pas et renvoie « inconnu »
(None) plutôt que de deviner. Aucune sortie du programme : ni chemin, ni nom, ni réseau."""

import subprocess
import sys

FDESETUP = "/usr/bin/fdesetup"


def platform_name(platform: str | None = None) -> str:
    platform = platform or sys.platform
    if platform == "darwin":
        return "mac"
    if platform.startswith("win"):
        return "windows"
    if platform.startswith("linux"):
        return "linux"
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


def status(platform: str | None = None, run=subprocess.run) -> dict:
    name = platform_name(platform)
    return {"platform": name, "encrypted": filevault(run) if name == "mac" else None}
