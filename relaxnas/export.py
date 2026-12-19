"""Export de l'instantané de configuration en JSON."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def snapshot_filename(host: str, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    safe_host = host.replace(":", "-").replace("/", "-")
    return f"relaxnas_snapshot_{safe_host}_{stamp}.json"


def save_snapshot(snapshot: dict, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    snapshot.setdefault("meta", {})["exported_at"] = datetime.now(timezone.utc).isoformat()
    path = output_dir / snapshot_filename(snapshot["meta"].get("host", "nas"))
    path.write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )
    return path
