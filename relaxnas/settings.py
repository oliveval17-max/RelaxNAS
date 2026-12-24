"""Réglages de l'interface, gardés sur l'ordinateur (~/.relaxnas/reglages.json).

Rien de sensible ici : seulement des préférences d'affichage.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {"help_at_start": True}


def settings_path() -> Path:
    base = os.environ.get("RELAXNAS_HOME")
    return (Path(base) if base else Path.home() / ".relaxnas") / "reglages.json"


def load() -> dict[str, Any]:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {**DEFAULTS, **(data if isinstance(data, dict) else {})}


def save(**changes: Any) -> None:
    data = {**load(), **changes}
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass  # une préférence d'affichage ne doit jamais empêcher RelaxNAS de marcher
