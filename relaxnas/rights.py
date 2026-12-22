"""Accès réel d'un compte sur un dossier : son droit direct et ceux de ses groupes.

Règle de DSM (vérifiée sur le DS411 le 22/12/2026 avec la colonne « Aperçu ») :
- « Pas d'accès », direct ou par un groupe, l'emporte sur tout ;
- sinon le droit le plus large gagne : lecture/écriture, puis lecture seule ;
- un droit « personnalisé » (droits fins) ne se calcule pas ici : à voir dans DSM.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ORDER = {"": 0, "r": 1, "rw": 2}


@dataclass
class Access:
    right: str  # "rw", "r", "deny", "custom" ou ""
    direct: str  # droit réglé sur le compte lui-même
    by_groups: list[str] = field(default_factory=list)  # groupes qui donnent ce droit

    @property
    def from_groups(self) -> bool:
        """Vrai si l'accès réel ne vient pas (seulement) du droit direct : le piège à signaler."""
        return self.right != self.direct and bool(self.by_groups)


def groups_of(snapshot: dict[str, Any]) -> dict[str, list[str]] | None:
    """{compte: [groupes]} ; None si les membres des groupes n'ont pas pu être lus."""
    members = snapshot.get("group_members")
    if not isinstance(members, dict) or not members:
        return None
    result: dict[str, list[str]] = {}
    for group, names in members.items():
        for name in names or []:
            result.setdefault(name, []).append(group)
    return result


def access(user: str, share: str, user_rights: dict[str, dict[str, str]],
           group_rights: dict[str, dict[str, str]], groups: list[str]) -> Access:
    direct = user_rights.get(share, {}).get(user, "")
    sources = [("", direct)] + [(g, group_rights.get(share, {}).get(g, "")) for g in groups]
    for special in ("deny", "custom"):
        who = [g for g, right in sources if right == special]
        if who:
            return Access(special, direct, [g for g in who if g])
    best = max((right for _, right in sources), key=lambda r: ORDER.get(r, 0))
    givers = [g for g, right in sources if g and right == best and best]
    if direct == best:
        givers = []
    return Access(best, direct, givers)


LABELS = {
    "rw": "lecture et écriture",
    "r": "lecture seule",
    "deny": "aucun (refus)",
    "custom": "personnalisé, à voir dans DSM",
    "": "aucun",
}


def describe(item: Access) -> str:
    text = f"Accès réel : {LABELS.get(item.right, item.right)}"
    if item.by_groups:
        names = ", ".join(item.by_groups)
        if item.right == "deny":
            text += f" (refusé par le groupe {names})" if len(item.by_groups) == 1 else \
                f" (refusé par les groupes {names})"
        else:
            text += f" (par le groupe {names})" if len(item.by_groups) == 1 else \
                f" (par les groupes {names})"
    return text
