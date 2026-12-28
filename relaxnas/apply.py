"""Application des droits cochés (v0.3), en sécurité.

Déroulé imposé : liste des changements → confirmation (dans l'interface) → copie de
l'état avant → application un par un → relecture avant chacun (le droit est-il toujours
celui qu'on a lu ?) et après chacun → arrêt au premier écart → journal. Le retour arrière
remet les droits d'avant, de la même façon : si quelqu'un a changé un droit dans DSM
entre-temps, RelaxNAS s'arrête au lieu de l'écraser.

Seuls les dossiers autorisés un par un par l'utilisateur peuvent être modifiés
(client.writable_shares) ; un droit « personnalisé » n'est jamais touché.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .dsm_client import PERMISSION_API, WRITABLE_SHARES, DsmClient, DsmError, is_locked_group
from .envoi import ALREADY, MARKS, SENT_STATUSES, message, send_and_check
from .inventory import Inventory
from .planner import RIGHT_LABELS
from .rights import ORDER, PROTECTED_GROUPS, access

KIND_TARGETS = {"users": "local_user", "groups": "local_group"}
SECTIONS = {"users": "share_rights", "groups": "share_group_rights"}
SIMPLE_RIGHTS = ("rw", "r", "")


@dataclass
class Change:
    share: str
    kind: str  # "users" ou "groups"
    name: str
    before: str
    after: str
    status: str = "prévu"  # prévu, appliqué, différent, incertain, échec, non tenté
    read_back: str | None = None
    error: str = ""
    undo: bool = False  # retour arrière : si l'état voulu est déjà en place, rien à faire

    def label(self) -> str:
        who = self.name if self.kind == "users" else f"groupe {self.name}"
        return (f"{self.share} : {who} — {RIGHT_LABELS.get(self.before, self.before)} "
                f"→ {RIGHT_LABELS.get(self.after, self.after)}")

    def reverse(self) -> "Change":
        """Changement inverse, à partir de ce que le NAS a vraiment (s'il a pu être relu)."""
        now = self.after if self.read_back is None else self.read_back
        return Change(self.share, self.kind, self.name, now, self.before, undo=True)


def changes_from(current: dict[str, dict[str, dict[str, str]]],
                 desired: dict[str, dict[str, dict[str, str]]]) -> list[Change]:
    """Différences entre l'état lu et l'état coché, groupes compris."""
    changes = []
    for kind in ("users", "groups"):
        cur, des = current.get(kind, {}), desired.get(kind, {})
        for share in sorted(set(cur) | set(des)):
            for name in sorted(set(cur.get(share, {})) | set(des.get(share, {}))):
                before, after = cur.get(share, {}).get(name, ""), des.get(share, {}).get(name, "")
                if before != after:
                    changes.append(Change(share, kind, name, before, after))
    # Les ajouts d'abord, les retraits ensuite : quand un groupe cède la place à des droits
    # personnels, personne ne perd l'accès entre deux étapes (même en cas d'arrêt).
    rank = {"": 0, "r": 1, "rw": 2, "deny": -1, "custom": -1}
    return sorted(changes, key=lambda c: rank.get(c.after, 0) < rank.get(c.before, 0))


def group_handoffs(changes: list[Change]) -> list[str]:
    """Résumé du choix A : quand un groupe ne donne plus accès à un dossier, qui reçoit un droit
    personnel à sa place. Le plan liste déjà chaque ligne ; ceci les regroupe en une phrase."""
    lines = []
    for share in sorted({c.share for c in changes}):
        here = [c for c in changes if c.share == share]
        groups = [c.name for c in here if c.kind == "groups" and c.before and not c.after]
        people = [c.name for c in here if c.kind == "users" and not c.before and c.after]
        if groups and people:
            lines.append(f"{share} : {'le groupe' if len(groups) == 1 else 'les groupes'} "
                         f"{', '.join(groups)} ne {'donne' if len(groups) == 1 else 'donnent'} plus "
                         f"accès ; droit personnel pour {', '.join(people)}.")
    return lines


def access_losses(changes: list[Change], current: dict[str, dict[str, dict[str, str]]],
                  memberships: dict[str, list[str]] | None,
                  disabled: set[str] | frozenset[str] = frozenset(),
                  groups_read: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Qui perdra vraiment un accès si ces changements sont appliqués, une phrase par dossier.

    Calculé sur l'accès réel (droit direct et groupes), pas sur les lignes du plan : un compte
    désactivé ou un administrateur ne reçoit pas de droit personnel quand un groupe cède la
    place, et rien d'autre ne le dirait. `groups_read` : groupes dont les membres ont été lus.
    """
    lines = []
    for share in sorted({c.share for c in changes}):
        here = [c for c in changes if c.share == share]
        less = [c for c in here if ORDER.get(c.after, 0) < ORDER.get(c.before, 0)]
        if less and any(share not in current.get(kind, {}) for kind in SECTIONS):
            lines.append(f"{share} : droits pas tous lus, impossible de dire qui perdra son accès.")
            continue
        unknown = sorted({c.name for c in less if c.kind == "groups" and c.name not in groups_read})
        before = {kind: {share: dict(current.get(kind, {}).get(share, {}))} for kind in SECTIONS}
        after = {kind: {share: dict(before[kind][share])} for kind in SECTIONS}
        for c in here:
            after[c.kind][share][c.name] = c.after
        users = set(memberships or {}) | set(before["users"][share]) | set(after["users"][share])
        lost: dict[str, list[str]] = {"": [], "r": []}
        for user in sorted(users, key=str.lower):
            groups = (memberships or {}).get(user, [])
            old = access(user, share, before["users"], before["groups"], groups).right
            new = access(user, share, after["users"], after["groups"], groups).right
            if old in ORDER and new in ORDER and ORDER[new] < ORDER[old]:
                notes = (["désactivé"] if user in disabled else []) + (
                    ["administrateur"] if any(g in PROTECTED_GROUPS for g in groups) else [])
                lost[new].append(user + (f" ({', '.join(notes)})" if notes else ""))
        if lost[""]:
            lines.append(f"{share} : plus aucun accès pour {', '.join(lost[''])}.")
        if lost["r"]:
            lines.append(f"{share} : lecture seule désormais pour {', '.join(lost['r'])}.")
        if unknown:
            lines.append(f"{share} : membres non connus pour {', '.join(unknown)} ; d'autres personnes "
                         "peuvent perdre leur accès.")
    return lines


def refusal(change: Change, allowed: frozenset[str] | set[str] = WRITABLE_SHARES) -> str:
    """Raison pour laquelle ce changement ne sera pas appliqué, ou chaîne vide."""
    if change.share not in allowed:
        return "dossier non autorisé"
    if change.kind == "groups" and is_locked_group(change.name):
        return f"groupe {change.name} : à régler dans DSM"
    if "custom" in (change.before, change.after):
        return "droit personnalisé : à changer dans DSM"
    if change.after not in SIMPLE_RIGHTS:
        return "droit non pris en charge"
    return ""


def read_rights(client: DsmClient, share: str) -> dict[str, dict[str, str]]:
    """Droits relus sur le NAS pour un dossier : {"users": {...}, "groups": {...}}."""
    inventory = Inventory(client)
    inventory.sections["shares"] = {"shares": [{"name": share}]}
    inventory.collect_share_permissions()
    result = {}
    for kind, section in SECTIONS.items():
        rights = (inventory.sections.get(section) or {}).get(share)
        if rights is None:
            problems = inventory.errors + inventory.warnings
            detail = problems[-1]["error"] if problems else "raison inconnue"
            raise DsmError(f"Droits de « {share} » illisibles : {detail}")
        result[kind] = rights
    return result


def apply_changes(client: DsmClient, changes: list[Change],
                  say: Callable[[str], None] = lambda _: None) -> list[Change]:
    """Applique un par un, relit après chacun, s'arrête au premier écart. Renvoie la liste."""
    version = client.best_version(PERMISSION_API, 1)
    for index, change in enumerate(changes):
        reason = refusal(change, client.writable_shares)
        if reason or version is None:
            change.status, change.error = "échec", reason or f"API {PERMISSION_API} absente"
        else:
            def read(change: Change = change) -> str:
                return read_rights(client, change.share)[change.kind].get(change.name, "")

            try:
                now = read()
            except Exception as exc:  # noqa: BLE001 — rien n'est encore envoyé
                change.status, change.error = "échec", message(exc)
            else:
                if change.undo and now == change.after:
                    change.status, change.read_back, change.error = "appliqué", now, ALREADY
                elif now != change.before:  # changé dans DSM depuis la lecture : on n'écrase pas
                    change.status, change.read_back = "échec", now
                    change.error = (f"changé dans DSM depuis la lecture (le NAS relit "
                                    f"« {RIGHT_LABELS.get(now, now)} ») : relis le NAS, puis recommence")
                else:
                    change.status, change.read_back, change.error = send_and_check(
                        lambda: client.set_share_right(change.share, KIND_TARGETS[change.kind],
                                                       change.name, change.after, version),
                        read, lambda v: v == change.after, lambda v: v == change.before)
        say(line(change))
        if change.status != "appliqué":
            for rest in changes[index + 1:]:
                rest.status = "non tenté"
            break
    return changes


def line(change: Change) -> str:
    mark = MARKS.get(change.status, " ")
    text = f"{mark} {change.label()}"
    if change.status == "différent":
        text += f" (le NAS relit « {RIGHT_LABELS.get(change.read_back or '', change.read_back)} »)"
    elif change.status in ("échec", "incertain"):
        text += f" : {change.error}"
    elif change.status == "appliqué" and change.error:
        text += f" ({change.error})"
    elif change.status == "non tenté":
        text += " : non tenté (arrêt après l'écart précédent)"
    return text


def rollback_of(changes: list[Change]) -> list[Change]:
    """Changements inverses, dans l'ordre inverse, pour ce qui a pu être modifié."""
    sent = [c for c in changes if c.status in SENT_STATUSES]
    return [c.reverse() for c in reversed(sent)]


def save_journal(changes: list[Change], nas: str, action: str, output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    path = output / f"relaxnas_journal_{now.strftime('%Y%m%d_%H%M%S')}.json"
    data: dict[str, Any] = {
        "nas": nas,
        "action": action,
        "date": now.astimezone().isoformat(timespec="seconds"),
        "changes": [asdict(c) for c in changes],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
