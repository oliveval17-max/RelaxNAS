"""Points du bilan « vérifiés par moi » : ce que RelaxNAS ne peut pas lire, vérifié à la main.

Exemple : le pare-feu IPv6 de la box. Chaque vérification est gardée sur l'ordinateur,
pour un NAS donné, avec le texte exact du constat : si la situation change sur le NAS
(texte différent), la vérification ne s'applique plus et le point redevient orange.
Seuls les points « à améliorer » et « non vérifié » peuvent être marqués : un point
« risqué » doit être corrigé.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from .audit import Finding

CAN_VERIFY = ("warn", "unknown")


def store_path() -> Path:
    base = os.environ.get("RELAXNAS_HOME")
    return (Path(base) if base else Path.home() / ".relaxnas") / "verifications.json"


def nas_key(snapshot: dict[str, Any]) -> str:
    info = snapshot.get("dsm_info") or {}
    parts = [info.get("hostname") or (snapshot.get("meta") or {}).get("host") or "NAS",
             info.get("model") or "", info.get("serial") or ""]
    return "|".join(str(p) for p in parts)


def load() -> dict[str, dict[str, dict[str, str]]]:
    try:
        data = json.loads(store_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def mark(snapshot: dict[str, Any], finding: Finding) -> None:
    if finding.status not in CAN_VERIFY:
        raise ValueError("seuls les points « à améliorer » ou « non vérifié » peuvent être marqués")
    data = load()
    data.setdefault(nas_key(snapshot), {})[finding.id] = {
        "detail": finding.detail, "status": finding.status, "date": date.today().isoformat()}
    _save(data)


def unmark(snapshot: dict[str, Any], finding_id: str) -> None:
    data = load()
    if data.get(nas_key(snapshot), {}).pop(finding_id, None) is not None:
        _save(data)


def apply(snapshot: dict[str, Any], findings: Iterable[Finding]) -> list[Finding]:
    """Remplace par « vérifié par toi » les points marqués dont le constat n'a pas changé."""
    marks = load().get(nas_key(snapshot), {})
    result = []
    for finding in findings:
        saved = marks.get(finding.id)
        if (saved and finding.status in CAN_VERIFY and saved.get("detail") == finding.detail
                and saved.get("status") == finding.status):
            finding = replace(finding, status="verified", verified_on=saved.get("date", ""))
        result.append(finding)
    return result


def original(finding: Finding, snapshot: dict[str, Any]) -> str:
    """Statut d'avant la vérification (pour l'annuler)."""
    return load().get(nas_key(snapshot), {}).get(finding.id, {}).get("status", "warn")
