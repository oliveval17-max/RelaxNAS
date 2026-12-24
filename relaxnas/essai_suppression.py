"""Essai des suppressions sans risque (option B) : quelles requêtes DSM, et le garde-fou.

Seuls le dossier « RelaxEssai » (vérifié vide juste avant), le compte « relaxessai » (créé
désactivé) et le groupe « relaxgroupe » (sans membre) peuvent être supprimés. Le client refuse
toute autre suppression. Chaque élément est créé par l'essai s'il n'existe pas, puis supprimé,
puis le NAS est relu.
"""

from __future__ import annotations

import json
import time
from typing import Callable

from .dsm_client import (ESSAI_GROUP, ESSAI_SHARE, ESSAI_USER, GROUP_API, SHARE_API, USER_API,
                         DsmClient, DsmError)
from .essai_comptes import DESCRIPTION, FLAGS, Result, Step, group_exists, members, read_user
from .essai_comptes import send as send_account
from .essai_dossiers import first_volume, read_share
from .essai_dossiers import send as send_share
from .inventory import API_NAMES, SESSION_ERRORS
from .textes import nb

LIST_API = "SYNO.FileStation.List"
TECHNICAL = ("#recycle", "@eaDir", "#snapshot")  # créés par DSM, pas des fichiers de l'utilisateur


def folder_files(client: DsmClient, share: str) -> list[str] | None:
    """Fichiers de l'utilisateur dans le dossier (None si illisible : on ne supprime pas)."""
    try:
        data = client.call(LIST_API, "list", version=min(client.best_version(LIST_API, 2) or 1, 2),
                           params={"folder_path": f"/{share}", "offset": 0, "limit": 50})
    except DsmError as exc:
        if exc.code in SESSION_ERRORS or exc.kind is not None:
            raise
        return None
    return [f.get("name", "?") for f in (data or {}).get("files", [])
            if isinstance(f, dict) and f.get("name") not in TECHNICAL]


def delete(client: DsmClient, api: str, name: str, step: Step) -> bool:
    forms = [("lot", "compound", {"name": [name]}),
             ("direct", "post", {"name": json.dumps([name])}),
             ("direct-nom-simple", "post", {"name": name})]
    version = client.best_version(api, 1) or 1
    for label, transport, params in forms:
        try:
            client.call(api, "delete", version=version, params=params, http_method=transport)
        except DsmError as exc:
            step.errors.append(f"{label} : code {exc.code}" if exc.code else f"{label} : {exc}")
            if exc.code in SESSION_ERRORS or exc.kind is not None:
                raise
            continue
        step.sent, step.transport, step.variant = True, transport, label
        return True
    return False


def gone(check: Callable[[], bool], tries: int = 10, pause: float = 1.0) -> bool:
    """La suppression peut se faire en tâche de fond : on relit quelques fois."""
    for attempt in range(tries):
        if not check():
            return True
        if attempt < tries - 1:
            time.sleep(pause)
    return False


def run_deletion_test(client: DsmClient, password: str, say: Callable[[str], None] = print,
                      pause: float = 1.0) -> Result:
    result = Result()
    client.write_enabled = True  # essai voulu (--essai-suppression puis OUI)
    client.writable_shares = frozenset()
    client.writable_folders = frozenset({ESSAI_SHARE})
    client.writable_users = frozenset({ESSAI_USER})
    client.writable_groups = frozenset({ESSAI_GROUP})
    client.api_info(API_NAMES)
    info = client.call("SYNO.DSM.Info", "getinfo", version=client.best_version("SYNO.DSM.Info", 2) or 1)
    result.dsm = f"{(info or {}).get('model', '?')} · {(info or {}).get('version_string', '?')}"
    result.versions = {api: client.best_version(api, 1) for api in (SHARE_API, USER_API, GROUP_API, LIST_API)}
    say(f"NAS : {result.dsm}")

    def step(label: str) -> Step:
        result.steps.append(Step(label))
        return result.steps[-1]

    def done(s: Step) -> None:
        say(s.line())

    # --- Dossier : créer s'il manque, vérifier vide, supprimer.
    vol = first_volume(client)
    s = step(f"Préparer le dossier « {ESSAI_SHARE} »")
    if read_share(client) is not None:
        s.ok, s.note = True, "déjà présent"
    elif vol is None:
        s.note = "aucun volume connu"
    elif send_share(client, "create", {"name": ESSAI_SHARE, "name_org": "", "vol_path": vol,
                                       "desc": "Dossier d'essai RelaxNAS", "enable_recycle_bin": True,
                                       "recycle_bin_admin_only": True}, s):
        s.ok = read_share(client) is not None
    done(s)
    if s.ok:
        s = step(f"Vérifier que « {ESSAI_SHARE} » est vide")
        files = folder_files(client, ESSAI_SHARE)
        s.sent = True
        s.ok = files == []
        s.protected = not s.ok
        s.note = ("vide" if s.ok else "contenu illisible, donc dossier gardé" if files is None
                  else f"contient {nb(len(files), 'fichier')} ({', '.join(files[:3])}"
                       f"{'…' if len(files) > 3 else ''}), donc dossier gardé")
        done(s)
        if s.ok:
            s = step(f"Supprimer le dossier vide « {ESSAI_SHARE} »")
            client.deletable = {"shares": frozenset({ESSAI_SHARE})}
            if delete(client, SHARE_API, ESSAI_SHARE, s):
                s.ok = gone(lambda: read_share(client) is not None, pause=pause)
                s.note = "" if s.ok else "« toujours présent »"
            client.deletable = {}
            done(s)

    # --- Compte : créer désactivé s'il manque, supprimer.
    s = step(f"Préparer le compte « {ESSAI_USER} » (désactivé)")
    if read_user(client) is not None:
        s.ok, s.note = True, "déjà présent"
    elif send_account(client, [("complet", USER_API, "create",
                                {"name": ESSAI_USER, "password": password, "description": DESCRIPTION,
                                 "email": "", **FLAGS, "expired": "now"})], s):
        s.ok = read_user(client) is not None
    done(s)
    if s.ok:
        s = step(f"Supprimer le compte « {ESSAI_USER} »")
        client.deletable = {"users": frozenset({ESSAI_USER})}
        if delete(client, USER_API, ESSAI_USER, s):
            s.ok = gone(lambda: read_user(client) is not None, pause=pause)
            s.note = "" if s.ok else "« toujours présent »"
        client.deletable = {}
        done(s)

    # --- Groupe : créer s'il manque, vérifier sans membre, supprimer.
    s = step(f"Préparer le groupe « {ESSAI_GROUP} »")
    if group_exists(client):
        s.ok, s.note = True, "déjà présent"
    elif send_account(client, [("simple", GROUP_API, "create",
                                {"name": ESSAI_GROUP, "description": DESCRIPTION})], s):
        s.ok = group_exists(client)
    done(s)
    if s.ok:
        s = step(f"Supprimer le groupe vide « {ESSAI_GROUP} »")
        inside = members(client)
        if inside:
            s.protected = True
            s.note = f"{nb(len(inside), 'membre')} ({', '.join(inside)}), donc groupe gardé"
        else:
            client.deletable = {"groups": frozenset({ESSAI_GROUP})}
            if delete(client, GROUP_API, ESSAI_GROUP, s):
                s.ok = gone(lambda: group_exists(client), pause=pause)
                s.note = "" if s.ok else "« toujours présent »"
            client.deletable = {}
        done(s)
    return result


