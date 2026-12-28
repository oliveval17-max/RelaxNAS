"""Accès réel d'un compte sur un dossier : son droit direct et ceux de ses groupes.

Règle de DSM (vérifiée sur le DS411 le 22/12/2026 avec la colonne « Aperçu ») :
- « Pas d'accès », direct ou par un groupe, l'emporte sur tout ;
- sinon le droit le plus large gagne : lecture/écriture, puis lecture seule ;
- un droit « personnalisé » (droits fins) ne se calcule pas ici : à voir dans DSM.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .dsm_client import is_locked_group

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


PROTECTED_GROUPS = ("administrators",)


def members_of(memberships: dict[str, list[str]]) -> dict[str, list[str]]:
    """{compte: [groupes]} → {groupe: [comptes]}."""
    result: dict[str, list[str]] = {}
    for user, groups in memberships.items():
        for group in groups:
            result.setdefault(group, []).append(user)
    return result


def set_access(share: str, user: str, target: str, user_rights: dict[str, dict[str, str]],
               group_rights: dict[str, dict[str, str]], memberships: dict[str, list[str]],
               skip: set[str] | frozenset[str] = frozenset()) -> None:
    """Donne à `user` l'accès réel `target` ("rw", "r" ou "") sur `share` : choix A.

    - Plus d'accès : droit personnel, le groupe n'est pas touché.
    - Moins d'accès qu'un groupe n'en donne : le groupe ne donne plus rien sur ce dossier,
      et ses autres membres reçoivent un droit personnel égal, pour garder leur accès
      (sauf les comptes de `skip`, par exemple désactivés). Jamais de « Pas d'accès ».
    Modifie les matrices sur place (état coché, rien n'est envoyé au NAS ici).
    """
    current = access(user, share, user_rights, group_rights, memberships.get(user, []))
    if current.right in ("deny", "custom") or target not in ORDER:
        raise ValueError(f"accès « {current.right} » : à régler dans DSM")
    users_here = user_rights.setdefault(share, {})
    if ORDER[target] >= ORDER[current.right]:
        if ORDER[target] > ORDER[current.right]:
            users_here[user] = target
        return
    groups_here = group_rights.setdefault(share, {})
    members = members_of(memberships)
    for group in memberships.get(user, []):
        given = groups_here.get(group, "")
        if is_locked_group(group) or ORDER.get(given, 0) <= ORDER[target]:
            continue
        for other in members.get(group, []):
            if other == user or other in skip or any(g in PROTECTED_GROUPS for g in memberships.get(other, [])):
                continue
            own = users_here.get(other, "")
            if own in ORDER and ORDER[given] > ORDER[own]:
                users_here[other] = given
        groups_here[group] = ""
    users_here[user] = target
