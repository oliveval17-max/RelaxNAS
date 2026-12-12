"""Client minimaliste pour l'API web de DSM 7.x, via entry.cgi.

Toutes les méthodes exposées ici sont strictement en lecture.
"""

from __future__ import annotations

import json
from typing import Any

import requests

from .errors import friendly_error

DEFAULT_TIMEOUT = 20
AUTH_SESSION = "RelaxNAS"


class DsmError(RuntimeError):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class DsmClient:
    def __init__(
        self,
        host: str,
        port: int | None = None,
        scheme: str = "https",
        verify: bool = True,
        timeout: int = DEFAULT_TIMEOUT,
    ):
        self.host = host
        self.scheme = scheme
        self.port = port if port is not None else (5001 if scheme == "https" else 5000)
        self.verify = verify
        self.timeout = timeout
        self.sid: str | None = None
        self.otp_provider: Any = None
        self._otp_attempts = 0
        self._api_cache: dict[str, dict[str, Any]] = {}
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "RelaxNAS/0.1 (read-only inventory)"

    @property
    def base_url(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}/webapi/entry.cgi"

    def url_for(self, api: str) -> str:
        path = (self._api_cache.get(api) or {}).get("path", "entry.cgi")
        if path.startswith("webapi/"):
            path = path[len("webapi/"):]
        return f"{self.scheme}://{self.host}:{self.port}/webapi/{path}"

    @property
    def api_catalog(self) -> dict[str, Any]:
        return dict(self._api_cache)

    def _call(
        self,
        api: str,
        method: str,
        version: int = 1,
        params: dict[str, Any] | None = None,
        http_method: str = "get",
    ) -> Any:
        payload: dict[str, Any] = {
            "api": api,
            "version": version,
            "method": method,
        }
        if self.sid:
            payload["_sid"] = self.sid
        if params:
            payload.update(params)

        try:
            url = self.url_for(api) if self._api_cache else self.base_url
            if http_method == "compound":
                element = {
                    "api": api,
                    "version": version,
                    "method": method,
                }
                element.update(params or {})
                envelope = {
                    "api": "SYNO.Entry.Request",
                    "version": 1,
                    "method": "request",
                    "mode": "sequential",
                    "compound": json.dumps([element]),
                }
                if self.sid:
                    envelope["_sid"] = self.sid
                response = self.session.post(
                    self.base_url, data=envelope, verify=self.verify, timeout=self.timeout
                )
            elif http_method == "post":
                response = self.session.post(
                    url, data=payload, verify=self.verify, timeout=self.timeout
                )
            elif http_method == "json":
                response = self.session.post(
                    url, json=payload, verify=self.verify, timeout=self.timeout
                )
            else:
                response = self.session.get(
                    url, params=payload, verify=self.verify, timeout=self.timeout
                )
        except requests.exceptions.SSLError as exc:
            raise DsmError(
                "Le certificat HTTPS du NAS n'est pas reconnu. "
                "Relance avec --insecure pour accepter le certificat auto-signé."
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise DsmError(
                f"Impossible de joindre le NAS sur {self.scheme}://{self.host}:{self.port}. "
                "Vérifie l'IP, le port (5000 pour HTTP, 5001 pour HTTPS) et que tu es sur le même réseau."
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise DsmError(f"Le NAS n'a pas répondu en {self.timeout} s.") from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise DsmError(
                f"Réponse inattendue du NAS (HTTP {response.status_code}). "
                "Vérifie l'adresse et le port."
            ) from exc

        if http_method == "compound" and data.get("success", False):
            results = (data.get("data") or {}).get("result") or []
            if results and results[0].get("api") == api:
                sub = results[0]
                data = {
                    "success": bool(sub.get("success", False)),
                    "error": sub.get("error", {}),
                    "data": sub.get("data"),
                }

        if not data.get("success", False):
            code = int(data.get("error", {}).get("code", -1))
            if code == 403 and self._otp_attempts < 2:
                self._otp_attempts += 1
                otp = "" if self._otp_attempts == 1 else (self.otp_provider() if self.otp_provider else "")
                retry_params = dict(params or {})
                retry_params["otp_code"] = otp
                return self._call(
                    api, method, version=version, params=retry_params, http_method=http_method
                )
            raise DsmError(friendly_error(code), code=code)
        return data.get("data")

    def call(
        self,
        api: str,
        method: str,
        version: int,
        params: dict[str, Any] | None = None,
        http_method: str = "get",
    ) -> Any:
        return self._call(api, method, version=version, params=params, http_method=http_method)

    def api_info(self, names: list[str]) -> dict[str, Any]:
        names_param = ",".join(names)
        data = self._call("SYNO.API.Info", "query", version=1, params={"query": names_param})
        self._api_cache = data or {}
        return self._api_cache

    def best_version(self, api: str, preferred: int) -> int | None:
        info = self._api_cache.get(api)
        if not info:
            return None
        max_v = int(info.get("maxVersion", 0))
        min_v = int(info.get("minVersion", 1))
        if max_v <= 0:
            return None
        if preferred < min_v:
            return min_v
        return min(preferred, max_v)

    def has_api(self, api: str) -> bool:
        return api in self._api_cache

    def login(self, account: str, password: str, otp_code: str | None = None) -> None:
        params = {
            "account": account,
            "passwd": password,
            "session": AUTH_SESSION,
            "format": "sid",
            "device_name": "RelaxNAS",
        }
        if otp_code:
            params["otp_code"] = otp_code
        data = self._call(
            "SYNO.API.Auth",
            "login",
            version=6,
            params=params,
        )
        sid = (data or {}).get("sid")
        if not sid:
            raise DsmError("Connexion réussie mais aucun ticket de session reçu.")
        self.sid = sid

    def logout(self) -> None:
        if not self.sid:
            return
        try:
            self._call(
                "SYNO.API.Auth",
                "logout",
                version=6,
                params={"session": AUTH_SESSION},
            )
        except DsmError:
            pass
        finally:
            self.sid = None
