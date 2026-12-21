"""Essai d'écriture (v0.3) : vérifie que RelaxNAS sait changer un droit, sans rien risquer.

Seuls le dossier « RelaxTest » et le compte « relaxtest » sont touchés : le client
refuse toute autre écriture. Chaque changement est relu sur le NAS pour vérifier
qu'il a vraiment eu lieu, puis le droit de départ est remis.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from .dsm_client import PERMISSION_API, TEST_ACCOUNT, TEST_SHARE, DsmClient, DsmError
from .inventory import API_NAMES, SESSION_ERRORS, Inventory
from .planner import RIGHT_LABELS

# Ordre de l'essai : chaque droit simple, puis « aucun » (non relevé dans DSM : on vérifie).
SEQUENCE = ("rw", "r", "deny", "")
# Lot d'abord (forme de l'interface DSM pour ce changement), requête directe en secours.
TRANSPORTS = ("compound", "post")


@dataclass
class Step:
    wanted: str
    sent: bool = False
    transport: str = ""
    read_back: str | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.sent and self.read_back == self.wanted

    def line(self) -> str:
        wanted = RIGHT_LABELS[self.wanted]
        if not self.sent:
            return f"[ÉCHEC]    {wanted} : refusé par le NAS ({self.error})"
        if self.read_back is None:
            return f"[ÉCHEC]    {wanted} : envoyé, mais relecture impossible ({self.error})"
        got = RIGHT_LABELS.get(self.read_back, self.read_back)
        if self.ok:
            return f"[RÉUSSI]   {wanted} : relu « {got} »"
        return f"[DIFFÉRENT] {wanted} : envoyé, mais le NAS relit « {got} »"


@dataclass
class Result:
    dsm: str = ""
    start: str | None = None
    steps: list[Step] = field(default_factory=list)
    restored: bool | None = None
    stopped: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for step, raw in zip(self.steps, data["steps"]):
            raw["ok"] = step.ok
        return data


def read_right(client: DsmClient) -> str | None:
    """Droit actuel de relaxtest sur RelaxTest, relu sur le NAS ; None si le dossier est absent."""
    inventory = Inventory(client)
    inventory.sections["shares"] = {"shares": [{"name": TEST_SHARE}]}
    inventory.collect_share_permissions()
    rights = (inventory.sections.get("share_rights") or {}).get(TEST_SHARE)
    if rights is None:
        problems = inventory.errors + inventory.warnings
        detail = problems[-1]["error"] if problems else "raison inconnue"
        raise DsmError(f"Droits de « {TEST_SHARE} » illisibles : {detail}")
    return rights.get(TEST_ACCOUNT, "")


def check_setup(client: DsmClient) -> str:
    """Message d'erreur si le dossier ou le compte de test manque, sinon chaîne vide."""
    shares = client.call("SYNO.Core.Share", "list", version=client.best_version("SYNO.Core.Share", 1) or 1)
    users = client.call("SYNO.Core.User", "list", version=client.best_version("SYNO.Core.User", 1) or 1)
    missing = []
    if TEST_SHARE not in {s.get("name") for s in (shares or {}).get("shares", [])}:
        missing.append(f"le dossier partagé « {TEST_SHARE} »")
    if TEST_ACCOUNT not in {u.get("name") for u in (users or {}).get("users", [])}:
        missing.append(f"le compte « {TEST_ACCOUNT} »")
    if not missing:
        return ""
    return ("Il manque " + " et ".join(missing) + ". Crée-les d'abord dans DSM "
            "(compte sans aucun droit), puis relance l'essai.")


def write(client: DsmClient, right: str, version: int, preferred: list[str]) -> str:
    """Envoie le droit ; renvoie le transport qui a marché. Lève la dernière erreur sinon."""
    last = DsmError("aucun essai")
    for transport in preferred:
        try:
            client.write_test_permission(right, version, transport)
        except DsmError as exc:
            last = exc
            if exc.code in SESSION_ERRORS or exc.kind is not None:
                break
            continue
        if transport in preferred:  # le gagnant passe en tête pour la suite
            preferred.remove(transport)
            preferred.insert(0, transport)
        return transport
    raise last


def run_test(client: DsmClient, say: Callable[[str], None] = print) -> Result:
    result = Result()
    client.api_info(API_NAMES)
    info = client.call("SYNO.DSM.Info", "getinfo", version=client.best_version("SYNO.DSM.Info", 2) or 1)
    result.dsm = f"{(info or {}).get('model', '?')} · {(info or {}).get('version_string', '?')}"
    say(f"NAS : {result.dsm}")
    problem = check_setup(client)
    if problem:
        result.stopped = problem
        return result
    version = client.best_version(PERMISSION_API, 1)
    if version is None:
        result.stopped = f"API {PERMISSION_API} absente de ce DSM."
        return result
    start = read_right(client)
    result.start = start
    if start == "custom":
        result.stopped = (f"« {TEST_ACCOUNT} » a des droits « personnalisés » sur « {TEST_SHARE} » : "
                          "RelaxNAS n'y touche pas. Dans DSM, coche « Pas d'accès » pour lui, puis relance.")
        return result
    say(f"Droit de départ : {RIGHT_LABELS.get(start, start)}")

    preferred = list(TRANSPORTS)
    for wanted in SEQUENCE:
        step = Step(wanted)
        result.steps.append(step)
        try:
            step.transport = write(client, wanted, version, preferred)
            step.sent = True
            step.read_back = read_right(client)
        except DsmError as exc:
            step.error = str(exc)
        say(step.line())
        if not step.ok:
            result.stopped = "Essai arrêté au premier écart."
            break

    # Remise du droit de départ, et relecture pour le prouver.
    try:
        if read_right(client) != start:
            write(client, start, version, preferred)
        result.restored = read_right(client) == start
    except DsmError:
        result.restored = False
    return result
