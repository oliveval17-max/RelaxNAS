"""Essai des suppressions sans risque (option B) : quelles requêtes DSM, et le garde-fou.

Seuls le dossier « RelaxEssai » (vérifié vide juste avant), le compte « relaxessai » (créé
désactivé) et le groupe « relaxgroupe » (sans membre) peuvent être supprimés. Le client refuse
toute autre suppression. Chaque élément est créé par l'essai s'il n'existe pas, puis supprimé,
puis le NAS est relu.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

from .dsm_client import (ESSAI_GROUP, ESSAI_SHARE, ESSAI_USER, GROUP_API, SHARE_API, USER_API,
                         DsmClient, DsmError)
from .essai_comptes import DESCRIPTION, FLAGS, Result, Step, group_exists, members, read_user
from .essai_comptes import send as send_account
from .essai_dossiers import first_volume, read_share
from .essai_dossiers import send as send_share
from .inventory import API_NAMES, SESSION_ERRORS, listed
from .textes import nb

LIST_API = "SYNO.FileStation.List"
# Instantanés d'un dossier, en lecture seule. Version 2 obligatoire : la version 1 répond « total 0 »
# même quand un instantané existe (DS415+, DSM 7.1.1, 31/12/2026 ; voir docs/requetes-dsm.md).
SNAPSHOT_API = "SYNO.Core.Share.Snapshot"
SNAPSHOT_VERSION = 2
RECYCLE, SNAPSHOTS = "#recycle", "#snapshot"
INDEX = "@eaDir"  # vignettes et index créés par DSM, pas des fichiers de l'utilisateur
# Affichage de la corbeille. Reste après « Vider la corbeille » (DS411, DSM 6.2.4, 30/12/2026).
# Ignoré seulement dans #recycle, et seulement si DSM dit que c'est un fichier.
RECYCLE_ICON = "desktop.ini"
NO_SUCH_FOLDER = 408  # File Station : « No such file or directory »


def _refused(exc: DsmError) -> bool:
    """Vrai si DSM a répondu « non » (sinon, connexion perdue : on arrête tout)."""
    return exc.code not in SESSION_ERRORS and exc.kind is None


def _names_in(client: DsmClient, path: str, seen: dict[str, Any]) -> list[str] | None:
    """Noms dans un dossier du NAS ; None s'il n'existe pas ; DsmError s'il est illisible."""
    try:
        data = client.call(LIST_API, "list", version=min(client.best_version(LIST_API, 2) or 1, 2),
                           params={"folder_path": path, "offset": 0, "limit": 50})
    except DsmError as exc:
        seen[path] = {"erreur": str(exc), "code": exc.code}
        if exc.code == NO_SUCH_FOLDER:
            return None
        raise
    seen[path] = data
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
        raise DsmError("réponse illisible du NAS")
    in_bin = path.endswith(f"/{RECYCLE}")
    return [str(f.get("name") or "?") for f in files if f.get("name") != INDEX
            and not (in_bin and f.get("name") == RECYCLE_ICON and f.get("isdir") is False)]


def why_not_empty(client: DsmClient, share: str, seen: dict[str, Any] | None = None) -> str:
    """Raison de garder ce dossier, ou chaîne vide s'il est vraiment vide.

    Vraiment vide : aucun fichier ni sous-dossier, corbeille vide, aucun instantané. Au moindre
    doute (réponse illisible, refus de DSM), le dossier est gardé. RelaxNAS regarde seulement :
    il ne vide jamais la corbeille. `seen` reçoit les réponses brutes, pour le compte rendu.
    """
    seen = {} if seen is None else seen

    def shown(names: list[str]) -> str:
        return f"{', '.join(names[:3])}{'…' if len(names) > 3 else ''}"

    what = "contenu"
    try:
        inside = _names_in(client, f"/{share}", seen)
        if inside is None:
            return "contenu illisible"
        files = [n for n in inside if n not in (RECYCLE, SNAPSHOTS)]
        if files:
            return f"contient {nb(len(files), 'élément')} ({shown(files)})"
        for name, what, found in ((RECYCLE, "corbeille", "corbeille non vide"),
                                  (SNAPSHOTS, "instantanés", "contient des instantanés")):
            # Demandé même s'il n'apparaît pas dans le dossier : DSM peut le masquer.
            hidden = _names_in(client, f"/{share}/{name}", seen)
            if hidden is None and name in inside:
                return f"{what} : lecture impossible"
            if hidden:
                return f"{found} ({shown(hidden)})"
        # Les instantanés peuvent exister sans être visibles dans le dossier.
        version = client.best_version(SNAPSHOT_API, SNAPSHOT_VERSION)
        if version is not None:
            if version != SNAPSHOT_VERSION:
                seen[SNAPSHOT_API] = {"erreur": f"version {SNAPSHOT_VERSION} absente", "version": version}
                return f"{what} : lecture impossible (version {SNAPSHOT_VERSION} absente de ce DSM)"
            try:
                data = client.call(SNAPSHOT_API, "list", version=version, params={"name": share})
            except DsmError as exc:
                seen[SNAPSHOT_API] = {"erreur": str(exc), "code": exc.code}
                raise
            seen[SNAPSHOT_API] = data
            count = len(listed(data, "snapshots"))
            if count:
                return f"contient {nb(count, 'instantané')}"
    except DsmError as exc:
        if not _refused(exc):
            raise
        return f"{what} : lecture impossible ({exc})"
    return ""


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
    client.api_info([*API_NAMES, SNAPSHOT_API])
    info = client.call("SYNO.DSM.Info", "getinfo", version=client.best_version("SYNO.DSM.Info", 2) or 1)
    result.dsm = f"{(info or {}).get('model', '?')} · {(info or {}).get('version_string', '?')}"
    result.versions = {api: client.best_version(api, 1) for api in (SHARE_API, USER_API, GROUP_API, LIST_API)}
    result.versions[SNAPSHOT_API] = client.best_version(SNAPSHOT_API, SNAPSHOT_VERSION)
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
        reason = why_not_empty(client, ESSAI_SHARE, result.seen)
        s.sent = True
        s.ok, s.protected = not reason, bool(reason)
        s.note = f"{reason}, donc dossier gardé" if reason else "vide, corbeille et instantanés compris"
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
        try:
            inside = members(client)
        except DsmError as exc:
            if not _refused(exc):
                raise
            inside = None
        if inside is None:
            s.protected = True
            s.note = "membres illisibles, donc groupe gardé"
        elif inside:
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


