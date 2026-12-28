"""Comptes et groupes (v0.4) : changements prévus, application sûre, retour arrière.

Même déroulé que pour les droits : liste → confirmation → application un par un →
relecture avant chacun (rien n'a changé dans DSM ?) et après chacun → arrêt au premier
écart → journal. Requêtes vérifiées sur le DS411
(DSM 6.2.4) avec --essai-comptes (docs/requetes-dsm.md).

Garde-fous propres aux comptes :
- jamais de suppression (on désactive) ;
- le groupe « administrators » ne se règle pas ici, ni la désactivation d'un administrateur ;
- le compte qui sert à RelaxNAS n'est jamais désactivé ;
- les mots de passe ne vont ni dans le journal, ni dans les copies.
"""

from __future__ import annotations

import json
import re
import secrets
import string
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .dsm_client import GROUP_API, MEMBER_API, USER_API, DsmClient, DsmError
from .envoi import ALREADY, MARKS, SENT_STATUSES, message, send_and_check
from .inventory import SESSION_ERRORS, listed

PROTECTED_GROUP = "administrators"  # jamais touché par RelaxNAS
AUTO_GROUP = "users"  # tout le monde en fait partie : DSM le gère
FIELD_LABELS = {"description": "description", "email": "e-mail"}
# À la création : jamais d'e-mail envoyé (forme vérifiée sur DSM 6.2.4).
CREATE_FLAGS = {"cannot_chg_passwd": False, "passwd_never_expire": True,
                "notify_by_email": False, "send_password": False}
# Noms de compte acceptés par RelaxNAS : prudents (DSM en accepte davantage).
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ORDER = {"create": 0, "gcreate": 1, "field": 2, "gfield": 3, "join": 4, "leave": 5, "enabled": 6}
SYSTEM_GROUPS = (PROTECTED_GROUP, AUTO_GROUP, "http")  # jamais créés ni modifiés ici


@dataclass
class Account:
    description: str = ""
    email: str = ""
    enabled: bool = True


@dataclass
class AccountChange:
    action: str  # create, field, enabled, join, leave ; groupes : gcreate, gfield
    user: str  # compte concerné ("" pour gcreate et gfield)
    key: str = ""  # champ (description, email) ou groupe (join, leave, gcreate, gfield)
    before: Any = None
    after: Any = None
    password: str = field(default="", repr=False)  # création seulement, jamais enregistré
    status: str = "prévu"
    read_back: Any = None
    error: str = ""
    undo: bool = False  # retour arrière : si l'état voulu est déjà en place, rien à faire

    def label(self) -> str:
        if self.action == "create":
            state = "activé" if self.after.enabled else "désactivé"
            return f"Nouveau compte « {self.user} » ({state})"
        if self.action == "gcreate":
            return f"Nouveau groupe « {self.key} »" + (f" ({self.after})" if self.after else "")
        if self.action == "gfield":
            return f"Groupe {self.key} : description « {self.before or ''} » → « {self.after or ''} »"
        if self.action == "field":
            return (f"{self.user} : {FIELD_LABELS.get(self.key, self.key)} "
                    f"« {self.before or ''} » → « {self.after or ''} »")
        if self.action == "enabled":
            return f"{self.user} : {'activé' if self.before else 'désactivé'} → " \
                   f"{'activé' if self.after else 'désactivé'}"
        return f"{self.user} : {'entre dans' if self.action == 'join' else 'quitte'} le groupe {self.key}"

    def to_dict(self) -> dict[str, Any]:
        def plain(value: Any) -> Any:
            return dict(value.__dict__) if isinstance(value, Account) else value

        return {"action": self.action, "user": self.user, "key": self.key, "before": plain(self.before),
                "after": plain(self.after), "status": self.status, "read_back": plain(self.read_back),
                "error": self.error}  # jamais le mot de passe


def accounts_from(snapshot: dict[str, Any]) -> dict[str, Account]:
    users = (snapshot.get("users", {}) or {}).get("users", []) or []
    result = {}
    for user in users:
        if not isinstance(user, dict) or not user.get("name"):
            continue
        expired = user.get("expired")
        disabled = expired is True or (isinstance(expired, str) and expired.lower() == "now")
        result[user["name"]] = Account(user.get("description") or "", user.get("email") or "",
                                       not disabled)
    return result


# Liste des groupes avec leur description, si ce DSM la donne (DSM 6.2.4 ne la donne pas,
# même demandée : relevé sur le DS411 le 24/12/2026) ; sinon on fait sans.
GROUP_LIST_PARAMS = {"additional": json.dumps(["description"])}


def groups_from(snapshot: dict[str, Any]) -> dict[str, str | None]:
    """Groupes lus : nom → description (None si ce DSM ne l'a pas donnée)."""
    groups = [g for g in (snapshot.get("groups", {}) or {}).get("groups", []) or []
              if isinstance(g, dict) and g.get("name")]
    found = {g["name"]: (g.get("description") or "") if "description" in g else None for g in groups}
    # DSM 6.2.4 (DS411, 24/12/2026) renvoie « description » vide pour TOUS les groupes, même
    # ceux qui en ont une (administrators : « System default admin group »). Si les groupes
    # de DSM, qui ont toujours une description, arrivent vides, aucune n'est fiable.
    system = [found[g] for g in (PROTECTED_GROUP, AUTO_GROUP) if g in found]
    if system and all(d == "" for d in system):
        return {name: None for name in found}
    return found


def members_from(snapshot: dict[str, Any]) -> dict[str, set[str]]:
    members = snapshot.get("group_members") or {}
    return {g: set(names or []) for g, names in members.items()} if isinstance(members, dict) else {}


def account_changes(current: dict[str, Account], desired: dict[str, Account],
                    members: dict[str, set[str]], wanted: dict[str, set[str]],
                    passwords: dict[str, str] | None = None,
                    groups: dict[str, str] | None = None,
                    wanted_groups: dict[str, str] | None = None) -> list[AccountChange]:
    """Différences entre l'état lu et l'état voulu. Les nouveaux comptes sont dans `desired`
    mais pas dans `current` ; leur mot de passe est dans `passwords`. Même chose pour les
    groupes (nom → description) : nouveaux dans `wanted_groups` mais pas dans `groups`."""
    passwords = passwords or {}
    groups, wanted_groups = groups or {}, wanted_groups if wanted_groups is not None else dict(groups or {})
    changes: list[AccountChange] = []
    for group in sorted(wanted_groups):
        if group not in groups:
            changes.append(AccountChange("gcreate", "", group, None, wanted_groups[group]))
        elif wanted_groups[group] != groups[group] and wanted_groups[group] is not None:
            changes.append(AccountChange("gfield", "", group, groups[group], wanted_groups[group]))
    for name in sorted(desired):
        want, have = desired[name], current.get(name)
        if have is None:
            groups = sorted(g for g, n in wanted.items() if name in n and g != AUTO_GROUP)
            changes.append(AccountChange("create", name, "", None, want,
                                         password=passwords.get(name, "")))
            changes += [AccountChange("join", name, g, False, True) for g in groups]
            continue
        for key in ("description", "email"):
            if getattr(want, key) != getattr(have, key):
                changes.append(AccountChange("field", name, key, getattr(have, key), getattr(want, key)))
        if want.enabled != have.enabled:
            changes.append(AccountChange("enabled", name, "", have.enabled, want.enabled))
        for group in sorted(set(members) | set(wanted)):
            if group == AUTO_GROUP:
                continue
            before, after = name in members.get(group, set()), name in wanted.get(group, set())
            if before != after:
                changes.append(AccountChange("join" if after else "leave", name, group, before, after))
    return sorted(changes, key=lambda c: ORDER[c.action])


def refusal(change: AccountChange, me: str, admins: set[str]) -> str:
    """Raison pour laquelle ce changement ne sera pas appliqué, ou chaîne vide."""
    if change.action in ("gcreate", "gfield") and change.key in SYSTEM_GROUPS:
        return f"groupe {change.key} : géré par DSM"
    if change.action == "gfield" and change.before is None:
        return "description illisible sur ce DSM : à modifier dans DSM"
    if change.action in ("join", "leave") and change.key == PROTECTED_GROUP:
        return "groupe administrators : à régler dans DSM"
    if change.action in ("join", "leave") and change.key == AUTO_GROUP:
        return "groupe users : géré par DSM"
    if change.action == "enabled" and not change.after:
        if change.user == me:
            return "compte utilisé par RelaxNAS"
        if change.user in admins:
            return "administrateur : à désactiver dans DSM"
    if change.action == "create" and not change.password:
        return "mot de passe manquant"
    return ""


def check_new_user(name: str, existing: set[str], password: str, confirm: str) -> str:
    """Message d'erreur du formulaire « Nouvel utilisateur », ou chaîne vide."""
    if not name:
        return "Indique un nom."
    if not NAME_RE.match(name):
        return "Nom : lettres, chiffres, point, tiret ou tiret bas, sans espace ni accent."
    if name.lower() in {n.lower() for n in existing}:
        return "Ce nom existe déjà sur le NAS."
    if not password:
        return "Indique un mot de passe."
    if password != confirm:
        return "Les deux mots de passe sont différents."
    return ""


def check_new_group(name: str, existing: set[str]) -> str:
    """Message d'erreur du formulaire « Nouveau groupe », ou chaîne vide."""
    if not name:
        return "Indique un nom."
    if not NAME_RE.match(name):
        return "Nom : lettres, chiffres, point, tiret ou tiret bas, sans espace ni accent."
    if name.lower() in {n.lower() for n in set(existing) | set(SYSTEM_GROUPS)}:
        return "Ce groupe existe déjà sur le NAS."
    return ""


def generate_password(length: int = 16) -> str:
    """Mot de passe solide : au moins une majuscule, une minuscule, un chiffre, un signe."""
    signs = "!#%+-=?@_"
    pools = (string.ascii_uppercase, string.ascii_lowercase, string.digits, signs)
    # Sans caractères qui se confondent à la lecture (O/0, l/1/I).
    pools = tuple("".join(c for c in p if c not in "O0lI1") for p in pools)
    chars = [secrets.choice(p) for p in pools]
    everything = "".join(pools)
    chars += [secrets.choice(everything) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


# ------------------------------------------------------------------ NAS

def read_account(client: DsmClient, name: str) -> Account | None:
    data = client.call(USER_API, "list", version=client.best_version(USER_API, 1) or 1,
                       params={"additional": json.dumps(["email", "description", "expired"])})
    found = accounts_from({"users": {"users": listed(data, "users")}})
    return found.get(name)


def read_group(client: DsmClient, name: str) -> tuple[bool, str | None]:
    """(le groupe existe ?, sa description ou None si ce DSM ne la donne pas)."""
    version = client.best_version(GROUP_API, 1) or 1
    try:
        data = client.call(GROUP_API, "list", version=version, params=GROUP_LIST_PARAMS)
    except DsmError as exc:
        if exc.code in SESSION_ERRORS or exc.kind is not None:
            raise
        data = client.call(GROUP_API, "list", version=version)
    found = groups_from({"groups": {"groups": listed(data, "groups")}})
    return name in found, found.get(name)


def read_members(client: DsmClient, group: str) -> set[str]:
    data = client.call(MEMBER_API, "list", version=client.best_version(MEMBER_API, 1) or 1,
                       params={"group": group, "offset": 0, "limit": -1})
    return {u.get("name") if isinstance(u, dict) else u for u in listed(data, "users")}


def _send(client: DsmClient, change: AccountChange) -> None:
    user_v = client.best_version(USER_API, 1) or 1
    if change.action == "create":
        want: Account = change.after
        params = {"name": change.user, "password": change.password, "description": want.description,
                  "email": want.email, "expired": "normal" if want.enabled else "now", **CREATE_FLAGS}
        client.call(USER_API, "create", version=user_v, params=params, http_method="compound")
    elif change.action == "field":
        client.call(USER_API, "set", version=user_v, http_method="compound",
                    params={"name": change.user, change.key: change.after or ""})
    elif change.action == "enabled":
        client.call(USER_API, "set", version=user_v, http_method="compound",
                    params={"name": change.user, "expired": "normal" if change.after else "now"})
    elif change.action in ("gcreate", "gfield"):
        client.call(GROUP_API, "create" if change.action == "gcreate" else "set",
                    version=client.best_version(GROUP_API, 1) or 1, http_method="compound",
                    params={"name": change.key, "description": change.after or ""})
    else:
        client.call(MEMBER_API, "add" if change.action == "join" else "remove",
                    version=client.best_version(MEMBER_API, 1) or 1, http_method="compound",
                    params={"group": change.key, "name": [change.user]})


def _read_back(client: DsmClient, change: AccountChange) -> Any:
    if change.action == "gcreate":
        return read_group(client, change.key)[0]  # existe-t-il ? (la description n'est pas toujours lue)
    if change.action == "gfield":
        return read_group(client, change.key)[1]
    if change.action in ("join", "leave"):
        return change.user in read_members(client, change.key)
    account = read_account(client, change.user)
    if account is None:
        return None
    if change.action == "create":
        return account
    if change.action == "field":
        return getattr(account, change.key)
    return account.enabled


def _unchanged(client: DsmClient, change: AccountChange) -> tuple[bool, Any]:
    """L'état du NAS est-il toujours celui d'avant ce changement ?"""
    now = _read_back(client, change)
    return _is_before(change, now), now


def _is_before(change: AccountChange, value: Any) -> bool:
    if change.action == "create":
        return value is None
    if change.action == "gcreate":
        return not value
    if change.action in ("field", "gfield"):
        return value == (change.before or "")
    return value == change.before


def _shown(change: AccountChange, value: Any) -> str:
    if change.action == "gcreate":
        return "le groupe existe déjà" if value else "groupe absent"
    if isinstance(value, bool):
        if change.action in ("join", "leave"):
            return "membre" if value else "pas membre"
        return "activé" if value else "désactivé"
    if isinstance(value, Account):
        return "le compte existe déjà"
    return "" if value is None else str(value)


def _expected(change: AccountChange) -> Any:
    if change.action == "create":
        return change.after
    if change.action == "gcreate":
        return True
    if change.action in ("field", "gfield"):
        return change.after or ""
    return change.after


def _already_undone(change: AccountChange, now: Any) -> bool:
    """Retour arrière : l'état d'avant est-il déjà en place ? (Un compte dont la création
    était incertaine et qui n'existe pas n'a pas à être désactivé.)"""
    return change.undo and (now == _expected(change) or (change.action == "enabled" and now is None))


def apply_account_changes(client: DsmClient, changes: list[AccountChange], me: str, admins: set[str],
                          say: Callable[[str], None] = lambda _: None) -> list[AccountChange]:
    """Applique un par un, relit après chacun, s'arrête au premier écart."""
    client.writable_users = frozenset(c.user for c in changes if c.user)
    client.writable_groups = frozenset(c.key for c in changes
                                       if c.action in ("join", "leave", "gcreate", "gfield")
                                       and c.key not in SYSTEM_GROUPS)
    for index, change in enumerate(changes):
        reason = refusal(change, me, admins)
        if reason:
            change.status, change.error = "échec", reason
        else:
            try:
                same, now = _unchanged(client, change)
            except Exception as exc:  # noqa: BLE001 — rien n'est encore envoyé
                change.status, change.error = "échec", message(exc)
            else:
                if _already_undone(change, now):
                    change.status, change.read_back, change.error = "appliqué", now, ALREADY
                elif not same:  # changé dans DSM depuis la lecture : on n'écrase pas
                    change.status, change.read_back = "échec", now
                    change.error = (f"changé dans DSM depuis la lecture (le NAS relit "
                                    f"« {_shown(change, now)} ») : relis le NAS, puis recommence")
                else:
                    change.status, change.read_back, change.error = send_and_check(
                        lambda: _send(client, change), lambda: _read_back(client, change),
                        lambda v: v == _expected(change), lambda v: _is_before(change, v))
        change.password = ""  # n'est plus utile : on l'oublie tout de suite
        say(line(change))
        if change.status != "appliqué":
            for rest in changes[index + 1:]:
                rest.status = "non tenté"
                rest.password = ""
            break
    return changes


def line(change: AccountChange) -> str:
    mark = MARKS.get(change.status, " ")
    text = f"{mark} {change.label()}"
    if change.status == "différent":
        shown = ("créé, mais pas comme prévu" if isinstance(change.read_back, Account)
                 else _shown(change, change.read_back))
        text += f" (le NAS relit « {shown} »)"
    elif change.status in ("échec", "incertain"):
        text += f" : {change.error}"
    elif change.status == "appliqué" and change.error:
        text += f" ({change.error})"
    elif change.status == "non tenté":
        text += " : non tenté (arrêt après l'écart précédent)"
    return text


def rollback_of(changes: list[AccountChange]) -> list[AccountChange]:
    """Changements inverses, dans l'ordre inverse. Un compte créé n'est pas supprimé :
    il est désactivé (à supprimer dans DSM si besoin). Un groupe créé reste aussi."""
    back = []
    for c in reversed([c for c in changes if c.status in SENT_STATUSES]):
        # On part de ce que le NAS a vraiment, s'il a pu être relu.
        now = c.after if c.read_back is None else c.read_back
        if c.action == "gcreate":
            continue  # jamais supprimé : il reste, vide après le retour arrière des membres
        if c.action == "create":
            if now.enabled:
                back.append(AccountChange("enabled", c.user, "", True, False, undo=True))
        elif c.action == "join":
            back.append(AccountChange("leave", c.user, c.key, now, False, undo=True))
        elif c.action == "leave":
            back.append(AccountChange("join", c.user, c.key, now, True, undo=True))
        else:
            back.append(AccountChange(c.action, c.user, c.key, now, c.before, undo=True))
    return back


def save_journal(changes: list[AccountChange], nas: str, action: str, output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    path = output / f"relaxnas_journal_comptes_{now.strftime('%Y%m%d_%H%M%S')}.json"
    data = {"nas": nas, "action": action, "date": now.astimezone().isoformat(timespec="seconds"),
            "changes": [c.to_dict() for c in changes]}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
