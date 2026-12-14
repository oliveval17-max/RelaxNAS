"""Codes d'erreur de l'API DSM, traduits en messages compréhensibles.

Attention : les codes 400 à 410 n'ont ce sens que pour SYNO.API.Auth.
Sur une autre API, un 403 n'est PAS une demande de code 2FA.
"""

from __future__ import annotations

AUTH_API = "SYNO.API.Auth"

AUTH_ERRORS = {
    400: "Compte inexistant ou mot de passe incorrect",
    401: "Compte désactivé",
    402: "Droits insuffisants (le compte n'est pas administrateur ?)",
    403: "Code de vérification en 2 étapes requis (2FA activée sur ce compte)",
    404: "Code 2FA incorrect",
    406: "La 2FA est imposée pour ce compte",
    407: "Adresse IP bloquée par l'auto-block du NAS (trop de tentatives)",
    408: "Mot de passe expiré",
    409: "Le mot de passe doit être changé",
}

GENERIC_ERRORS = {
    100: "Erreur inconnue",
    101: "Paramètre invalide",
    102: "API inexistante sur ce DSM",
    103: "Méthode inexistante pour cette API",
    104: "Version d'API non supportée",
    105: "Privilèges insuffisants pour cette opération",
    106: "Session expirée",
    107: "Requête interrompue",
    108: "Session interrompue par une connexion simultanée",
    119: "Identifiant de session invalide (SID)",
}


def friendly_error(code: int, api: str | None = None, default: str = "Erreur DSM") -> str:
    if api == AUTH_API and code in AUTH_ERRORS:
        return AUTH_ERRORS[code]
    if code in GENERIC_ERRORS:
        return GENERIC_ERRORS[code]
    if code == 403:
        return "Appel refusé par DSM (code 403, pas une demande 2FA)"
    return f"{default} (code {code})"
