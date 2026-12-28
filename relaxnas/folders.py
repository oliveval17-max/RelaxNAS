"""Dossiers partagés (v0.4) : changements prévus, application sûre, retour arrière.

Même déroulé que pour les droits et les comptes : liste → confirmation → application un par
un → relecture avant (rien n'a changé dans DSM ?) et après chacun → arrêt au premier écart →
journal. Requêtes vérifiées sur le DS411 (DSM 6.2.4) avec --essai-dossiers.

Garde-fous propres aux dossiers : jamais de suppression, de renommage ni de chiffrement ;
un dossier créé n'est accessible qu'aux administrateurs (choix de DSM) : on choisit ensuite
qui y a accès dans « Droits des dossiers ».
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .dsm_client import SHARE_API, DsmClient, DsmError
from .envoi import ALREADY, MARKS, SENT_STATUSES, message, send_and_check
from .inventory import SESSION_ERRORS, SHARE_ADDITIONAL, listed

# Lettres (accents compris), chiffres, espace, point, tiret, tiret bas ; 32 caractères au plus.
NAME_RE = re.compile(r"^[^\W_][\w .-]{0,31}$")
RESERVED = ("homes", "home", "web", "photo", "music", "video", "surveillance", "netbackup",
            "usbshare", "satashare", "ipc$", "global", "printers", "print$")


@dataclass
class Folder:
    description: str = ""
    volume: str = ""
    recycle_bin: bool = True
    recycle_admin_only: bool = True
    hidden: bool = False


@dataclass
class FolderChange:
    action: str  # create, set
    name: str
    before: Folder | None
    after: Folder
    status: str = "prévu"
    read_back: Any = None
    error: str = ""
    rights: dict[str, dict[str, str]] = field(default_factory=dict)  # relus après création
    undo: bool = False  # retour arrière : si l'état voulu est déjà en place, rien à faire

    def label(self) -> str:
        if self.action == "create":
            return f"Nouveau dossier « {self.name} » sur {self.after.volume}"
        parts = []
        b, a = self.before, self.after
        if a.description != b.description:
            parts.append(f"description « {b.description} » → « {a.description} »")
        if a.recycle_bin != b.recycle_bin:
            parts.append("corbeille " + ("activée" if a.recycle_bin else "désactivée"))
        if a.recycle_bin and a.recycle_admin_only != b.recycle_admin_only:
            parts.append("corbeille " + ("réservée aux administrateurs" if a.recycle_admin_only
                                         else "ouverte à tous"))
        if a.hidden != b.hidden:
            parts.append("masqué dans le réseau" if a.hidden else "visible dans le réseau")
        return f"{self.name} : " + " ; ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        plain = lambda f: dict(f.__dict__) if isinstance(f, Folder) else f  # noqa: E731
        return {"action": self.action, "name": self.name, "before": plain(self.before),
                "after": plain(self.after), "status": self.status,
                "read_back": plain(self.read_back), "error": self.error}


def folders_from(snapshot: dict[str, Any]) -> dict[str, Folder]:
    shares = (snapshot.get("shares", {}) or {}).get("shares", []) or []
    return {s["name"]: _folder(s) for s in shares if isinstance(s, dict) and s.get("name")}


def _folder(share: dict[str, Any]) -> Folder:
    return Folder(share.get("desc") or "", share.get("vol_path") or "",
                  bool(share.get("enable_recycle_bin")), bool(share.get("recycle_bin_admin_only", True)),
                  bool(share.get("hidden")))


def volumes_from(snapshot: dict[str, Any]) -> list[str]:
    """Volumes connus : ceux du Gestionnaire de stockage, sinon ceux des dossiers existants."""
    storage = ((snapshot.get("security", {}) or {}).get("storage", {}) or {}).get("volumes", []) or []
    found = [v.get("vol_path") for v in storage if isinstance(v, dict)]
    found += [f.volume for f in folders_from(snapshot).values()]
    return sorted({v for v in found if isinstance(v, str) and re.fullmatch(r"/volume\d+", v)})


def check_new_folder(name: str, existing: set[str], volume: str, volumes: list[str]) -> str:
    if not name:
        return "Indique un nom."
    if name != name.strip() or name.endswith("."):
        return "Le nom ne doit pas commencer ni finir par une espace, ni finir par un point."
    if not NAME_RE.match(name):
        return "Nom : lettres, chiffres, espace, point, tiret ou tiret bas (32 caractères au plus)."
    if name.lower() in {n.lower() for n in existing} or name.lower() in RESERVED:
        return "Ce nom existe déjà sur le NAS ou est réservé par DSM."
    if volume not in volumes:
        return "Choisis le volume."
    return ""


def folder_changes(current: dict[str, Folder], desired: dict[str, Folder]) -> list[FolderChange]:
    changes = []
    for name in sorted(desired, key=str.lower):
        want, have = desired[name], current.get(name)
        if have is None:
            changes.append(FolderChange("create", name, None, want))
        elif _comparable(want) != _comparable(have):
            changes.append(FolderChange("set", name, have, want))
    return sorted(changes, key=lambda c: c.action != "create")


def _comparable(f: Folder) -> tuple:
    # La restriction aux administrateurs n'a de sens que si la corbeille est active.
    return (f.description, f.volume, f.recycle_bin, f.recycle_admin_only if f.recycle_bin else None,
            f.hidden)


def _same(a: Folder | None, b: Folder | None) -> bool:
    if a is None or b is None:
        return a is b
    return _comparable(a) == _comparable(b)


# ------------------------------------------------------------------ NAS

def read_folder(client: DsmClient, name: str) -> Folder | None:
    version = client.best_version(SHARE_API, 1) or 1
    try:
        data = client.call(SHARE_API, "list", version=version, params={"additional": SHARE_ADDITIONAL})
    except DsmError as exc:
        if exc.code in SESSION_ERRORS or exc.kind is not None:
            raise
        data = client.call(SHARE_API, "list", version=version)
    return folders_from({"shares": {"shares": listed(data, "shares")}}).get(name)


def _send(client: DsmClient, change: FolderChange) -> None:
    f = change.after
    info = {"name": change.name, "name_org": "" if change.action == "create" else change.name,
            "vol_path": f.volume, "desc": f.description, "enable_recycle_bin": f.recycle_bin,
            "recycle_bin_admin_only": f.recycle_admin_only, "hidden": f.hidden}
    client.call(SHARE_API, change.action, version=client.best_version(SHARE_API, 1) or 1,
                http_method="compound", params={"name": change.name, "shareinfo": info})


def apply_folder_changes(client: DsmClient, changes: list[FolderChange],
                         say: Callable[[str], None] = lambda _: None) -> list[FolderChange]:
    from .apply import read_rights

    client.writable_folders = frozenset(c.name for c in changes)
    for index, change in enumerate(changes):
        try:
            now = read_folder(client, change.name)
        except Exception as exc:  # noqa: BLE001 — rien n'est encore envoyé
            change.status, change.error = "échec", message(exc)
        else:
            if change.undo and _same(now, change.after):
                change.status, change.read_back, change.error = "appliqué", now, ALREADY
            elif not _same(now, change.before):
                change.status, change.read_back = "échec", now
                change.error = ("le dossier existe déjà" if change.action == "create" else
                                "changé dans DSM depuis la lecture") + " : relis le NAS, puis recommence"
            else:
                change.status, change.read_back, change.error = send_and_check(
                    lambda: _send(client, change), lambda: read_folder(client, change.name),
                    lambda v: _same(v, change.after), lambda v: _same(v, change.before))
                if change.action == "create" and change.read_back is not None:
                    try:
                        change.rights = read_rights(client, change.name)
                    except Exception:  # noqa: BLE001 — le dossier est créé, seule la lecture manque
                        change.rights = {}
        say(line(change))
        if change.status != "appliqué":
            for rest in changes[index + 1:]:
                rest.status = "non tenté"
            break
    return changes


def line(change: FolderChange) -> str:
    mark = MARKS.get(change.status, " ")
    text = f"{mark} {change.label()}"
    if change.status == "différent":
        text += " (le NAS relit autre chose : vérifie dans DSM)"
    elif change.status in ("échec", "incertain"):
        text += f" : {change.error}"
    elif change.status == "appliqué" and change.error:
        text += f" ({change.error})"
    elif change.status == "non tenté":
        text += " : non tenté (arrêt après l'écart précédent)"
    return text


def rollback_of(changes: list[FolderChange]) -> list[FolderChange]:
    """Un dossier créé n'est jamais supprimé (il reste vide) ; les réglages reviennent."""
    return [FolderChange("set", c.name, c.read_back or c.after, c.before, undo=True)
            for c in reversed(changes) if c.action == "set" and c.status in SENT_STATUSES]


def save_journal(changes: list[FolderChange], nas: str, action: str, output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    path = output / f"relaxnas_journal_dossiers_{now.strftime('%Y%m%d_%H%M%S')}.json"
    data = {"nas": nas, "action": action, "date": now.astimezone().isoformat(timespec="seconds"),
            "changes": [c.to_dict() for c in changes]}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def copy(f: Folder) -> Folder:
    return replace(f)
