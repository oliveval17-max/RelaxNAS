"""Inventaire en lecture seule de la configuration d'un NAS DSM 7.x.

Chaque section est collectée de façon indépendante et tolérante :
si une API échoue (absente, droits insuffisants, NAS incomplet),
l'erreur est consignée et l'inventaire continue.
"""

from __future__ import annotations

from typing import Any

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
]

PREFERRED_VERSIONS = {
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
}

READ_METHODS = ("list", "get", "getinfo", "query")


class Inventory:
    def __init__(self, client: DsmClient):
        self.client = client
        self.errors: list[dict[str, str]] = []
        self.sections: dict[str, Any] = {}

    def note_error(self, section: str, detail: str) -> None:
        self.errors.append({"section": section, "error": detail})

    def probe(self, section: str, api: str, method: str, params: dict | None = None) -> Any:
        if not self.client.has_api(api):
            self.note_error(section, f"API {api} absente de ce DSM")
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
        self.sections["users"] = self.probe("users", "SYNO.Core.User", "list") or {}
        self.sections["groups"] = self.probe("groups", "SYNO.Core.Group", "list") or {}
        self.sections["shares"] = self.probe("shares", "SYNO.Core.Share", "list") or {}
        self.collect_share_permissions()
        self.collect_file_services()
        self.collect_terminal()
        self.collect_autoblock()
        return self.build_snapshot()

    def collect_share_permissions(self) -> None:
        shares = self.sections.get("shares") or {}
        names = [s.get("name") for s in shares.get("shares", []) if s.get("name")]
        if not names:
            return
        try:
            version = self.client.best_version("SYNO.Core.Share.Permission", 1)
            data = self.client.call(
                "SYNO.Core.Share.Permission",
                "get",
                version=version or 1,
                params={"share_name": names[0]},
            )
            self.sections["share_permissions"] = data
        except DsmError as exc:
            self.note_error("share_permissions", str(exc))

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
            "version": "0.1.0",
            "host": self.client.host,
            "url": self.client.base_url,
            "read_only_methods": list(READ_METHODS),
            "errors": self.errors,
        }
        return snapshot
