"""Plan d'action (dry-run) : compare les droits actuels et les droits souhaités.

Aucune modification n'est appliquée ici : ce module produit uniquement la
liste lisible des différences. L'application du profil arrivera en v0.3.
"""

from __future__ import annotations

RIGHT_LABELS = {
    "rw": "lecture/écriture",
    "r": "lecture seule",
    "deny": "pas d'accès",
    "custom": "personnalisé",
    "": "aucun",
}


def build_plan(
    current: dict[str, dict[str, str]],
    desired: dict[str, dict[str, str]],
) -> list[dict[str, str]]:
    """Compare deux matrices {dossier: {utilisateur: "rw"|"r"|""}}.

    Retourne une liste d'actions triées, chaque action décrivant une
    différence entre l'état actuel et l'état souhaité.
    """
    actions: list[dict[str, str]] = []
    for share in sorted(set(current) | set(desired)):
        cur = current.get(share, {})
        des = desired.get(share, {})
        for user in sorted(set(cur) | set(des)):
            c = cur.get(user, "")
            d = des.get(user, "")
            if c == d:
                continue
            if not c:
                kind = "ajout"
            elif not d:
                kind = "retrait"
            else:
                kind = "modification"
            actions.append(
                {
                    "share": share,
                    "user": user,
                    "kind": kind,
                    "current": RIGHT_LABELS.get(c, c),
                    "target": RIGHT_LABELS.get(d, d),
                    "label": (
                        f"{share} : {user} — {RIGHT_LABELS.get(c, c)} "
                        f"→ {RIGHT_LABELS.get(d, d)}"
                    ),
                }
            )
    return actions


def count_changes(actions: list[dict[str, str]]) -> dict[str, int]:
    counts = {"ajout": 0, "retrait": 0, "modification": 0}
    for action in actions:
        counts[action["kind"]] = counts.get(action["kind"], 0) + 1
    return counts
