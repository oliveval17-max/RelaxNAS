"""Le dossier des fichiers de RelaxNAS : copies, journaux, comptes rendus, rapports.

Un seul endroit, toujours le même et facile à trouver : « RelaxNAS-fichiers », dans le dossier
personnel de l'ordinateur. Avant, ils allaient dans le dossier courant, imprévisible quand le
programme est lancé par un double-clic. Pas dans « Documents » : il est souvent synchronisé en
ligne (OneDrive), et ces fichiers contiennent les noms des comptes et des dossiers du NAS.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

NAME = "RelaxNAS-fichiers"


def files_dir() -> Path:
    """Chemin du dossier (pas encore créé)."""
    base = os.environ.get("RELAXNAS_HOME")  # utilisé par les tests
    return (Path(base) if base else Path.home()) / NAME


def ready() -> Path:
    """Le dossier, créé s'il manque ; lisible seulement par son propriétaire (Linux)."""
    path = files_dir()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def open_dir(path: Path) -> bool:
    """Ouvre le dossier dans l'explorateur de fichiers ; False si ce n'est pas possible."""
    try:
        if sys.platform == "win32":
            os.startfile(path)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True
