"""Inventaire en lecture seule de la configuration d'un NAS Synology.

Chaque section est collectée de façon indépendante et tolérante :
si une API échoue (absente, droits insuffisants, NAS incomplet),
l'erreur est consignée et l'inventaire continue.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable, NamedTuple

from . import __version__
from .dsm_client import READ_METHODS, DsmClient, DsmError

API_NAMES = [
    "SYNO.API.Auth",
    "SYNO.DSM.Info",
    "SYNO.Core.User",
    "SYNO.Core.Group",
    "SYNO.Core.Share",
    "SYNO.Core.Share.Permission",
    "SYNO.Core.ACL",
    "SYNO.Core.FileServ.SMB",
    "SYNO.Core.FileServ.AFP",
    "SYNO.Core.FileServ.FTP",
    "SYNO.Core.FileServ.NFS",
    "SYNO.Core.FileServ.Rsync",
    "SYNO.Backup.Service.NetworkBackup",
    "SYNO.Core.FileServ.Home",
    "SYNO.Core.User.Home",
    "SYNO.Core.Network.IPv6",
    "SYNO.Core.Terminal",
    "SYNO.Core.Security.AutoBlock",
    "SYNO.FileStation.Info",
    "SYNO.FileStation.List",
]

# Lectures du bilan de sécurité. Toutes facultatives : une API absente ou refusée
# est simplement notée dans meta.warnings, le bilan affiche alors « non vérifié ».
# (clé de section, API, méthode, paramètres)
SECURITY_READS: list[tuple[str, str, str, dict[str, Any]]] = [
    ("password_policy", "SYNO.Core.User.PasswordPolicy", "get", {}),
    ("otp_policy", "SYNO.Core.OTP.EnforcePolicy", "get", {}),
    ("web", "SYNO.Core.Web.DSM", "get", {}),
    ("firewall", "SYNO.Core.Security.Firewall", "get", {}),
    ("quickconnect", "SYNO.Core.QuickConnect", "get", {}),
    ("upgrade", "SYNO.Core.Upgrade.Setting", "get", {}),
    ("update_available", "SYNO.Core.Upgrade.Server", "check", {}),
    ("network", "SYNO.Core.Network", "get", {}),
    ("interfaces", "SYNO.Core.Network.Interface", "list", {}),
    ("dos", "SYNO.Core.Security.DoS", "get", {}),
    ("ntp", "SYNO.Core.Region.NTP", "get", {}),
    ("storage", "SYNO.Storage.CGI.Storage", "load_info", {}),
    ("password_expiry", "SYNO.Core.User.PasswordExpiry", "get", {}),
    ("certificates", "SYNO.Core.Certificate.CRT", "list", {}),
    ("router_conf", "SYNO.Core.PortForwarding.RouterConf", "get", {}),
    ("quickconnect_upnp", "SYNO.Core.QuickConnect.Upnp", "get", {}),
    ("account_protection", "SYNO.Core.SmartBlock", "get", {}),
    ("snmp", "SYNO.Core.SNMP", "get", {}),
    (
        "admin_members",
        "SYNO.Core.Group.Member",
        "list",
        {"group": "administrators", "offset": 0, "limit": -1},
    ),
]
API_NAMES += [api for _key, api, _method, _params in SECURITY_READS if api not in API_NAMES]

PREFERRED_VERSIONS = {
    # v1 ne dit pas si l'installation est automatique : seul autoupdate_type (v2, v3) le dit
    # (DS411, DSM 6.2.4, 22/12/2026 : « M'avertir… » = autoupdate_type "notify").
    "SYNO.Core.Upgrade.Setting": 3,
    "SYNO.Core.User": 5,
    "SYNO.Core.Group": 3,
    "SYNO.Core.Share": 1,
    "SYNO.Core.Share.Permission": 1,
    "SYNO.Core.ACL": 1,
    "SYNO.Core.FileServ.SMB": 3,
    "SYNO.Core.FileServ.AFP": 2,
    "SYNO.Core.FileServ.FTP": 2,
    "SYNO.Core.FileServ.NFS": 2,
    "SYNO.Core.FileServ.Rsync": 2,
    "SYNO.Core.FileServ.Home": 2,
    "SYNO.Core.Terminal": 2,
    "SYNO.Core.Security.AutoBlock": 2,
    "SYNO.FileStation.Info": 2,
    "SYNO.FileStation.List": 2,
}

SERVICE_ENABLE_KEYS = {
    "smb": ("enable", "enable_samba"),
    "afp": ("enable", "enable_afp"),
    "ftp": ("enable", "enable_ftp", "enable_ftps"),
    "nfs": ("enable", "enable_nfs"),
    "rsync": ("enable", "enable_rsync"),
    "user_home": ("enable", "enable_home_service"),
}

# Champs supplémentaires demandés à DSM (sans eux, « expired » et la corbeille
# ne sont pas renvoyés). En cas de refus, on relit sans ces champs.
USER_ADDITIONAL = json.dumps(["email", "description", "expired"])
SHARE_ADDITIONAL = json.dumps(["vol_path", "recyclebin", "hidden", "encryption", "is_aclmode"])

# Erreurs de session : inutile d'essayer d'autres variantes, la suite échouera aussi.
SESSION_ERRORS = {106, 107, 108, 119}
MISSING_PARAMETER = 114

DEFAULT_VOLUME = "/volume1"
PERMISSION_TARGETS = ("local_user", "local_group")


class Variant(NamedTuple):
    method: str
    version: int
    params: dict[str, Any]
    transport: str

    def describe(self, api: str) -> str:
        return f"{api}.{self.method} [v{self.version} {self.transport}] {self.params}"


def listed(data: Any, key: str) -> list[Any]:
    """Liste `key` d'une réponse de DSM. Sans liste valide, la réponse est illisible : DsmError.

    Ne jamais prendre une réponse illisible pour une liste vide (« aucun droit », « aucun
    membre »…). Seule exception : DSM annonce lui-même zéro élément (« total » à 0).
    """
    if isinstance(data, dict):
        items = data.get(key)
        if isinstance(items, list) and all(isinstance(i, (dict, str)) for i in items):
            return items
        if key not in data and type(data.get("total")) is int and data["total"] == 0:
            return []
    raise DsmError(f"réponse illisible du NAS (pas de liste « {key} »)")


def right_items(data: Any) -> list[dict[str, Any]]:
    """Droits d'un dossier, un par compte ou groupe ; DsmError si la réponse est illisible."""
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise DsmError("droits illisibles (réponse inattendue du NAS)")
    return items


def rights_matrix(permissions: dict[str, Any]) -> dict[str, dict[str, str]]:
    """{dossier: réponse DSM} → {dossier: {nom: droit}}.

    Droits : "rw" (lecture/écriture), "r" (lecture seule), "deny" (pas d'accès : refus
    qui l'emporte sur les droits des groupes), "custom" (personnalisé : droits fins
    réglés dans DSM, que RelaxNAS ne modifie jamais), "" (aucun droit réglé ici).
    Un dossier dont la réponse est illisible est absent du résultat, jamais « aucun droit ».
    Champs vérifiés sur DSM 6.2.4 (DS411, 21/12/2026), voir docs/requetes-dsm.md.
    """
    matrix: dict[str, dict[str, str]] = {}
    for share, data in permissions.items():
        names: dict[str, str] = {}
        try:
            items = right_items(data)
        except DsmError:
            continue
        for item in items:
            name = item.get("name")
            if not name:
                continue
            if item.get("is_custom"):
                names[name] = "custom"
            elif item.get("is_deny"):
                names[name] = "deny"
            elif item.get("is_writable"):
                names[name] = "rw"
            elif item.get("is_readonly"):
                names[name] = "r"
            else:
                names[name] = ""
        matrix[share] = names
    return matrix


class Inventory:
    def __init__(self, client: DsmClient):
        self.client = client
        self.errors: list[dict[str, str]] = []
        self.warnings: list[dict[str, str]] = []
        self.diagnostics: list[str] = []
        self.sections: dict[str, Any] = {}
        # Pour chaque famille d'appels, la position de la variante qui a marché :
        # on la réessaie en premier pour les dossiers suivants.
        self._winners: dict[str, int] = {}

    # ------------------------------------------------------------ journaux

    def note_error(self, section: str, detail: str) -> None:
        self.errors.append({"section": section, "error": detail})

    def note_warning(self, section: str, detail: str) -> None:
        self.warnings.append({"section": section, "error": detail})

    def note_attempt(self, detail: str) -> None:
        self.diagnostics.append(detail)

    # ------------------------------------------------------------- appels

    def version_for(self, api: str) -> int | None:
        return self.client.best_version(api, PREFERRED_VERSIONS.get(api, 1))

    def probe(
        self,
        section: str,
        api: str,
        method: str,
        params: dict | None = None,
        fallback_params: dict | None = None,
        key: str | None = None,
    ) -> Any:
        """Appel simple ; si `fallback_params` est fourni, relance avec eux en cas d'échec.

        Une réponse de forme inattendue est un échec ; `key` : la liste qu'elle doit contenir.
        """
        def call(wanted: dict | None) -> Any:
            data = self.client.call(api, method, version=version, params=wanted)
            if key is not None:
                return dict(data, **{key: [i for i in listed(data, key) if isinstance(i, dict)]})
            if data is not None and not isinstance(data, dict):
                raise DsmError("réponse inattendue du NAS")
            return data

        if not self.client.has_api(api):
            self.note_warning(section, f"API {api} non disponible sur ce DSM")
            return None
        version = self.version_for(api)
        if version is None:
            self.note_error(section, f"API {api} introuvable dans SYNO.API.Info")
            return None
        try:
            return call(params)
        except DsmError as exc:
            if fallback_params is None or exc.code in SESSION_ERRORS:
                self.note_error(section, str(exc))
                return None
            self.note_attempt(f"{api}.{method} {params} : {exc} → relecture simplifiée")
        try:
            return call(fallback_params)
        except DsmError as exc:
            self.note_error(section, str(exc))
            return None

    def try_variants(self, family: str, api: str, variants: list[Variant],
                     check: Callable[[Any], Any] | None = None) -> Any:
        """Essaie les variantes dans l'ordre (la gagnante précédente d'abord).

        `check` lève DsmError si la réponse est illisible : on passe à la variante suivante.
        Lève DsmError avec le dernier message si aucune ne passe.
        """
        order = list(range(len(variants)))
        winner = self._winners.get(family)
        if winner is not None and winner < len(variants):
            order.remove(winner)
            order.insert(0, winner)

        last_error: DsmError = DsmError("aucune variante essayée")
        for index in order:
            variant = variants[index]
            try:
                data = self.client.call(
                    api,
                    variant.method,
                    version=variant.version,
                    params=variant.params,
                    http_method=variant.transport,
                )
                if check is not None:
                    check(data)
            except DsmError as exc:
                self.note_attempt(f"{variant.describe(api)} : {exc}")
                last_error = exc
                if exc.code in SESSION_ERRORS:
                    break
                continue
            self.note_attempt(f"{variant.describe(api)} : OK")
            self._winners[family] = index
            return data
        raise last_error

    # ---------------------------------------------------------- collecte

    def collect(self) -> dict[str, Any]:
        self.client.api_info(API_NAMES)
        self.sections["dsm_info"] = self.probe("dsm_info", "SYNO.DSM.Info", "getinfo") or {}
        self.enrich_hostname()
        self.sections["users"] = (
            self.probe(
                "users",
                "SYNO.Core.User",
                "list",
                params={"additional": USER_ADDITIONAL},
                fallback_params={},
                key="users",
            )
            or {}
        )
        self.sections["groups"] = self.probe(  # avec la description, sinon sans (DSM 6.2.4)
            "groups", "SYNO.Core.Group", "list",
            params={"additional": json.dumps(["description"])}, fallback_params={}, key="groups") or {}
        self.sections["shares"] = (
            self.probe(
                "shares",
                "SYNO.Core.Share",
                "list",
                params={"additional": SHARE_ADDITIONAL},
                fallback_params={},
                key="shares",
            )
            or {}
        )
        self.collect_group_members()
        self.collect_share_permissions()
        self.collect_share_acl()
        self.collect_share_permissions_fs()
        self.collect_file_services()
        self.collect_terminal()
        self.collect_autoblock()
        self.collect_security()
        return self.build_snapshot()

    def enrich_hostname(self) -> None:
        info = self.sections.get("dsm_info") or {}
        if info.get("hostname"):
            return
        attempts = [
            ("SYNO.FileStation.Info", "getinfo", 2),
            ("SYNO.FileStation.Info", "getinfo", 1),
            ("SYNO.FileStation.Info", "get", 1),
        ]
        last_error = "aucune tentative"
        for api, method, version in attempts:
            if not self.client.has_api(api):
                continue
            try:
                data = self.client.call(api, method, version=version)
            except DsmError as exc:
                last_error = str(exc)
                continue
            if isinstance(data, dict) and data.get("hostname"):
                info["hostname"] = data["hostname"]
                info["hostname_source"] = f"{api}.{method} v{version}"
                return
        self.note_warning("dsm_info", f"hostname indisponible ({last_error})")

    def share_list(self) -> list[dict[str, Any]]:
        shares = self.sections.get("shares") or {}
        return [s for s in shares.get("shares", []) if isinstance(s, dict) and s.get("name")]

    def collect_share_permissions(self) -> None:
        """Droits utilisateurs ET groupes, pour chaque dossier partagé.

        Sections produites :
        - share_permissions        {dossier: réponse DSM pour les utilisateurs}
        - share_group_permissions  {dossier: réponse DSM pour les groupes}
        - share_rights / share_group_rights : matrices {dossier: {nom: "rw"|"r"|""}}
        """
        api = "SYNO.Core.Share.Permission"
        shares = self.share_list()
        if not shares:
            return
        version = self.version_for(api)
        if version is None:
            self.note_warning("share_permissions", f"API {api} non disponible")
            return

        by_target: dict[str, dict[str, Any]] = {t: {} for t in PERMISSION_TARGETS}
        failures: list[str] = []
        session_dead = False
        for share in shares:
            if session_dead:
                break
            name = share["name"]
            for target in PERMISSION_TARGETS:
                full = {
                    "name": name,
                    "user_group_type": target,
                    "offset": 0,
                    "limit": 1000,
                    "action": "find",
                    "substr": "",
                    "is_unite_permission": False,
                    "with_inherit": False,
                }
                # L'enveloppe compound est la forme utilisée par l'interface DSM
                # (validée sur DS411 / DSM 6.2.4) ; appels directs en secours.
                variants = [
                    Variant("list", version, full, "compound"),
                    Variant("list", version, {"name": name, "user_group_type": target}, "compound"),
                    Variant("list", version, full, "json"),
                    Variant("list", version, full, "get"),
                ]
                try:
                    by_target[target][name] = self.try_variants(
                        f"perm:{target}", api, variants, check=right_items)
                except DsmError as exc:
                    failures.append(f"{name}/{target}: {exc}")
                    if exc.code in SESSION_ERRORS:
                        session_dead = True
                        break

        sections = {
            "local_user": ("share_permissions", "share_rights"),
            "local_group": ("share_group_permissions", "share_group_rights"),
        }
        for target, (raw_key, matrix_key) in sections.items():
            if by_target[target]:
                self.sections[raw_key] = by_target[target]
                self.sections[matrix_key] = rights_matrix(by_target[target])

        got_any = any(by_target.values())
        if failures:
            report = self.note_warning if got_any else self.note_error
            report("share_permissions", "; ".join(failures))

    def collect_share_acl(self) -> None:
        api = "SYNO.Core.ACL"
        shares = self.share_list()
        if not shares:
            return
        if not self.client.has_api(api):
            self.note_warning("share_acl", f"API {api} non disponible")
            return
        version = self.version_for(api) or 1

        acl: dict[str, Any] = {}
        failures: list[str] = []
        guessed: list[str] = []
        for share in shares:
            name = share["name"]
            vol_path = share.get("vol_path")
            if not vol_path:
                vol_path = DEFAULT_VOLUME
                guessed.append(name)
            path = f"{vol_path.rstrip('/')}/{name}"
            full = {"file_path": path, "type": "all", "include_noname_rules": True}
            variants = [
                Variant("get", version, full, "compound"),
                Variant("get", version, {"file_path": path}, "compound"),
                Variant("get", version, full, "json"),
                Variant("get", version, full, "get"),
            ]
            try:
                acl[name] = self.try_variants("acl", api, variants)
            except DsmError as exc:
                failures.append(f"{name}: {exc}")
                if exc.code in SESSION_ERRORS:
                    break

        if acl:
            self.sections["share_acl"] = acl
        if guessed:
            self.note_warning(
                "share_acl",
                f"volume non renvoyé par DSM, {DEFAULT_VOLUME} supposé pour : {', '.join(guessed)}",
            )
        if failures:
            target = self.note_warning if acl else self.note_error
            target("share_acl", "; ".join(failures))

    def collect_share_permissions_fs(self) -> None:
        data = self.probe(
            "share_permissions_fs",
            "SYNO.FileStation.List",
            "list_share",
            params={"additional": '["perm"]'},
        )
        if data is not None:
            self.sections["share_permissions_fs"] = data

    def collect_file_services(self) -> None:
        services: dict[str, Any] = {}
        for api, key in [
            ("SYNO.Core.FileServ.SMB", "smb"),
            ("SYNO.Core.FileServ.AFP", "afp"),
            ("SYNO.Core.FileServ.FTP", "ftp"),
            ("SYNO.Core.FileServ.NFS", "nfs"),
            # DSM 6 : le service rsync est sous SYNO.Backup.Service.NetworkBackup
            # (relevé sur le DS411 le 22/12/2026 : {"enable": false, "enable_rsync_account": false}).
            (("SYNO.Core.FileServ.Rsync", "SYNO.Backup.Service.NetworkBackup"), "rsync"),
            # DSM 7 : le service « dossiers personnels » est sous SYNO.Core.User.Home.
            (("SYNO.Core.FileServ.Home", "SYNO.Core.User.Home"), "user_home"),
        ]:
            if isinstance(api, tuple):
                api = next((a for a in api if self.client.has_api(a)), api[0])
            result = self.probe(f"services.{key}", api, "get")
            if result is not None:
                services[key] = result
        self.sections["services"] = services

    def collect_terminal(self) -> None:
        self.sections["terminal"] = self.probe("terminal", "SYNO.Core.Terminal", "get") or {}

    def collect_autoblock(self) -> None:
        self.sections["autoblock"] = (
            self.probe("autoblock", "SYNO.Core.Security.AutoBlock", "get") or {}
        )

    def collect_group_members(self) -> None:
        """{groupe: [comptes]} pour calculer l'accès réel (droits des groupes compris).

        Même appel que pour les administrateurs (validé sur DSM 6 et DSM 7). Un groupe
        illisible est absent du résultat : son accès réel n'est alors pas affiché.
        """
        api = "SYNO.Core.Group.Member"
        groups = [g.get("name") for g in (self.sections.get("groups") or {}).get("groups", [])
                  if isinstance(g, dict) and g.get("name")]
        if not groups or not self.client.has_api(api):
            return
        version = self.version_for(api) or 1
        members: dict[str, list[str]] = {}
        for group in groups:
            try:
                data = self.client.call(api, "list", version=version,
                                        params={"group": group, "offset": 0, "limit": -1})
                items = listed(data, "users")
            except DsmError as exc:
                self.note_warning(f"group_members.{group}", str(exc))
                if exc.code in SESSION_ERRORS or exc.kind is not None:
                    break
                continue
            members[group] = [i.get("name") if isinstance(i, dict) else i for i in items
                              if (i.get("name") if isinstance(i, dict) else i)]
        self.sections["group_members"] = members

    def collect_security(self) -> None:
        """Réglages utiles au bilan de sécurité ; aucune absence n'est une erreur."""
        security: dict[str, Any] = {}
        for key, api, method, params in SECURITY_READS:
            if not self.client.has_api(api):
                self.note_warning(f"security.{key}", f"API {api} non disponible sur ce DSM")
                continue
            version = self.version_for(api) or 1
            try:
                security[key] = self.client.call(api, method, version=version, params=params)
            except DsmError as exc:
                if exc.code == MISSING_PARAMETER and key == "dos":
                    data = self._dos_per_adapter(api, version, security.get("interfaces"))
                    if data is not None:
                        security[key] = data
                        continue
                self.note_warning(f"security.{key}", str(exc))
                if exc.code in SESSION_ERRORS:
                    break
        security["users_detail"] = self._users_detail()
        ipv6 = self._ipv6(security.get("interfaces"))
        if ipv6 is not None:
            security["ipv6"] = ipv6
        self.sections["security"] = security

    def _ipv6(self, interfaces: Any) -> dict[str, Any] | None:
        """Adresses IPv6 de chaque carte connectée (absentes de la liste des interfaces sur DSM 7)."""
        api = "SYNO.Core.Network.IPv6"
        if not self.client.has_api(api) or not isinstance(interfaces, list):
            return None
        version = self.version_for(api) or 1
        result: dict[str, Any] = {}
        for iface in interfaces:
            if not isinstance(iface, dict):
                continue
            name = iface.get("ifname") or iface.get("id")
            if not name or str(iface.get("status", "connected")).lower() not in ("connected", "up"):
                continue
            variants = [
                Variant("get", version, {"ifname": name}, "get"),
                Variant("get", version, {"ifname": name}, "compound"),
                Variant("list", version, {"ifname": name}, "get"),
            ]
            try:
                result[name] = self.try_variants("ipv6", api, variants)
            except DsmError as exc:
                self.note_warning("security.ipv6", f"{name} : {exc}")
        return result or None

    def _users_detail(self) -> dict[str, Any]:
        """Détail de chaque compte (dont « ne peut pas changer son mot de passe »),
        que DSM ne renvoie pas dans la liste des comptes."""
        details: dict[str, Any] = {}
        users = (self.sections.get("users") or {}).get("users") or []
        version = self.version_for("SYNO.Core.User") or 1
        for user in users:
            name = user.get("name") if isinstance(user, dict) else None
            if not name:
                continue
            try:
                details[name] = self.client.call(
                    "SYNO.Core.User", "get", version=version,
                    params={"name": name, "additional": json.dumps(["cannot_chg_passwd"])},
                )
            except DsmError as exc:
                self.note_warning("security.users_detail", str(exc))
                if exc.code in SESSION_ERRORS or exc.kind is not None:
                    break
        return details

    def _dos_per_adapter(self, api: str, version: int, interfaces: Any) -> Any:
        """DSM 6 attend le nom de la carte réseau pour la protection DoS (code 114 sinon)."""
        adapters = [i.get("id") or i.get("ifname") for i in interfaces or [] if isinstance(i, dict)]
        adapters = [a for a in adapters if a] or ["eth0"]
        adapter = adapters[0]
        variants = [
            Variant("get", version, {"adapter": adapter}, "get"),
            Variant("get", version, {"configs": json.dumps([{"adapter": adapter}])}, "get"),
            Variant("get", version, {"adapter": adapter}, "compound"),
        ]
        try:
            return self.try_variants("dos", api, variants)
        except DsmError:
            return None

    def build_snapshot(self) -> dict[str, Any]:
        snapshot = dict(self.sections)
        snapshot["meta"] = {
            "tool": "RelaxNAS",
            "version": __version__,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "host": self.client.host,
            "url": self.client.base_url,
            "read_only_methods": sorted(READ_METHODS),
            "errors": self.errors,
            "warnings": self.warnings,
            "diagnostics": self.diagnostics,
            "api_catalog": self.client.api_catalog,
        }
        return snapshot
