"""Envoyer un changement au NAS et dire honnêtement ce qu'il est devenu.

Commun aux droits, aux comptes et aux dossiers. Une fois la requête partie, une erreur ne
prouve pas que rien n'a changé : le NAS a pu agir sans que sa réponse arrive. On relit donc
le NAS pour trancher ; si c'est impossible, le changement est « incertain », jamais « échec »,
et le retour arrière reste proposé.
"""

from __future__ import annotations

from typing import Any, Callable

from .dsm_client import DsmError, ReadOnlyViolation
from .inventory import SESSION_ERRORS

# Changements que le retour arrière doit couvrir : tout ce qui a pu modifier le NAS.
SENT_STATUSES = ("appliqué", "différent", "incertain")
MARKS = {"appliqué": "✓", "différent": "≠", "incertain": "?", "échec": "✗", "non tenté": "·"}

VERIFIED = "réponse du NAS perdue, mais changement vérifié à la relecture"
ALREADY = "déjà comme avant, rien à faire"
CHECK = "vérifie dans DSM, ou relis le NAS"
VAGUE_CODES = (None, -1, 100, 107)  # erreur inconnue, requête interrompue : le NAS a pu agir


def message(exc: Exception) -> str:
    if not isinstance(exc, DsmError):
        return f"réponse inattendue du NAS ({type(exc).__name__})"
    lost = exc.code in SESSION_ERRORS or exc.kind is not None
    return f"{exc} (connexion perdue)" if lost else str(exc)


def certain_refusal(exc: Exception) -> bool:
    """Vrai si l'on est sûr que rien n'a changé : garde-fou, ou refus chiffré de DSM."""
    if isinstance(exc, ReadOnlyViolation):
        return True
    return isinstance(exc, DsmError) and exc.code not in VAGUE_CODES


def send_and_check(send: Callable[[], Any], read: Callable[[], Any], done: Callable[[Any], bool],
                   untouched: Callable[[Any], bool]) -> tuple[str, Any, str]:
    """Envoie, relit, et renvoie (statut, valeur relue, explication).

    `done(valeur)` : le NAS a l'état voulu ; `untouched(valeur)` : il a encore l'état d'avant.
    """
    lost: Exception | None = None
    try:
        send()
    except Exception as exc:  # noqa: BLE001 — toute erreur après l'envoi doit être tranchée
        if certain_refusal(exc):
            return "échec", None, message(exc)
        lost = exc
    try:
        value = read()
    except Exception as exc:  # noqa: BLE001
        return "incertain", None, (f"envoyé, mais le NAS n'a pas pu être relu : "
                                   f"{message(lost or exc)} ; {CHECK}")
    if done(value):
        return "appliqué", value, VERIFIED if lost else ""
    if lost and untouched(value):
        if isinstance(lost, DsmError) and lost.kind in ("timeout", "unreachable"):
            # Le NAS travaille peut-être encore : il peut l'appliquer après cette relecture.
            return "incertain", None, (f"pas encore visible sur le NAS, qui peut l'appliquer plus "
                                       f"tard : {message(lost)} ; {CHECK}")
        return "échec", value, message(lost)
    return "différent", value, ""
