"""Fichiers réservés au compte qui lance l'app (D-183).

Sous Linux, WSL et macOS, un fichier neuf est souvent lisible par les autres comptes de
l'ordinateur (droits 0644). Ici, il naît réservé (0600), avant d'y écrire quoi que ce soit.
Sous Windows, les droits viennent du dossier : celui du compte protège déjà (D-138), et ces
fonctions n'y changent rien.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

FILE_MODE, FOLDER_MODE = 0o600, 0o700
_OTHERS = 0o077  # droits du groupe et des autres comptes


def create(path: Path) -> None:
    """Crée `path`, vide et réservé, s'il n'existe pas ; un fichier existant n'est pas touché."""
    try:
        path.touch(mode=FILE_MODE, exist_ok=False)
    except FileExistsError:
        pass


def copy(source: Path, target: Path) -> None:
    """Copie le contenu et la date dans un fichier réservé, jamais lisible par un autre compte,
    même un instant."""
    create(target)
    restrict(target)  # fichier déjà là : resserré avant d'y écrire
    shutil.copyfile(source, target)
    stat = source.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def restrict(path: Path) -> bool:
    """Réserve un fichier ou un dossier existant. Faux si d'autres comptes gardent un accès :
    disque qui ne connaît pas ces droits (exFAT, disque Windows vu de WSL), autre propriétaire."""
    if sys.platform == "win32" or path.is_symlink():
        return True
    try:
        if path.stat().st_mode & _OTHERS:
            path.chmod(FOLDER_MODE if path.is_dir() else FILE_MODE)
        return not path.stat().st_mode & _OTHERS
    except FileNotFoundError:
        return True  # disparu entre-temps (fichier provisoire) : rien à protéger
    except OSError:
        return False
