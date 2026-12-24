"""Essai des dossiers partagés (v0.4) : RelaxNAS sait-il créer et modifier un dossier ?

Seul le dossier « RelaxEssai » peut être touché : le client refuse tout autre dossier, tout
renommage, tout chiffrement, et ne supprime jamais rien. Chaque étape est relue sur le NAS.
À la fin, le dossier (vide) reste : on le supprime à la main dans DSM.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from .dsm_client import ESSAI_SHARE, SHARE_API, DsmClient, DsmError
from .essai_comptes import Result, Step
from .inventory import API_NAMES, SESSION_ERRORS, SHARE_ADDITIONAL

DESCRIPTION = "Dossier d'essai RelaxNAS"
NEW_DESCRIPTION = "Dossier d'essai RelaxNAS (modifié)"


def read_share(client: DsmClient) -> dict[str, Any] | None:
    version = client.best_version(SHARE_API, 1) or 1
    try:
        data = client.call(SHARE_API, "list", version=version, params={"additional": SHARE_ADDITIONAL})
    except DsmError as exc:
        if exc.code in SESSION_ERRORS or exc.kind is not None:
            raise
        data = client.call(SHARE_API, "list", version=version)
    for share in (data or {}).get("shares", []):
        if isinstance(share, dict) and share.get("name") == ESSAI_SHARE:
            return share
    return None


def first_volume(client: DsmClient) -> str | None:
    """Volume du premier dossier partagé existant (on ne devine jamais un volume)."""
    data = client.call(SHARE_API, "list", version=client.best_version(SHARE_API, 1) or 1,
                       params={"additional": SHARE_ADDITIONAL})
    for share in (data or {}).get("shares", []):
        vol = share.get("vol_path") if isinstance(share, dict) else None
        if isinstance(vol, str) and vol.startswith("/volume"):
            return vol
    return None


def forms(method: str, info: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """Formes essayées : (nom, transport, paramètres). Le lot d'abord, comme l'interface DSM."""
    return [
        ("lot", "compound", {"name": ESSAI_SHARE, "shareinfo": info}),
        ("direct", "post", {"name": json.dumps(ESSAI_SHARE), "shareinfo": json.dumps(info)}),
        ("direct-nom-simple", "post", {"name": ESSAI_SHARE, "shareinfo": json.dumps(info)}),
    ]


def send(client: DsmClient, method: str, info: dict[str, Any], step: Step) -> bool:
    version = client.best_version(SHARE_API, 1) or 1
    for name, transport, params in forms(method, info):
        try:
            client.call(SHARE_API, method, version=version, params=params, http_method=transport)
        except DsmError as exc:
            step.errors.append(f"{name} : code {exc.code}" if exc.code else f"{name} : {exc}")
            if exc.code in SESSION_ERRORS or exc.kind is not None:
                raise
            continue
        step.sent, step.transport, step.variant = True, transport, name
        return True
    return False


def run_folders_test(client: DsmClient, say: Callable[[str], None] = print) -> Result:
    result = Result()
    client.write_enabled = True  # essai voulu (--essai-dossiers puis OUI)
    client.writable_shares = frozenset()
    client.writable_folders = frozenset({ESSAI_SHARE})
    client.api_info(API_NAMES)
    info = client.call("SYNO.DSM.Info", "getinfo", version=client.best_version("SYNO.DSM.Info", 2) or 1)
    result.dsm = f"{(info or {}).get('model', '?')} · {(info or {}).get('version_string', '?')}"
    result.versions = {SHARE_API: client.best_version(SHARE_API, 1)}
    say(f"NAS : {result.dsm}")
    if result.versions[SHARE_API] is None:
        result.stopped = "API absente de ce DSM : " + SHARE_API
        return result
    vol = first_volume(client)
    if vol is None:
        result.stopped = "Aucun dossier partagé existant : impossible de savoir sur quel volume créer l'essai."
        return result

    def step(label: str) -> Step:
        result.steps.append(Step(label))
        return result.steps[-1]

    base = {"name": ESSAI_SHARE, "vol_path": vol, "enable_recycle_bin": True,
            "recycle_bin_admin_only": True}

    s = step(f"Créer le dossier « {ESSAI_SHARE} » sur {vol}")
    if read_share(client) is not None:
        s.ok, s.note = True, "déjà présent : création non essayée"
    elif send(client, "create", {**base, "name_org": "", "desc": DESCRIPTION}, s):
        share = read_share(client)
        s.ok = share is not None
        s.note = "présent" if s.ok else "« absent »"
    say(s.line())
    share = read_share(client)
    if share is None:
        result.stopped = "Dossier d'essai absent : la suite est impossible."
        return result
    vol = share.get("vol_path") or vol

    changes = (("Changer la description", {"desc": NEW_DESCRIPTION}, "desc", NEW_DESCRIPTION),
               ("Désactiver la corbeille", {"enable_recycle_bin": False}, "enable_recycle_bin", False),
               ("Réactiver la corbeille", {"enable_recycle_bin": True}, "enable_recycle_bin", True))
    current = {"desc": share.get("desc") or "", "enable_recycle_bin": bool(share.get("enable_recycle_bin")),
               "recycle_bin_admin_only": bool(share.get("recycle_bin_admin_only", True))}
    for label, change, key, wanted in changes:
        s = step(label)
        info = {"name": ESSAI_SHARE, "name_org": ESSAI_SHARE, "vol_path": vol, **current, **change}
        if send(client, "set", info, s):
            got = (read_share(client) or {}).get(key)
            got = (got or "") if key == "desc" else bool(got)
            s.ok = got == wanted
            if s.ok:
                current[key] = wanted
            else:
                s.note = f"« {got} »"
        say(s.line())
    return result
