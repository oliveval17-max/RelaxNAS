"""Codes d'erreur de l'API DSM, traduits en messages compréhensibles.

Attention : les codes 400 à 410 n'ont ce sens que pour SYNO.API.Auth.
Sur une autre API, un 403 n'est PAS une demande de code 2FA.
"""

from __future__ import annotations

AUTH_API = "SYNO.API.Auth"

AUTH_ERRORS = {
    400: "Compte inexistant ou mot de passe incorrect",
    401: "Ce compte est désactivé sur le NAS",
    402: "Ce compte n'est pas administrateur du NAS : utilise un compte du groupe « administrators »",
    403: "Code de vérification en 2 étapes requis (2FA activée sur ce compte)",
    404: "Code 2FA incorrect",
    406: "La 2FA est imposée pour ce compte, mais elle n'est pas encore configurée : "
         "connecte-toi une fois à DSM dans le navigateur pour la mettre en place",
    407: "Ton adresse est bloquée par le NAS après trop d'essais ratés (blocage automatique). "
         "Débloque-la dans DSM depuis un autre appareil (Sécurité → Protection → Autoriser/Bloquer la liste), "
         "ou attends la fin du blocage",
    408: "Le mot de passe de ce compte a expiré : connecte-toi une fois à DSM dans le navigateur "
         "pour le changer, puis relance RelaxNAS",
    409: "Ce compte doit changer son mot de passe (c'est le cas après une réinitialisation du NAS) : "
         "connecte-toi une fois à DSM dans le navigateur pour le changer, puis relance RelaxNAS",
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


# Comptes (SYNO.Core.User) : relevé sur le DS411 (DSM 6.2.4) le 23/12/2026. Un mot de passe
# trop simple est refusé par les règles du NAS : 3121 en lot, 3103 en requête directe.
USER_API = "SYNO.Core.User"
PASSWORD_REFUSED = ("Mot de passe refusé : il ne respecte pas les règles de mot de passe du NAS "
                    "(longueur, majuscules, chiffres, caractères spéciaux, mots de passe faibles…)")
USER_ERRORS = {3121: PASSWORD_REFUSED, 3103: PASSWORD_REFUSED}


def friendly_error(code: int, api: str | None = None, default: str = "Erreur DSM") -> str:
    if api == AUTH_API and code in AUTH_ERRORS:
        return f"{AUTH_ERRORS[code]} (code {code})"  # le code aide au diagnostic
    if api == USER_API and code in USER_ERRORS:
        return f"{USER_ERRORS[code]} (code {code})"
    if code in GENERIC_ERRORS:
        return GENERIC_ERRORS[code]
    if code == 403:
        return "Appel refusé par DSM (code 403, pas une demande 2FA)"
    return f"{default} (code {code})"
