"""Bilan de sécurité d'un NAS, en langage simple, à partir d'un instantané.

Aucun appel au NAS ici : tout est calculé sur l'instantané lu par Inventory.
Chaque point a un statut :
- "ok"      conforme
- "warn"    à améliorer
- "risk"    risqué
- "info"    information (jamais un reproche : ex. la 2FA, qui reste un choix)
- "unknown" non vérifié (réglage non lu sur ce NAS)

Les noms de champs de DSM varient selon les versions : la lecture est tolérante
(recherche d'une clé parmi plusieurs noms possibles). Un champ introuvable
donne « non vérifié », jamais un faux « conforme ».
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Iterable

from .textes import accord, nb, resume_bilan

STATUS_LABELS = {
    "risk": "Risqué",
    "warn": "À améliorer",
    "ok": "Conforme",
    "info": "Information",
    "unknown": "Non vérifié",
    "verified": "Vérifié par toi",
}
STATUS_ORDER = ["risk", "warn", "ok", "verified", "info", "unknown"]

CATEGORIES = [
    ("accounts", "Comptes"),
    ("passwords", "Mots de passe"),
    ("access", "Accès au NAS"),
    ("protection", "Protections"),
    ("services", "Services ouverts"),
    ("updates", "Mises à jour"),
    ("disks", "Disques et volumes"),
    ("network", "Réseau et identité"),
]

_MISSING = object()


@dataclass
class Finding:
    id: str
    category: str
    title: str
    status: str
    detail: str
    advice: str = ""
    help: str = ""      # infobulle : à quoi sert ce réglage, en mots simples
    where: str = ""     # où le régler dans DSM
    verified_on: str = ""  # date où l'utilisateur a vérifié lui-même ce point (verified.py)

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


# ---------------------------------------------------------------- lecture tolérante


def find(data: Any, *keys: str, default: Any = _MISSING) -> Any:
    """Première valeur trouvée pour l'une des clés, en cherchant aussi en profondeur."""
    if isinstance(data, dict):
        for key in keys:
            if key in data:
                return data[key]
        for value in data.values():
            found = find(value, *keys)
            if found is not _MISSING:
                return found
    elif isinstance(data, list):
        for value in data:
            found = find(value, *keys)
            if found is not _MISSING:
                return found
    return default


def as_bool(value: Any) -> bool | None:
    if value is _MISSING or value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "yes", "on", "1", "enable", "enabled"):
            return True
        if text in ("false", "no", "off", "0", "disable", "disabled", "none", ""):
            return False
    return None


def as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------- chemins dans DSM

# (DSM 6, DSM 7) pour chaque point, vérifiés un par un dans l'interface : DSM 7 sur le
# DS415+ (DSM 7.1.1) le 19/12/2026, DSM 6 sur le DS411 (DSM 6.2.4) le 21/12/2026.
P = "Panneau de configuration → "
MENU_PATHS: dict[str, tuple[str, str]] = {
    "account_admin": (P + "Utilisateur → sélectionner « admin » → Modifier → « Désactiver ce compte »",
                      P + "Utilisateur et groupe → Utilisateur → sélectionner « admin » → Modifier → « Désactiver ce compte »"),
    "account_guest": (P + "Utilisateur → sélectionner « guest » → Modifier → « Désactiver ce compte »",
                      P + "Utilisateur et groupe → Utilisateur → sélectionner « guest » → Modifier → « Désactiver ce compte »"),
    "admin_count": (P + "Groupe → administrators → « Modifier les membres »",
                    P + "Utilisateur et groupe → Groupe → administrators → Modifier → Membres"),
    "http_members": (P + "Groupe → http → « Modifier les membres »",
                     P + "Utilisateur et groupe → Groupe → http → Modifier → Membres"),
    "2fa": (P + "Utilisateur → Avancé → Vérification en 2 étapes",
            P + "Sécurité → Compte → Authentification à 2 facteurs"),
    "account_protection": (P + "Sécurité → Compte → Protection du compte",
                           P + "Sécurité → Compte → Protection du compte"),
    "password_rules": (P + "Utilisateur → Avancé → Configuration du mot de passe",
                       P + "Utilisateur et groupe → Avancé → Configuration du mot de passe"),
    "password_expiry": (P + "Utilisateur → Avancé → Expiration du mot de passe",
                        P + "Utilisateur et groupe → Avancé → Expiration du mot de passe"),
    "password_change_right": (P + "Utilisateur → sélectionner le compte → Modifier → « Ne pas autoriser l'utilisateur à changer le mot de passe du compte »",
                              P + "Utilisateur et groupe → Utilisateur → Modifier → « Ne pas autoriser l'utilisateur à changer le mot de passe du compte »"),
    "certificate": (P + "Sécurité → Certificat", P + "Sécurité → Certificat"),
    "https_redirect": (P + "Réseau → Paramètres DSM → « Rediriger automatiquement les connexions HTTP vers HTTPS »",
                       P + "Portail de connexion → DSM → Services Web → « Rediriger automatiquement les connexions HTTP vers HTTPS »"),
    "ports": (P + "Réseau → Paramètres DSM", P + "Portail de connexion → DSM → Services Web"),
    "autoblock": (P + "Sécurité → Compte → Blocage auto", P + "Sécurité → Protection → Blocage auto"),
    "firewall": (P + "Sécurité → Pare-feu", P + "Sécurité → Pare-feu"),
    "dos": (P + "Sécurité → Protection → Protection DoS", P + "Sécurité → Protection → Protection DoS"),
    "ssh": (P + "Terminal & SNMP → Terminal", P + "Terminal & SNMP → Terminal"),
    "telnet": (P + "Terminal & SNMP → Terminal", P + "Terminal & SNMP → Terminal"),
    "snmp": (P + "Terminal & SNMP → SNMP", P + "Terminal & SNMP → SNMP"),
    "rsync": (P + "Services de fichiers → rsync", P + "Services de fichiers → rsync"),
    "ftp": (P + "Services de fichiers → FTP → FTP / FTPS", P + "Services de fichiers → FTP → FTP / FTPS"),
    "smb1": (P + "Services de fichiers → SMB/AFP/NFS → SMB → Paramètres avancés → Protocole SMB minimum",
             P + "Services de fichiers → SMB → Paramètres avancés → Général → Protocole SMB minimum"),
    "quickconnect": (P + "Accès externe → QuickConnect", P + "Accès externe → QuickConnect"),
    "upnp": (P + "Accès externe → Configuration du routeur",
             P + "Accès externe → Configuration du routeur (ne pas lancer l'assistant « Configurer le routeur » sans raison : il peut ouvrir des ports sur la box)"),
    "dsm_version": (P + "Mise à jour et restauration → Mise à jour du DSM",
                    P + "Mise à jour et restauration → Mise à jour du DSM"),
    "update_available": (P + "Mise à jour et restauration → Mise à jour du DSM",
                         P + "Mise à jour et restauration → Mise à jour du DSM"),
    "auto_update": (P + "Mise à jour et restauration → Mise à jour du DSM → Options de mise à jour",
                    P + "Mise à jour et restauration → Mise à jour du DSM → Options de mise à jour"),
    "identity": (P + "Réseau → Général", P + "Réseau → Général"),
    "ip": (P + "Réseau → Interface réseau → LAN → Modifier", P + "Réseau → Interface réseau → LAN 1 → Modifier"),
    "ipv6": ("Interface de la box (pare-feu IPv6) ou " + P + "Sécurité → Pare-feu",
             "Interface de la box (pare-feu IPv6) ou " + P + "Sécurité → Pare-feu"),
    "ntp": (P + "Options régionales → Temps → Paramètres de l'heure", P + "Options régionales → Temps → Paramètres de l'heure"),
}


def dsm_major(snapshot: dict) -> int | None:
    info = snapshot.get("dsm_info") or {}
    for value in (info.get("version_string"), info.get("version"), info.get("productversion")):
        if isinstance(value, str):
            digits = value.replace("DSM", "").strip()
            match = re.match(r"^(\d+)", digits)
            if match:
                return int(match.group(1))
    major = as_int(info.get("major"))
    return major


def apply_menu_paths(snapshot: dict, findings: list["Finding"]) -> None:
    major = dsm_major(snapshot)
    for finding in findings:
        paths = MENU_PATHS.get(finding.id)
        if not paths:
            continue
        dsm6, dsm7 = paths
        if major is not None and major <= 6:
            finding.where = dsm6.rstrip(" *")
        elif major is not None:
            finding.where = dsm7
        else:
            finding.where = f"DSM 7 : {dsm7}\nDSM 6 : {dsm6.rstrip(' *')}"


# ------------------------------------------------------------------------- règles


def _users(snapshot: dict) -> dict[str, dict]:
    users = (snapshot.get("users") or {}).get("users") or []
    return {u["name"]: u for u in users if isinstance(u, dict) and u.get("name")}


def _disabled(user: dict) -> bool | None:
    expired = user.get("expired", _MISSING)
    if expired is _MISSING:
        return None
    return expired is True or (isinstance(expired, str) and expired.lower() == "now")


def check_builtin_account(snapshot: dict, name: str) -> Finding:
    users = _users(snapshot)
    is_admin = name == "admin"
    title = "Compte « admin » d'origine" if is_admin else "Compte invité (« guest »)"
    help_text = (
        "Le compte « admin » existe sur tous les NAS Synology : c'est le premier nom "
        "que les pirates essaient. Il vaut mieux utiliser un compte administrateur "
        "au nom personnel et désactiver celui-ci."
        if is_admin
        else "Le compte invité permet d'entrer sur le NAS sans mot de passe personnel. "
        "Il ne sert presque jamais et doit rester désactivé."
    )
    where = "Panneau de configuration → Utilisateur → sélectionner le compte → Modifier → « Désactiver ce compte »"
    if name not in users:
        return Finding(f"account_{name}", "accounts", title, "ok",
                       "Ce compte n'existe pas sur ce NAS.", help=help_text, where=where)
    state = _disabled(users[name])
    if state is None:
        return Finding(f"account_{name}", "accounts", title, "unknown",
                       "Impossible de savoir si ce compte est actif.", help=help_text, where=where)
    if state:
        return Finding(f"account_{name}", "accounts", title, "ok",
                       "Le compte est désactivé.", help=help_text, where=where)
    return Finding(f"account_{name}", "accounts", title, "risk",
                   "Le compte est actif.",
                   advice="Désactiver ce compte." if not is_admin
                   else "Créer un autre compte administrateur à ton nom, puis désactiver « admin ».",
                   help=help_text, where=where)


def check_admin_count(snapshot: dict) -> Finding:
    help_text = ("Chaque administrateur peut tout modifier sur le NAS. Moins il y en a, "
                 "moins il y a de comptes à protéger.")
    where = "Panneau de configuration → Groupe → administrators → Modifier → Membres"
    data = (snapshot.get("security") or {}).get("admin_members")
    members = find(data, "users", "members", default=None) if data is not None else None
    if not isinstance(members, list) or not all(isinstance(m, (dict, str)) for m in members):
        return Finding("admin_count", "accounts", "Nombre d'administrateurs", "unknown",
                       "La liste des administrateurs n'a pas pu être lue.", help=help_text, where=where)
    users = _users(snapshot)
    names = [m.get("name") if isinstance(m, dict) else m for m in members]
    active = [n for n in names if n and not _disabled(users.get(n, {}))]
    count = len(active)
    detail = (f"{nb(count, 'administrateur')} {accord(count, 'actif', 'actifs')} : {', '.join(active)}."
              if active else "Aucun administrateur actif trouvé.")
    if count <= 2:
        return Finding("admin_count", "accounts", "Nombre d'administrateurs", "ok", detail,
                       help=help_text, where=where)
    return Finding("admin_count", "accounts", "Nombre d'administrateurs", "warn", detail,
                   advice="Garder un ou deux administrateurs ; les autres peuvent être de simples utilisateurs.",
                   help=help_text, where=where)


SYSTEM_GROUPS = ("http",)  # groupes internes de DSM : on n'y met personne


def check_system_groups(snapshot: dict) -> list[Finding]:
    """Signale seulement l'anomalie : une vraie personne dans le groupe http."""
    members = snapshot.get("group_members")
    if not isinstance(members, dict):
        return []
    users = _users(snapshot)
    found = sorted(n for g in SYSTEM_GROUPS for n in (members.get(g) or []) if n in users)
    if not found:
        return []
    return [Finding(
        "http_members", "accounts", "Groupe http (serveur web)", "warn",
        f"{nb(len(found), 'personne')} dans le groupe http : {', '.join(found)}.",
        advice="Retirer ces personnes du groupe http : elles n'en ont pas besoin.",
        help=("Le groupe http est un groupe interne de DSM, réservé au serveur web du NAS "
              "(Web Station, applications web). Une vraie personne n'a rien à y faire : elle "
              "hériterait des droits du serveur web."))]


def check_2fa(snapshot: dict) -> Finding:
    help_text = ("La vérification en 2 étapes (2FA) demande un code sur le téléphone en plus "
                 "du mot de passe. Elle protège mieux, mais reste un choix : RelaxNAS ne l'impose jamais.\n\n"
                 "Peur de te bloquer ? Tes fichiers ne risquent rien.\n"
                 "Avant d'activer la 2FA :\n"
                 "1. Crée un deuxième compte administrateur de secours et teste-le.\n"
                 "2. Note son mot de passe sur papier, en lieu sûr.\n"
                 "3. Indique une adresse mail de secours qui fonctionne.\n"
                 "Si tu perds ton téléphone, ce deuxième compte pourra réinitialiser ta 2FA.")
    where = "Panneau de configuration → Sécurité → Compte → Vérification en 2 étapes"
    data = (snapshot.get("security") or {}).get("otp_policy")
    value = find(data, "otp_enforce_option", "enforce_option", "type") if data is not None else _MISSING
    labels = {"none": "n'est imposée à personne", "admin": "est imposée aux administrateurs",
              "user": "est imposée à tous les comptes", "custom": "est imposée à certains comptes"}
    if isinstance(value, str) and value.lower() in labels:
        detail = f"La 2FA {labels[value.lower()]}."
    elif data is None:
        detail = "Réglage non lu sur ce NAS."
    else:
        detail = "Réglage lu, mais sa valeur n'est pas reconnue."
    return Finding("2fa", "accounts", "Vérification en 2 étapes (2FA)", "info", detail,
                   help=help_text, where=where)


def check_password_policy(snapshot: dict) -> Finding:
    help_text = ("Des règles de mot de passe obligent chacun à choisir un mot de passe "
                 "difficile à deviner : assez long, avec majuscules, minuscules et chiffres. "
                 "Elles s'appliquent à tous les comptes, administrateurs compris.")
    where = "Panneau de configuration → Sécurité → Compte → Règles de mots de passe"
    data = (snapshot.get("security") or {}).get("password_policy")
    if data is None:
        return Finding("password_rules", "passwords", "Règles de mots de passe", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    enabled = as_bool(find(data, "strong_password_enable", "enable_strong_password", "enable"))
    min_len = as_int(find(data, "min_length", "min_len", "minlength"))
    # DSM 6.2.4 : la longueur minimale a sa propre case (min_length_enable).
    if as_bool(find(data, "min_length_enable")) is False:
        min_len = 0
    special = as_bool(find(data, "included_special_char", "special_char"))
    no_name = as_bool(find(data, "exclude_username"))
    history = as_int(find(data, "history_num", "password_history"))
    # DSM 7.1.1 (DS415+, 22/12/2026) : la case « Historique » est exclude_history ; history_num
    # garde un nombre même case décochée. Champs absents tant que la page n'a pas été enregistrée.
    history_on = as_bool(find(data, "exclude_history", default=None))
    if history_on is False:
        history = 0
    common = as_bool(find(data, "exclude_common_password", default=None))
    mixed = as_bool(find(data, "mixed_case", "upper_lower_case"))
    digits = as_bool(find(data, "included_numeric_char", "numeric_char", "include_number"))
    if enabled is False:
        return Finding("password_rules", "passwords", "Règles de mots de passe", "warn",
                       "Aucune règle n'est imposée : un mot de passe très simple est accepté.",
                       advice="Activer les règles : 8 caractères minimum, majuscules, minuscules et chiffres.",
                       help=help_text, where=where)
    if min_len is None and mixed is None and digits is None:
        return Finding("password_rules", "passwords", "Règles de mots de passe", "unknown",
                       "Les règles n'ont pas pu être interprétées.", help=help_text, where=where)
    parts, missing = [], []
    if min_len:
        parts.append(f"{min_len} caractères minimum")
    elif min_len == 0:
        missing.append("longueur minimale")
    for value, label in ((mixed, "majuscules et minuscules"), (digits, "chiffres"),
                         (special, "caractères spéciaux"),
                         (common, "refus des mots de passe faibles")):
        if value:
            parts.append(label)
        elif value is False:
            missing.append(label)
    if no_name:
        parts.append("sans le nom ni la description du compte")
    if history:
        parts.append(f"différent des {history} derniers" if history > 1 else "différent du précédent")
    detail = "Règles en place : " + (", ".join(parts) if parts else "aucune exigence précise") + "."
    if missing:
        detail += " Non exigé : " + ", ".join(missing) + "."
    good = (min_len or 0) >= 8 and bool(mixed) and bool(digits)
    return Finding("password_rules", "passwords", "Règles de mots de passe",
                   "ok" if good else "warn", detail,
                   advice="" if good else "Demander au moins 8 caractères, avec majuscules, minuscules et chiffres.",
                   help=help_text, where=where)


def check_account_protection(snapshot: dict) -> Finding:
    help_text = ("La protection du compte complète le blocage automatique : au lieu de bannir une "
                 "adresse, elle protège un compte attaqué depuis plusieurs appareils différents.")
    data = (snapshot.get("security") or {}).get("account_protection")
    value = as_bool(find(data, "enable", "enabled", "enable_smartblock")) if data is not None else None
    title = "Protection du compte"
    if value is None:
        return Finding("account_protection", "protection", title, "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text)
    if value:
        return Finding("account_protection", "protection", title, "ok", "Activée.", help=help_text)
    return Finding("account_protection", "protection", title, "info",
                   "Désactivée (le blocage automatique reste la protection principale).",
                   advice="L'activer apporte une protection de plus, sans contrainte au quotidien.",
                   help=help_text)


def check_snmp(snapshot: dict) -> Finding:
    help_text = ("SNMP sert à surveiller le NAS depuis un logiciel de supervision. Ses versions 1 et 2c "
                 "ne chiffrent rien et n'ont pour mot de passe qu'une « communauté » : à laisser fermé "
                 "si tu n'en as pas l'usage.")
    data = (snapshot.get("security") or {}).get("snmp")
    title = "Surveillance réseau (SNMP)"
    if data is None:
        return Finding("snmp", "services", title, "unknown", "Réglage non lu sur ce NAS.", help=help_text)
    enabled = as_bool(find(data, "enable_snmp", "snmp_enable", "enable"))
    if enabled is None:
        return Finding("snmp", "services", title, "unknown", "Réglage non reconnu.", help=help_text)
    if not enabled:
        return Finding("snmp", "services", title, "ok", "Désactivé.", help=help_text)
    v1v2 = as_bool(find(data, "enable_snmpv1v2c", "enable_v1v2c", "snmpv1v2c", "enable_snmp_v1v2"))
    if v1v2:
        return Finding("snmp", "services", title, "warn", "Activé en version 1/2c (non chiffrée).",
                       advice="Le désactiver, ou n'utiliser que SNMPv3 avec mot de passe.", help=help_text)
    return Finding("snmp", "services", title, "info", "Activé.", help=help_text)


def check_rsync(snapshot: dict) -> Finding:
    help_text = ("Le service rsync permet à un autre NAS, un serveur ou un logiciel de sauvegarde "
                 "d'envoyer ses copies sur ce NAS. Utile seulement si ce NAS reçoit des sauvegardes : "
                 "sinon, c'est une porte d'entrée de plus.")
    title = "Service rsync (réception de sauvegardes)"
    data = ((snapshot.get("services") or {}).get("rsync"))
    if not isinstance(data, dict):
        return Finding("rsync", "services", title, "unknown", "Réglage non lu sur ce NAS.", help=help_text)
    enabled = as_bool(find(data, "enable", "enable_rsync", default=None))
    if enabled is None:
        return Finding("rsync", "services", title, "unknown", "Réglage non reconnu.", help=help_text)
    if not enabled:
        return Finding("rsync", "services", title, "ok", "Désactivé.", help=help_text)
    return Finding("rsync", "services", title, "info", "Activé.",
                   advice="Le garder seulement si un autre appareil sauvegarde sur ce NAS.", help=help_text)


def _is_public_ipv6(value: Any) -> bool:
    if not isinstance(value, str) or ":" not in value:
        return False
    text = value.split("/")[0].strip().lower()
    if not text or text.startswith(("fe80", "fc", "fd", "::1")) or text == "::":
        return False
    return text[0] in "23"  # adresses globales : 2000::/3


def _collect_strings(data: Any) -> list[str]:
    if isinstance(data, str):
        return [data]
    if isinstance(data, dict):
        return [s for v in data.values() for s in _collect_strings(v)]
    if isinstance(data, list):
        return [s for v in data for s in _collect_strings(v)]
    return []


def check_ipv6(snapshot: dict) -> Finding:
    help_text = ("Avec l'IPv6, le NAS peut recevoir une adresse « publique » joignable depuis Internet, "
                 "contrairement à l'adresse 192.168… du réseau local. Il est alors protégé seulement par "
                 "le pare-feu IPv6 de la box (souvent désactivé par défaut) ou par celui du NAS.")
    title = "Adresse IPv6 publique"
    security = snapshot.get("security") or {}
    # Les adresses IPv6 sont lues à part (DSM 7) ; à défaut, on les cherche dans les interfaces.
    sources = [security.get("ipv6"), security.get("interfaces")]
    texts = [t for src in sources if src is not None for t in _collect_strings(src)]
    if not any(":" in t for t in texts):
        # Aucune adresse IPv6 lue : on ne peut pas conclure « aucune adresse publique ».
        return Finding("ipv6", "network", title, "unknown", "Adresses IPv6 non lues sur ce NAS.",
                       help=help_text)
    public = any(_is_public_ipv6(t) for t in texts)
    if not public:
        return Finding("ipv6", "network", title, "ok", "Aucune adresse IPv6 publique.", help=help_text)
    firewall = as_bool(find((snapshot.get("security") or {}).get("firewall"),
                            "enable_firewall", "enable", "enabled"))
    if firewall:
        return Finding("ipv6", "network", title, "info",
                       "Le NAS a une adresse IPv6 publique ; son pare-feu est activé.", help=help_text)
    return Finding("ipv6", "network", title, "warn",
                   "Le NAS a une adresse IPv6 publique et son pare-feu est désactivé.",
                   advice="Vérifier que le pare-feu IPv6 de la box est actif, ou activer le pare-feu du NAS.",
                   help=help_text)


def check_password_expiry(snapshot: dict) -> Finding:
    help_text = ("L'expiration oblige à changer de mot de passe régulièrement. Les recommandations "
                 "actuelles (ANSSI, NIST) préfèrent des mots de passe solides sans changement forcé : "
                 "c'est donc un choix, pas un défaut.")
    where = "Panneau de configuration → Sécurité → Compte → Expiration du mot de passe"
    data = (snapshot.get("security") or {}).get("password_expiry")
    value = as_bool(find(data, "password_expire_enable", "enable_password_expire", "enable")) if data is not None else None
    if value is None:
        return Finding("password_expiry", "passwords", "Expiration des mots de passe", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    if value:
        days = as_int(find(data, "password_expire_days", "max_age", "expire_days"))
        detail = "Activée" + (f" : changement tous les {days} jours." if days else ".")
    else:
        detail = "Désactivée : les mots de passe n'ont pas de date limite."
    return Finding("password_expiry", "passwords", "Expiration des mots de passe", "info", detail,
                   help=help_text, where=where)


def check_password_change_right(snapshot: dict) -> Finding:
    help_text = ("Indique si chaque utilisateur peut changer lui-même son mot de passe. "
                 "C'est un choix d'organisation, sans bonne ou mauvaise réponse.")
    where = "Panneau de configuration → Utilisateur et groupe → Modifier → « Ne pas autoriser l'utilisateur à changer le mot de passe du compte »"
    details = (snapshot.get("security") or {}).get("users_detail") or {}
    users = _users(snapshot)
    active = [n for n, u in users.items() if not _disabled(u)]
    locked, free, unknown = [], [], []
    for name in active:
        value = as_bool(find(details.get(name), "cannot_chg_passwd", "cannot_change_password"))
        (unknown if value is None else locked if value else free).append(name)
    if not active or len(unknown) == len(active):
        return Finding("password_change_right", "passwords", "Changement de mot de passe par l'utilisateur",
                       "unknown", "Réglage non lu sur ce NAS.", help=help_text, where=where)
    parts = []
    if free:
        parts.append(f"peuvent le changer : {', '.join(free)}")
    if locked:
        parts.append(f"ne peuvent pas : {', '.join(locked)}")
    return Finding("password_change_right", "passwords", "Changement de mot de passe par l'utilisateur",
                   "info", "Comptes actifs qui " + " ; ".join(parts) + ".", help=help_text, where=where)


def _parse_cert_date(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.replace(" GMT", "").replace("  ", " ").strip()
    for fmt in ("%b %d %H:%M:%S %Y", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def check_certificate(snapshot: dict, now: datetime | None = None) -> Finding:
    help_text = ("Le certificat prouve l'identité du NAS lors d'une connexion HTTPS. Celui d'origine "
                 "est fabriqué par Synology : la connexion est bien chiffrée, mais le navigateur "
                 "affiche un avertissement. Sur un réseau local, c'est normal ; pour un accès depuis "
                 "Internet, un certificat Let's Encrypt (gratuit) est préférable.")
    where = "Panneau de configuration → Sécurité → Certificat"
    data = (snapshot.get("security") or {}).get("certificates")
    certs = find(data, "certificates", default=None) if data is not None else None
    if not isinstance(certs, list) or not certs:
        return Finding("certificate", "access", "Certificat HTTPS", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    cert = next((c for c in certs if isinstance(c, dict) and c.get("is_default")), certs[0])
    now = now or datetime.now(timezone.utc)
    issuer = str(find(cert.get("issuer"), "common_name", default="") or "")
    until = _parse_cert_date(cert.get("valid_till"))
    if cert.get("is_broken"):
        return Finding("certificate", "access", "Certificat HTTPS", "risk",
                       "Le certificat par défaut est endommagé.",
                       advice="Créer un nouveau certificat ou en importer un.", help=help_text, where=where)
    if until is not None and until < now:
        return Finding("certificate", "access", "Certificat HTTPS", "risk",
                       f"Le certificat par défaut a expiré le {until:%d/%m/%Y}.",
                       advice="Renouveler le certificat.", help=help_text, where=where)
    if until is not None and (until - now).days < 30:
        return Finding("certificate", "access", "Certificat HTTPS", "warn",
                       f"Le certificat par défaut expire bientôt ({until:%d/%m/%Y}).",
                       advice="Le renouveler avant cette date.", help=help_text, where=where)
    validity = f" Valable jusqu'au {until:%d/%m/%Y}." if until else ""
    if "synology" in issuer.lower():
        return Finding("certificate", "access", "Certificat HTTPS", "info",
                       "Certificat d'origine de Synology : normal sur un réseau local." + validity,
                       help=help_text, where=where)
    return Finding("certificate", "access", "Certificat HTTPS", "ok",
                   f"Certificat délivré par {issuer or 'une autorité reconnue'}." + validity,
                   help=help_text, where=where)


def check_https(snapshot: dict) -> Finding:
    help_text = ("En HTTPS, les échanges avec le NAS (dont les mots de passe) sont chiffrés. "
                 "La redirection envoie automatiquement vers HTTPS ceux qui arrivent en HTTP.")
    where = "Panneau de configuration → Réseau → Paramètres DSM → « Rediriger automatiquement les connexions HTTP vers HTTPS »"
    data = (snapshot.get("security") or {}).get("web")
    value = as_bool(find(data, "enable_https_redirect", "https_redirect", "redirect_to_https")) if data is not None else None
    if value is None:
        return Finding("https_redirect", "access", "Connexion chiffrée (HTTPS)", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    if value:
        return Finding("https_redirect", "access", "Connexion chiffrée (HTTPS)", "ok",
                       "Les connexions sont automatiquement redirigées vers HTTPS.",
                       help=help_text, where=where)
    return Finding("https_redirect", "access", "Connexion chiffrée (HTTPS)", "warn",
                   "On peut encore se connecter sans chiffrement (HTTP).",
                   advice="Activer la redirection automatique vers HTTPS.", help=help_text, where=where)


def check_ports(snapshot: dict) -> Finding:
    help_text = ("Les ports 5000 et 5001 sont ceux de tous les Synology. Les changer n'est utile "
                 "que si le NAS est accessible depuis Internet ; sur un réseau local, ce n'est pas nécessaire.")
    where = "Panneau de configuration → Réseau → Paramètres DSM"
    data = (snapshot.get("security") or {}).get("web")
    http = as_int(find(data, "http_port")) if data is not None else None
    https = as_int(find(data, "https_port", "ssl_port")) if data is not None else None
    if http is None and https is None:
        return Finding("ports", "access", "Ports de connexion", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    default = (http in (None, 5000)) and (https in (None, 5001))
    detail = f"HTTP : {http or '?'} · HTTPS : {https or '?'}" + (" (ports par défaut)." if default else ".")
    return Finding("ports", "access", "Ports de connexion", "info", detail, help=help_text, where=where)


def check_autoblock(snapshot: dict) -> Finding:
    help_text = ("Le blocage automatique bannit une adresse après plusieurs mots de passe faux. "
                 "C'est la protection principale contre ceux qui essaient de deviner un mot de passe.")
    where = ("Panneau de configuration → Sécurité → onglet « Compte » → Blocage auto (DSM 6) "
             "ou onglet « Protection » → Blocage automatique (DSM 7)")
    data = snapshot.get("autoblock")
    value = as_bool(find(data, "enable", "enabled", "enable_autoblock")) if data else None
    if value is None:
        return Finding("autoblock", "protection", "Blocage automatique", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    if value:
        attempts = as_int(find(data, "attempts", "login_attempts"))
        detail = "Activé" + (f" : blocage après {attempts} essais ratés." if attempts else ".")
        return Finding("autoblock", "protection", "Blocage automatique", "ok", detail,
                       help=help_text, where=where)
    return Finding("autoblock", "protection", "Blocage automatique", "risk",
                   "Désactivé : on peut essayer des mots de passe sans limite.",
                   advice="Activer le blocage automatique.", help=help_text, where=where)


def check_firewall(snapshot: dict) -> Finding:
    help_text = ("Le pare-feu filtre qui a le droit de se connecter au NAS, par exemple "
                 "seulement les appareils du réseau local.")
    where = "Panneau de configuration → Sécurité → Pare-feu"
    data = (snapshot.get("security") or {}).get("firewall")
    value = as_bool(find(data, "enable_firewall", "enable", "enabled")) if data is not None else None
    if value is None:
        return Finding("firewall", "protection", "Pare-feu", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    if value:
        return Finding("firewall", "protection", "Pare-feu", "ok", "Le pare-feu est activé.",
                       help=help_text, where=where)
    return Finding("firewall", "protection", "Pare-feu", "warn", "Le pare-feu est désactivé.",
                   advice="L'activer, au minimum pour n'autoriser que le réseau local.",
                   help=help_text, where=where)


def check_dos(snapshot: dict) -> Finding:
    help_text = ("La protection DoS limite les attaques qui bombardent le NAS de connexions "
                 "pour le rendre inutilisable.")
    where = "Panneau de configuration → Sécurité → Protection → Protection DoS"
    data = (snapshot.get("security") or {}).get("dos")
    value = as_bool(find(data, "enable_dos", "dos_protect_enable", "enable", "enabled")) if data is not None else None
    if value is None:
        return Finding("dos", "protection", "Protection contre la saturation (DoS)", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    return Finding("dos", "protection", "Protection contre la saturation (DoS)",
                   "ok" if value else "info",
                   "Activée." if value else "Désactivée (utile surtout si le NAS est accessible depuis Internet).",
                   help=help_text, where=where)


def check_terminal(snapshot: dict) -> list[Finding]:
    where = "Panneau de configuration → Terminal et SNMP → Terminal"
    data = snapshot.get("terminal")
    ssh = as_bool(find(data, "enable_ssh", "ssh_enable")) if data else None
    telnet = as_bool(find(data, "enable_telnet", "telnet_enable")) if data else None
    findings = []
    ssh_help = ("SSH permet de piloter le NAS en lignes de commande. Il ne sert qu'aux "
                "utilisateurs avancés et peut rester fermé le reste du temps.")
    if ssh is None:
        findings.append(Finding("ssh", "services", "Accès SSH", "unknown", "Réglage non lu sur ce NAS.",
                                help=ssh_help, where=where))
    else:
        findings.append(Finding("ssh", "services", "Accès SSH", "warn" if ssh else "ok",
                                "Ouvert." if ssh else "Fermé.",
                                advice="Le fermer si tu ne t'en sers pas." if ssh else "",
                                help=ssh_help, where=where))
    telnet_help = ("Telnet est une ancienne façon de piloter le NAS, sans aucun chiffrement : "
                   "les mots de passe circulent en clair. Il doit rester fermé.")
    if telnet is None:
        findings.append(Finding("telnet", "services", "Accès Telnet", "unknown", "Réglage non lu sur ce NAS.",
                                help=telnet_help, where=where))
    else:
        findings.append(Finding("telnet", "services", "Accès Telnet", "risk" if telnet else "ok",
                                "Ouvert : les mots de passe passent en clair." if telnet else "Fermé.",
                                advice="Fermer Telnet." if telnet else "", help=telnet_help, where=where))
    return findings


def check_ftp(snapshot: dict) -> Finding:
    help_text = ("Le FTP simple envoie les mots de passe en clair. S'il faut du FTP, "
                 "mieux vaut la version chiffrée (FTPS) ou SFTP.")
    where = "Panneau de configuration → Services de fichiers → FTP"
    data = (snapshot.get("services") or {}).get("ftp")
    if data is None:
        return Finding("ftp", "services", "Partage FTP", "unknown", "Réglage non lu sur ce NAS.",
                       help=help_text, where=where)
    plain = as_bool(find(data, "enable_ftp", "enable"))
    if plain is None:
        return Finding("ftp", "services", "Partage FTP", "unknown", "Réglage non reconnu.",
                       help=help_text, where=where)
    if plain:
        return Finding("ftp", "services", "Partage FTP", "warn",
                       "Le FTP non chiffré est activé.",
                       advice="Le désactiver, ou passer en FTPS / SFTP si tu en as besoin.",
                       help=help_text, where=where)
    return Finding("ftp", "services", "Partage FTP", "ok", "Le FTP non chiffré est désactivé.",
                   help=help_text, where=where)


def check_smb1(snapshot: dict) -> Finding:
    help_text = ("SMB est le partage de fichiers Windows. Sa toute première version (SMB1) "
                 "est ancienne et peu sûre ; les ordinateurs récents n'en ont pas besoin.")
    where = "Panneau de configuration → Services de fichiers → SMB → Paramètres avancés → Protocole SMB minimum"
    data = (snapshot.get("services") or {}).get("smb")
    if data is None:
        return Finding("smb1", "services", "Ancienne version du partage Windows (SMB1)", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    if as_bool(find(data, "enable_samba", "enable")) is False:
        return Finding("smb1", "services", "Ancienne version du partage Windows (SMB1)", "ok",
                       "Le partage Windows est désactivé.", help=help_text, where=where)
    value = find(data, "smb_min_protocol", "min_protocol", "smb_min_proto")
    text = str(value).upper() if value is not _MISSING else ""
    if value is _MISSING:
        return Finding("smb1", "services", "Ancienne version du partage Windows (SMB1)", "unknown",
                       "Version minimale non trouvée.", help=help_text, where=where)
    # Codage DSM vérifié sur DS411 (DSM 6.2.4) : 0 = SMB1, 1 = SMB2, 2 = SMB2 + Large MTU, 3 = SMB3.
    old = text in ("0", "SMB1", "NT1", "CIFS")
    if old:
        return Finding("smb1", "services", "Ancienne version du partage Windows (SMB1)", "risk",
                       "SMB1 est encore autorisé.",
                       advice="Choisir SMB2 comme version minimale.", help=help_text, where=where)
    return Finding("smb1", "services", "Ancienne version du partage Windows (SMB1)", "ok",
                   "SMB1 n'est pas autorisé.", help=help_text, where=where)


def check_quickconnect(snapshot: dict) -> Finding:
    help_text = ("QuickConnect rend le NAS joignable depuis Internet, sans configurer la box. "
                 "Pratique en déplacement, mais inutile si tu ne t'en sers qu'à la maison ou au bureau.")
    where = "Panneau de configuration → Accès externe → QuickConnect"
    data = (snapshot.get("security") or {}).get("quickconnect")
    value = as_bool(find(data, "enabled", "enable", "is_enabled")) if data is not None else None
    if value is None:
        return Finding("quickconnect", "services", "Accès depuis Internet (QuickConnect)", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    if value:
        return Finding("quickconnect", "services", "Accès depuis Internet (QuickConnect)", "warn",
                       "Activé : le NAS est joignable depuis Internet.",
                       advice="Le désactiver si tu ne t'en sers pas à distance.", help=help_text, where=where)
    return Finding("quickconnect", "services", "Accès depuis Internet (QuickConnect)", "ok",
                   "Désactivé.", help=help_text, where=where)


def check_upnp(snapshot: dict) -> Finding:
    help_text = ("L'UPnP permet au NAS d'ouvrir lui-même des ports sur la box pour être joignable "
                 "depuis Internet. Pratique, mais ces ouvertures se font sans qu'on les voie.")
    where = "Panneau de configuration → Accès externe → Configuration du routeur"
    security = snapshot.get("security") or {}
    router = security.get("router_conf")
    qc_upnp = as_bool(find(security.get("quickconnect_upnp"), "enabled", "enable")) \
        if security.get("quickconnect_upnp") is not None else None
    qc_on = as_bool(find(security.get("quickconnect"), "enabled", "enable", "is_enabled")) \
        if security.get("quickconnect") is not None else None
    if router is None and qc_upnp is None:
        return Finding("upnp", "services", "Ouverture automatique de ports sur la box (UPnP)", "unknown",
                       "Réglage non lu sur ce NAS.", help=help_text, where=where)
    brand = str(find(router, "router_brand", "router_model", default="") or "") if router else ""
    if qc_on and qc_upnp:
        return Finding("upnp", "services", "Ouverture automatique de ports sur la box (UPnP)", "warn",
                       "QuickConnect peut ouvrir automatiquement des ports sur la box.",
                       advice="Désactiver la redirection automatique de QuickConnect si tu ne t'en sers pas.",
                       help=help_text, where="Panneau de configuration → Accès externe → QuickConnect → Avancé")
    if brand:
        return Finding("upnp", "services", "Ouverture automatique de ports sur la box (UPnP)", "info",
                       f"Une box est configurée dans DSM ({brand}) : vérifie les ports ouverts.",
                       help=help_text, where=where)
    return Finding("upnp", "services", "Ouverture automatique de ports sur la box (UPnP)", "ok",
                   "Aucune box configurée : le NAS n'ouvre aucun port automatiquement.",
                   help=help_text, where=where)


def check_updates(snapshot: dict) -> list[Finding]:
    info = snapshot.get("dsm_info") or {}
    version = info.get("version_string") or "inconnue"
    version_help = ("DSM est le système du NAS. Les mises à jour corrigent les failles de sécurité. "
                    "Un modèle ancien peut ne plus en recevoir.")
    findings = [Finding("dsm_version", "updates", "Version de DSM", "info",
                        f"Version installée : {version}.", help=version_help,
                        where="Panneau de configuration → Mise à jour et restauration")]
    findings.append(_update_available(snapshot))
    data = (snapshot.get("security") or {}).get("upgrade")
    auto_help = ("Les mises à jour automatiques installent les correctifs de sécurité sans qu'on y pense.")
    where = "Panneau de configuration → Mise à jour et restauration → Paramètres de mise à jour"
    # Seul autoupdate_type dit si DSM installe lui-même (vérifié dans DSM 6.2.4 le 22/12/2026 :
    # « M'avertir et me laisser décider » = "notify", alors que upgrade_type valait "hotfix"
    # et autoupdate_enable true). upgrade_type et autoupdate_enable ne suffisent donc pas.
    value = find(data, "autoupdate_type", "auto_update_type") if data is not None else _MISSING
    if value is _MISSING:
        detail = ("Réglage non lu sur ce NAS." if data is None else
                  "Réglage lu, mais incomplet : vérifie dans DSM si l'installation est automatique.")
        findings.append(Finding("auto_update", "updates", "Mises à jour automatiques", "unknown",
                                detail, help=auto_help, where=where))
        return findings
    text = str(value).lower()
    if text == "hotfix-security":
        # DSM 7.1.1 : « Installer automatiquement les mises à jour importantes… (recommandé) »
        findings.append(Finding("auto_update", "updates", "Mises à jour automatiques", "ok",
                                "Activées pour les mises à jour importantes (réglage recommandé).",
                                help=auto_help, where=where))
    elif text in ("hotfix", "security", "important", "all", "all_update", "auto", "install"):
        findings.append(Finding("auto_update", "updates", "Mises à jour automatiques", "ok",
                                "Activées : DSM installe lui-même les mises à jour.",
                                help=auto_help, where=where))
    elif text in ("notify", "none", "manual", "download", "check"):
        findings.append(Finding("auto_update", "updates", "Mises à jour automatiques", "warn",
                                "Désactivées : DSM prévient seulement, l'installation reste à faire."
                                if text == "notify" else "Désactivées.",
                                advice="Choisir « Installer automatiquement la nouvelle mise à jour ».",
                                help=auto_help, where=where))
    else:
        findings.append(Finding("auto_update", "updates", "Mises à jour automatiques", "unknown",
                                "Réglage lu, mais sa valeur n'est pas reconnue.", help=auto_help, where=where))
    return findings


def _update_available(snapshot: dict) -> Finding:
    """Mise à jour de DSM proposée par Synology (SYNO.Core.Upgrade.Server « check »).

    Relevé sur DSM 6.2.4 : v1 {"available": false}, v2 {"update": {"available": false}}.
    """
    help_text = ("Synology publie des mises à jour qui corrigent des failles de sécurité. "
                 "RelaxNAS demande au NAS s'il en a trouvé une.")
    where = "Panneau de configuration → Mise à jour et restauration → Mise à jour du DSM"
    data = (snapshot.get("security") or {}).get("update_available")
    available = as_bool(find(data, "available", default=None)) if isinstance(data, dict) else None
    if available is None:
        return Finding("update_available", "updates", "Mise à jour disponible", "unknown",
                       "Ce NAS n'a pas permis de vérifier.", help=help_text, where=where)
    if not available:
        return Finding("update_available", "updates", "Mise à jour disponible", "ok",
                       "Aucune : DSM est à jour.", help=help_text, where=where)
    version = find(data, "version", "update_version", "fullversion", "build", default=None)
    detail = f"Une mise à jour est proposée{f' : {version}' if version else ''}."
    return Finding("update_available", "updates", "Mise à jour disponible", "warn", detail,
                   advice="L'installer, de préférence après une sauvegarde.", help=help_text, where=where)


def check_storage(snapshot: dict) -> list[Finding]:
    storage = (snapshot.get("security") or {}).get("storage")
    where = "Gestionnaire de stockage"
    if not isinstance(storage, dict):
        return [Finding("disks", "disks", "État des disques", "unknown", "Informations non lues sur ce NAS.",
                        help="L'état de santé de chaque disque, mesuré par le NAS (SMART).", where=where)]
    findings = []
    disks = storage.get("disks") or []
    bad, hot, names = [], [], []
    for disk in disks:
        if not isinstance(disk, dict):
            continue
        name = disk.get("longName") or disk.get("name") or disk.get("id") or "?"
        names.append(name)
        status = str(disk.get("smart_status") or disk.get("status") or "").lower()
        if status and status not in ("normal", "healthy", "initialized", "not_initialized"):
            bad.append(f"{name} ({status})")
        temp = as_int(disk.get("temp"))
        if temp and temp >= 55:
            hot.append(f"{name} ({temp} °C)")
    disk_help = ("Le NAS surveille la santé de ses disques. Un disque signalé en mauvais état "
                 "doit être remplacé rapidement, avant de perdre des données.")
    if not names:
        findings.append(Finding("disks", "disks", "État des disques", "unknown", "Aucun disque trouvé.",
                                help=disk_help, where=where))
    elif bad:
        findings.append(Finding("disks", "disks", "État des disques", "risk",
                                accord(len(bad), "Disque en mauvais état : ", "Disques en mauvais état : ") + ", ".join(bad) + ".",
                                advice="Sauvegarder les données et remplacer le disque concerné.",
                                help=disk_help, where=where))
    else:
        findings.append(Finding("disks", "disks", "État des disques", "ok",
                                f"{nb(len(names), 'disque')} en bon état.", help=disk_help, where=where))
    if hot:
        findings.append(Finding("disk_temp", "disks", "Température des disques", "warn",
                                accord(len(hot), "Disque chaud : ", "Disques chauds : ") + ", ".join(hot) + ".",
                                advice="Vérifier la ventilation et l'emplacement du NAS.",
                                help="Au-delà d'environ 55 °C, les disques s'usent plus vite.", where=where))

    vol_help = ("Un volume est l'espace de stockage formé par les disques. Au-delà de 90 % "
                "d'occupation, le NAS ralentit et risque de manquer de place.")
    volumes = storage.get("volumes") or []
    issues, full, seen = [], [], 0
    for vol in volumes:
        if not isinstance(vol, dict):
            continue
        seen += 1
        name = vol.get("display_name") or vol.get("vol_path") or vol.get("id") or "volume"
        status = str(vol.get("status") or "").lower()
        if status and status not in ("normal", "healthy"):
            issues.append(f"{name} ({status})")
        size = vol.get("size") or {}
        total, used = as_int(size.get("total")), as_int(size.get("used"))
        if total and used is not None and used / total >= 0.9:
            full.append(f"{name} ({round(100 * used / total)} %)")
    if seen:
        if issues:
            findings.append(Finding("volumes", "disks", "État des volumes", "risk",
                                    accord(len(issues), "Volume en anomalie : ", "Volumes en anomalie : ") + ", ".join(issues) + ".",
                                    advice="Ouvrir le Gestionnaire de stockage pour voir le détail.",
                                    help=vol_help, where=where))
        elif full:
            findings.append(Finding("volumes", "disks", "État des volumes", "warn",
                                    accord(len(full), "Volume presque plein : ", "Volumes presque pleins : ") + ", ".join(full) + ".",
                                    advice="Libérer de la place ou ajouter un disque.",
                                    help=vol_help, where=where))
        else:
            findings.append(Finding("volumes", "disks", "État des volumes", "ok",
                                    f"{nb(seen, 'volume')} en bon état.", help=vol_help, where=where))
    return findings


def check_network(snapshot: dict) -> list[Finding]:
    security = snapshot.get("security") or {}
    info = snapshot.get("dsm_info") or {}
    findings = []
    name = info.get("hostname") or find(security.get("network"), "server_name", "hostname", default=None)
    workgroup = find((snapshot.get("services") or {}).get("smb"), "workgroup", default=None)
    detail = f"Nom : {name or '?'}" + (f" · Groupe de travail Windows : {workgroup}" if workgroup else "")
    findings.append(Finding("identity", "network", "Nom du NAS", "info", detail + ".",
                            help="Le nom sous lequel le NAS apparaît sur le réseau et dans l'Explorateur Windows.",
                            where="Panneau de configuration → Réseau → Général"))

    ip_help = ("Une adresse IP fixe garde toujours la même adresse au NAS : les raccourcis et "
               "lecteurs réseau des ordinateurs continuent de fonctionner.")
    where = "Panneau de configuration → Réseau → Interface réseau"
    interfaces = security.get("interfaces")
    lan = None
    if isinstance(interfaces, list):
        lan = next((i for i in interfaces if isinstance(i, dict) and i.get("ip")), None)
    if lan is None:
        findings.append(Finding("ip", "network", "Adresse IP", "unknown", "Réglage non lu sur ce NAS.",
                                help=ip_help, where=where))
    else:
        dhcp = as_bool(find(lan, "use_dhcp", "dhcp"))
        ip = lan.get("ip")
        if dhcp:
            findings.append(Finding("ip", "network", "Adresse IP", "info",
                                    f"{ip}, attribuée automatiquement par la box (DHCP) : elle peut changer.",
                                    advice="Fixer l'adresse dans DSM ou réserver l'adresse dans la box.",
                                    help=ip_help, where=where))
        else:
            findings.append(Finding("ip", "network", "Adresse IP", "ok", f"{ip}, adresse fixe.",
                                    help=ip_help, where=where))

    ntp_help = ("Le NAS règle son heure sur Internet (NTP). Une heure juste est indispensable "
                "pour les journaux, les sauvegardes planifiées et certains certificats.")
    ntp_where = "Panneau de configuration → Options régionales → Heure"
    ntp = security.get("ntp")
    raw = find(ntp, "enable_ntp", "ntp_enable", "enable", "enabled") if ntp is not None else _MISSING
    # DSM 6.2.4 renvoie le mode : "ntp" (synchronisé) ou "manual" (heure saisie à la main).
    if isinstance(raw, str) and raw.lower() in ("ntp", "manual"):
        value = raw.lower() == "ntp"
    else:
        value = as_bool(raw)
    if value is None:
        findings.append(Finding("ntp", "network", "Mise à l'heure automatique", "unknown",
                                "Réglage non lu sur ce NAS.", help=ntp_help, where=ntp_where))
    else:
        server = find(ntp, "server", "ntp_server", default="")
        findings.append(Finding("ntp", "network", "Mise à l'heure automatique",
                                "ok" if value else "warn",
                                (f"Activée ({server})." if server else "Activée.") if value else "Désactivée.",
                                advice="" if value else "Activer la synchronisation avec un serveur de temps.",
                                help=ntp_help, where=ntp_where))
    return findings


# ------------------------------------------------------------------------- bilan


def run_audit(snapshot: dict) -> list[Finding]:
    findings: list[Finding] = [
        check_builtin_account(snapshot, "admin"),
        check_builtin_account(snapshot, "guest"),
        check_admin_count(snapshot),
        *check_system_groups(snapshot),
        check_2fa(snapshot),
        check_password_policy(snapshot),
        check_password_expiry(snapshot),
        check_password_change_right(snapshot),
        check_https(snapshot),
        check_certificate(snapshot),
        check_ports(snapshot),
        check_autoblock(snapshot),
        check_firewall(snapshot),
        check_dos(snapshot),
        check_account_protection(snapshot),
        *check_terminal(snapshot),
        check_ftp(snapshot),
        check_smb1(snapshot),
        check_quickconnect(snapshot),
        check_upnp(snapshot),
        check_snmp(snapshot),
        check_rsync(snapshot),
        *check_updates(snapshot),
        *check_storage(snapshot),
        *check_network(snapshot),
        check_ipv6(snapshot),
    ]
    apply_menu_paths(snapshot, findings)
    return findings


def count_by_status(findings: Iterable[Finding]) -> dict[str, int]:
    counts = {status: 0 for status in STATUS_ORDER}
    for finding in findings:
        counts[finding.status] = counts.get(finding.status, 0) + 1
    return counts


def by_category(findings: Iterable[Finding]) -> list[tuple[str, list[Finding]]]:
    groups = []
    findings = list(findings)
    for key, label in CATEGORIES:
        items = [f for f in findings if f.category == key]
        if items:
            groups.append((label, items))
    return groups


def format_report(snapshot: dict, findings: list[Finding] | None = None) -> str:
    """Bilan en texte simple, pour la ligne de commande."""
    findings = findings if findings is not None else run_audit(snapshot)
    info = snapshot.get("dsm_info") or {}
    counts = count_by_status(findings)
    lines = [
        f"=== Bilan de sécurité : {info.get('hostname', 'NAS')} ===",
        resume_bilan(counts, complet=True),
    ]
    for label, items in by_category(findings):
        lines.append("")
        lines.append(f"--- {label} ---")
        for f in items:
            label = STATUS_LABELS[f.status].upper()
            if f.verified_on:
                label += f" LE {'/'.join(reversed(f.verified_on.split('-')))}"
            lines.append(f"[{label}] {f.title} : {f.detail}")
            if f.advice and not f.verified_on:
                lines.append(f"    → {f.advice}")
            if f.advice and f.where and not f.verified_on:
                lines.append(f"    Où : {f.where}")
    return "\n".join(lines)
