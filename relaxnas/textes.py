"""Petits outils de rédaction : accords en nombre et résumés en français simple.

But : ne jamais afficher « 1 disque(s) » ou « 0 risqué(s) » à un débutant.
"""

from __future__ import annotations

# (singulier, pluriel) pour les mots qu'on accorde le plus souvent
MOTS = {
    "point": ("point", "points"),
    "disque": ("disque", "disques"),
    "volume": ("volume", "volumes"),
    "administrateur": ("administrateur", "administrateurs"),
    "différence": ("différence", "différences"),
    "ajout": ("ajout", "ajouts"),
    "retrait": ("retrait", "retraits"),
    "modification": ("modification", "modifications"),
    "essai": ("essai", "essais"),
}

MISSING_PDF = ("Il manque un composant pour créer le PDF. Dans le dossier de RelaxNAS, lance : "
               "python -m pip install -r requirements.txt")


def nb(n: int, mot: str, pluriel: str | None = None) -> str:
    """nb(1, "disque") → « 1 disque » ; nb(3, "disque") → « 3 disques »."""
    singulier, plur = MOTS.get(mot, (mot, pluriel or mot + "s"))
    if pluriel:
        plur = pluriel
    return f"{n} {singulier if abs(n) <= 1 else plur}"


def accord(n: int, singulier: str, pluriel: str) -> str:
    """Choisit la forme du mot seul : accord(2, "actif", "actifs") → « actifs »."""
    return singulier if abs(n) <= 1 else pluriel


def resume_bilan(counts: dict[str, int], complet: bool = False) -> str:
    """Phrase courte et rassurante quand il n'y a rien de grave.

    Exemples :
    - « Aucun point risqué · 2 points à améliorer · 15 points conformes »
    - « 1 point risqué · 3 points à améliorer · 14 points conformes »
    """
    risk, warn, ok = counts.get("risk", 0), counts.get("warn", 0), counts.get("ok", 0)
    parts = [
        "Aucun point risqué" if risk == 0 else f"{nb(risk, 'point')} {accord(risk, 'risqué', 'risqués')}",
        "rien à améliorer" if warn == 0 else f"{nb(warn, 'point')} à améliorer",
        f"{nb(ok, 'point')} {accord(ok, 'conforme', 'conformes')}",
    ]
    verified = counts.get("verified", 0)
    if verified:
        parts.append(f"{nb(verified, 'point')} {accord(verified, 'vérifié', 'vérifiés')} par toi")
    if complet:
        info, unknown = counts.get("info", 0), counts.get("unknown", 0)
        parts.append(f"{nb(info, 'information')}")
        parts.append(f"{nb(unknown, 'point')} non {accord(unknown, 'vérifié', 'vérifiés')}")
    return " · ".join(parts)


def resume_changements(counts: dict[str, int]) -> str:
    total = sum(counts.values())
    if not total:
        return "Aucun changement"
    return (f"{nb(total, 'différence')} : {nb(counts.get('ajout', 0), 'ajout')}, "
            f"{nb(counts.get('retrait', 0), 'retrait')}, "
            f"{nb(counts.get('modification', 0), 'modification')}")
