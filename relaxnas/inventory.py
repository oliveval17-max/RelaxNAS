"""Inventaire en lecture seule de la configuration d'un NAS DSM 7.x.

Chaque section est collectée de façon indépendante et tolérante :
si une API échoue (absente, droits insuffisants, NAS incomplet),
l'erreur est consignée et l'inventaire continue.
"""

from __future__ import annotations

from typing import Any

from . import __version__
from .dsm_client import DsmClient, DsmError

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
    "SYNO.Core.FileServ.Home",
    "SYNO.Core.Terminal",
    "SYNO.Core.Security.AutoBlock",
    "SYNO.FileStation.Info",
    "SYNO.FileStation.List",
]

PREFERRED_VERSIONS = {
    "SYNO.Core.User": 5,
    "SYNO.Core.Group": 3,
    "SYNO.Core.Share": 1,
    "SYNO.Core.Share.Permission": 1,
    "SYNO.Core.ACL": 2,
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
    "SYNO.Core.Security.AutoBlock": 2,
}

SERVICE_ENABLE_KEYS = {
    "smb": ("enable", "enable_samba"),
    "afp": ("enable", "enable_afp"),
    "ftp": ("enable", "enable_ftp", "enable_ftps"),
    "nfs": ("enable", "enable_nfs"),
    "rsync": ("enable", "enable_rsync"),
    "user_home": ("enable", "enable_home_service"),
}

READ_METHODS = ("list", "get", "getinfo", "query")


class Inventory:
    def __init__(self, client: DsmClient):
        self.client = client
        self.errors: list[dict[str, str]] = []
        self.warnings: list[dict[str, str]] = []
        self.diagnostics: list[str] = []
        self.sections: dict[str, Any] = {}

    def note_error(self, section: str, detail: str) -> None:
        self.errors.append({"section": section, "error": detail})

    def note_warning(self, section: str, detail: str) -> None:
        self.warnings.append({"section": section, "error": detail})

    def probe(self, section: str, api: str, method: str, params: dict | None = None) -> Any:
        if not self.client.has_api(api):
            self.note_warning(section, f"API {api} non disponible sur ce DSM")
            return None
        version = self.client.best_version(api, PREFERRED_VERSIONS.get(api, 1))
        if version is None:
            self.note_error(section, f"API {api} introuvable dans SYNO.API.Info")
            return None
        try:
            return self.client.call(api, method, version=version, params=params)
        except DsmError as exc:
            self.note_error(section, str(exc))
            return None

    def collect(self) -> dict[str, Any]:
        self.client.api_info(API_NAMES)
        self.sections["dsm_info"] = self.probe("dsm_info", "SYNO.DSM.Info", "getinfo") or {}
        self.enrich_hostname()
        self.sections["users"] = self.probe("users", "SYNO.Core.User", "list") or {}
        self.sections["groups"] = self.probe("groups", "SYNO.Core.Group", "list") or {}
        self.sections["shares"] = self.probe("shares", "SYNO.Core.Share", "list") or {}
        self.collect_share_permissions()
        self.collect_share_acl()
        self.collect_share_permissions_fs()
        self.collect_file_services()
        self.collect_terminal()
        self.collect_autoblock()
        return self.build_snapshot()

    def enrich_hostname(self) -> None:
        info = self.sections.get("dsm_info") or {}
        if info.get("hostname"):
            return
        attempts = [
            ("SYNO.FileStation.Info", "getinfo", 2, {}),
            ("SYNO.FileStation.Info", "getinfo", 1, {}),
            ("SYNO.FileStation.Info", "get", 1, {}),
        ]
        last_error = "aucune tentative"
        for api, method, version, params in attempts:
            if not self.client.has_api(api):
                continue
            try:
                data = self.client.call(api, method, version=version, params=params) or {}
                if data.get("hostname"):
                    info["hostname"] = data["hostname"]
                    info["hostname_source"] = f"{api}.{method} v{version}"
                    return
            except DsmError as exc:
                last_error = str(exc)
        self.note_warning("dsm_info", f"hostname indisponible ({last_error})")

    def note_attempt(self, detail: str) -> None:
        self.diagnostics.append(detail)

    @staticmethod
    def _share_perm_params(method: str, name: str) -> dict[str, Any]:
        if method == "list":
            return {
                "name": name,
                "offset": 0,
                "limit": 1000,
                "action": "find",
                "substr": "",
                "is_unite_permission": False,
                "with_inherit": False,
                "user_group_type": "local_user",
            }
        return {"share_name": name}

    def collect_share_permissions(self) -> None:
        """Droits de TOUS les dossiers partagés.

        Phase 1 : trouver une recette (méthode × verbe) qui marche sur le
        premier dossier. Phase 2 : rejouer la recette sur tous les autres.
        Un dossier en échec donne un avertissement et n'interrompt rien.
        """
        shares = self.sections.get("shares") or {}
        names = [s.get("name") for s in shares.get("shares", []) if s.get("name")]
        if not names:
            return
        version = self.client.best_version("SYNO.Core.Share.Permission", 1)
        if version is None:
            self.note_warning("share_permissions", "API SYNO.Core.Share.Permission non disponible")
            return

        recipe: tuple[str, str] | None = None
        last_error = "aucune tentative"
        for method, http in [
            ("list", "compound"),
            ("list", "json"),
            ("list", "get"),
            ("list", "post"),
            ("get", "json"),
            ("load", "json"),
            ("get", "get"),
            ("load", "get"),
        ]:
            params = self._share_perm_params(method, names[0])
            try:
                data = self.client.call(
                    "SYNO.Core.Share.Permission",
                    method,
                    version=version,
                    params=params,
                    http_method=http,
                )
                recipe = (method, http)
                self.note_attempt(
                    f"SYNO.Core.Share.Permission.{method} [{http}] {names[0]} : OK"
                )
                break
            except DsmError as exc:
                self.note_attempt(
                    f"SYNO.Core.Share.Permission.{method} [{http}] {names[0]} : {exc}"
                )
                last_error = str(exc)
        if recipe is None:
            self.note_error("share_permissions", last_error)
            return

        result: dict[str, Any] = {}
        for name in names:
            try:
                data = self.client.call(
                    "SYNO.Core.Share.Permission",
                    recipe[0],
                    version=version,
                    params=self._share_perm_params(recipe[0], name),
                    http_method=recipe[1],
                )
                result[name] = data
            except DsmError as exc:
                self.note_attempt(
                    f"SYNO.Core.Share.Permission.{recipe[0]} [{recipe[1]}] {name} : {exc}"
                )
                self.note_warning("share_permissions", f"{name} : {exc}")
        if result:
            self.sections["share_permissions"] = result
            self.build_share_rights()

    def build_share_rights(self) -> None:
        """Normalise share_permissions en matrice {dossier: {utilisateur: "rw"|"r"|""}}."""
        matrix: dict[str, dict[str, str]] = {}
        for share, data in (self.sections.get("share_permissions") or {}).items():
            users: dict[str, str] = {}
            for item in (data or {}).get("items", []) or []:
                name = item.get("name")
                if not name:
                    continue
                if item.get("is_writable"):
                    users[name] = "rw"
                elif item.get("is_readonly"):
                    users[name] = "r"
                else:
                    users[name] = ""
            matrix[share] = users
        if matrix:
            self.sections["share_rights"] = matrix

    def collect_share_acl(self) -> None:
        shares = self.sections.get("shares") or {}
        names = [s.get("name") for s in shares.get("shares", []) if s.get("name")]
        if not names:
            return
        acl_api = next((k for k in self.client.api_catalog if "ACL" in k), None)
        if not acl_api:
            self.note_warning("share_acl", "aucune API ACL dans le catalogue")
            return
        acl = {}
        errors = []
        for name in names:
            got = False
            path = f"/volume1/{name}"
            for method, version, params, http in [
                ("get", 1, {"file_path": path, "type": "all", "include_noname_rules": True}, "compound"),
                ("get", 1, {"path": path}, "compound"),
                ("get", 1, {"file_path": path, "type": "all", "include_noname_rules": True}, "json"),
                ("get", 1, {"path": path}, "json"),
                ("get", 1, {"abs_path": path}, "json"),
                ("get", 2, {"file_path": path, "type": "all", "include_noname_rules": True}, "json"),
                ("get", 1, {"file_path": path, "type": "all", "include_noname_rules": True}, "get"),
                ("get", 1, {"path": path}, "get"),
                ("get", 1, {"file_path": path, "type": "all", "include_noname_rules": True}, "post"),
                ("load", 1, {"file_path": path}, "json"),
            ]:
                try:
                    acl[name] = self.client.call(
                        acl_api,
                        method,
                        version=version,
                        params=params,
                        http_method=http,
                    )
                    self.note_attempt(f"{acl_api}.{method} [v{version} {http}] ({params}) : OK")
                    got = True
                    break
                except DsmError as exc:
                    self.note_attempt(f"{acl_api}.{method} [v{version} {http}] ({params}) : {exc}")
                    last_error = str(exc)
            if not got:
                errors.append(f"{name}: {last_error}")
        if acl:
            self.sections["share_acl"] = acl
        if errors and not acl:
            self.note_warning("share_acl", "; ".join(errors))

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
            ("SYNO.Core.FileServ.Rsync", "rsync"),
            ("SYNO.Core.FileServ.Home", "user_home"),
        ]:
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

    def build_snapshot(self) -> dict[str, Any]:
        snapshot = dict(self.sections)
        snapshot["meta"] = {
            "tool": "RelaxNAS",
            "version": __version__,
            "host": self.client.host,
            "url": self.client.base_url,
            "read_only_methods": list(READ_METHODS),
            "errors": self.errors,
            "warnings": self.warnings,
            "diagnostics": self.diagnostics,
            "api_catalog": self.client.api_catalog,
        }
        return snapshot
