"""Essai des comptes (v0.4) : vérifie que RelaxNAS sait créer et modifier un compte et un groupe.

Seuls le compte « relaxessai » et le groupe « relaxgroupe » peuvent être touchés : le client
refuse tout autre compte ou groupe, et ne supprime jamais rien. Le compte est créé désactivé
et le reste à la fin. Chaque étape est relue sur le NAS. Le mot de passe du compte d'essai
n'est jamais écrit dans le compte rendu.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from .dsm_client import (ESSAI_GROUP, ESSAI_USER, GROUP_API, MEMBER_API, USER_API, DsmClient,
                         DsmError)
from .inventory import API_NAMES, SESSION_ERRORS

# Lot d'abord (forme de l'interface DSM), requête directe en secours.
TRANSPORTS = ("compound", "post")
DESCRIPTION = "Compte d'essai RelaxNAS"
NEW_DESCRIPTION = "Compte d'essai RelaxNAS (modifié)"
NEW_EMAIL = "essai@example.com"


@dataclass
class Step:
    label: str
    sent: bool = False
    transport: str = ""
    ok: bool = False
    note: str = ""
    errors: list[str] = field(default_factory=list)

    def line(self) -> str:
        if self.ok:
            return f"[RÉUSSI]   {self.label}" + (f" ({self.note})" if self.note else "")
        if not self.sent and not self.errors:
            return f"[SAUTÉ]    {self.label} : {self.note}"
        if not self.sent:
            return f"[ÉCHEC]    {self.label} : refusé par le NAS ({' ; '.join(self.errors)})"
        return f"[DIFFÉRENT] {self.label} : envoyé, mais le NAS relit {self.note}"


@dataclass
class Result:
    dsm: str = ""
    versions: dict[str, int | None] = field(default_factory=dict)
    steps: list[Step] = field(default_factory=list)
    left_disabled: bool | None = None
    stopped: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def encode(params: dict[str, Any], transport: str) -> dict[str, Any]:
    """En requête directe, les listes partent en texte JSON ; dans un lot, telles quelles."""
    if transport == "compound":
        return dict(params)
    return {k: json.dumps(v) if isinstance(v, list) else v for k, v in params.items()}


def send(client: DsmClient, api: str, method: str, params: dict[str, Any], step: Step) -> bool:
    version = client.best_version(api, 1) or 1
    for transport in TRANSPORTS:
        try:
            client.call(api, method, version=version, params=encode(params, transport),
                        http_method=transport)
        except DsmError as exc:
            step.errors.append(f"{transport} : {exc}" + (f" [code {exc.code}]" if exc.code else ""))
            if exc.code in SESSION_ERRORS or exc.kind is not None:
                raise
            continue
        step.sent, step.transport = True, transport
        return True
    return False


def read_user(client: DsmClient) -> dict[str, Any] | None:
    data = client.call(USER_API, "list", version=client.best_version(USER_API, 1) or 1,
                       params={"additional": json.dumps(["email", "description", "expired"])})
    for user in (data or {}).get("users", []):
        if isinstance(user, dict) and user.get("name") == ESSAI_USER:
            return user
    return None


def disabled(user: dict[str, Any] | None) -> bool:
    expired = (user or {}).get("expired")
    return expired is True or (isinstance(expired, str) and expired.lower() == "now")


def group_exists(client: DsmClient) -> bool:
    data = client.call(GROUP_API, "list", version=client.best_version(GROUP_API, 1) or 1)
    return any(isinstance(g, dict) and g.get("name") == ESSAI_GROUP
               for g in (data or {}).get("groups", []))


def members(client: DsmClient) -> list[str]:
    data = client.call(MEMBER_API, "list", version=client.best_version(MEMBER_API, 1) or 1,
                       params={"group": ESSAI_GROUP, "offset": 0, "limit": -1})
    return [u.get("name") if isinstance(u, dict) else str(u) for u in (data or {}).get("users", [])]


def run_accounts_test(client: DsmClient, password: str, say: Callable[[str], None] = print) -> Result:
    result = Result()
    client.write_enabled = True  # essai voulu (--essai-comptes puis OUI)
    client.writable_shares = frozenset()  # aucun dossier pendant cet essai
    client.writable_users = frozenset({ESSAI_USER})
    client.writable_groups = frozenset({ESSAI_GROUP})
    client.api_info(API_NAMES)
    info = client.call("SYNO.DSM.Info", "getinfo", version=client.best_version("SYNO.DSM.Info", 2) or 1)
    result.dsm = f"{(info or {}).get('model', '?')} · {(info or {}).get('version_string', '?')}"
    result.versions = {api: client.best_version(api, 1) for api in (USER_API, GROUP_API, MEMBER_API)}
    say(f"NAS : {result.dsm}")
    missing = [api for api, v in result.versions.items() if v is None]
    if missing:
        result.stopped = "API absente de ce DSM : " + ", ".join(missing)
        return result

    def step(label: str) -> Step:
        result.steps.append(Step(label))
        return result.steps[-1]

    def done(s: Step) -> None:
        say(s.line())

    # 1. Créer le compte, désactivé dès le départ.
    s = step(f"Créer le compte « {ESSAI_USER} », désactivé")
    if read_user(client) is not None:
        s.ok, s.note = True, "déjà présent : création non essayée"
    elif send(client, USER_API, "create", {"name": ESSAI_USER, "password": password,
                                           "description": DESCRIPTION, "expired": "now"}, s):
        user = read_user(client)
        s.ok = user is not None and disabled(user)
        s.note = "présent et désactivé" if s.ok else (
            "« absent »" if user is None else f"« expired = {user.get('expired')} »")
    done(s)
    if read_user(client) is None:
        result.stopped = "Compte d'essai absent : la suite est impossible."
        return result

    # 2. Description et e-mail.
    s = step("Changer la description et l'e-mail")
    if send(client, USER_API, "set", {"name": ESSAI_USER, "description": NEW_DESCRIPTION,
                                      "email": NEW_EMAIL}, s):
        user = read_user(client) or {}
        s.ok = user.get("description") == NEW_DESCRIPTION and user.get("email") == NEW_EMAIL
        s.note = (f"« {user.get('description')} », « {user.get('email')} »"
                  + ("" if disabled(user) else " ; ATTENTION : le compte n'est plus désactivé"))
        s.ok = s.ok and disabled(user)
    done(s)

    # 3. Groupe d'essai.
    s = step(f"Créer le groupe « {ESSAI_GROUP} »")
    if group_exists(client):
        s.ok, s.note = True, "déjà présent : création non essayée"
    elif send(client, GROUP_API, "create", {"name": ESSAI_GROUP, "description": DESCRIPTION}, s):
        s.ok = group_exists(client)
        s.note = "présent" if s.ok else "« absent »"
    done(s)

    # 4 et 5. Membre du groupe : ajout puis retrait.
    has_group = group_exists(client)
    for method, wanted, label in (("add", True, "Ajouter le compte au groupe"),
                                  ("remove", False, "Retirer le compte du groupe")):
        s = step(label)
        if not has_group:
            s.note = "groupe d'essai absent"
        elif send(client, MEMBER_API, method, {"group": ESSAI_GROUP, "name": [ESSAI_USER]}, s):
            inside = ESSAI_USER in members(client)
            s.ok = inside == wanted
            if not s.ok:
                s.note = "« membre »" if inside else "« pas membre »"
        done(s)

    # 6 et 7. Activer puis désactiver.
    for value, label in (("normal", "Activer le compte"), ("now", "Désactiver le compte")):
        s = step(label)
        if send(client, USER_API, "set", {"name": ESSAI_USER, "expired": value}, s):
            user = read_user(client)
            s.ok = disabled(user) == (value == "now")
            if not s.ok:
                s.note = f"« expired = {(user or {}).get('expired')} »"
        done(s)

    # Sécurité : le compte d'essai doit finir désactivé.
    try:
        if not disabled(read_user(client)):
            send(client, USER_API, "set", {"name": ESSAI_USER, "expired": "now"}, Step("sécurité"))
        result.left_disabled = disabled(read_user(client))
    except DsmError:
        result.left_disabled = False
    return result
