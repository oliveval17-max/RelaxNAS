"""Client minimaliste pour l'API web de DSM, via entry.cgi.

La lecture seule est imposée ici, pas seulement promise : toute méthode
hors de READ_METHODS est refusée avant le moindre envoi au NAS.
Exceptions : login/logout sur SYNO.API.Auth et, seulement si le client est en mode
écriture (write_enabled), le droit d'un compte ou d'un groupe sur un dossier autorisé
(`writable_shares` du client : les dossiers que l'utilisateur a autorisés un par un),
et, pour l'essai des comptes (v0.4), la création ou la modification du seul compte et
du seul groupe d'essai (`writable_users`, `writable_groups`, vides par défaut).
"""

from __future__ import annotations

import json
from typing import Any

import requests

from . import __version__

from .errors import AUTH_API, friendly_error

DEFAULT_TIMEOUT = 20
AUTH_SESSION = "RelaxNAS"
COMPOUND_API = "SYNO.Entry.Request"

READ_METHODS = frozenset({"list", "get", "getinfo", "query", "load", "load_info", "list_share"})
AUTH_METHODS = frozenset({"login", "logout"})
# Lectures qui ne portent pas un nom de méthode habituel : vérifier qu'une mise à jour de
# DSM existe ne modifie rien (relevé par le diagnostic, v0.3).
# Réponse relevée sur DSM 6.2.4 : v1 {"available": false}, v2 {"update": {"available": false}}.
READ_ONLY_EXTRA = frozenset({("SYNO.Core.Upgrade.Server", "check"),
                             ("SYNO.Core.Upgrade", "status")})
TRANSPORTS = ("get", "post", "json", "compound")

# DSM 6 sert ces API sur leurs propres CGI ; DSM 7 accepte aussi entry.cgi.
# On essaie dans l'ordre et on garde le premier qui ne répond pas « API inexistante ».
INFO_PATHS = ("query.cgi", "entry.cgi")
AUTH_PATHS = ("entry.cgi", "auth.cgi")
API_NOT_FOUND = 102

# v0.3 : seule écriture possible = le droit d'un compte ou d'un groupe sur ces dossiers.
TEST_SHARE = "RelaxTest"
TEST_ACCOUNT = "relaxtest"
WRITABLE_SHARES = frozenset({TEST_SHARE})  # essai --essai-ecriture
WRITE_TARGETS = ("local_user", "local_group")
# Groupes dont les droits sur les dossiers ne sont jamais modifiés, même sur un dossier autorisé :
# les administrateurs gardent leur accès, et http est un groupe interne de DSM.
LOCKED_GROUPS = ("administrators", "http")
PERMISSION_API = "SYNO.Core.Share.Permission"
WRITE_FLAGS = {
    "rw": {"is_readonly": False, "is_writable": True, "is_deny": False, "is_custom": False},
    "r": {"is_readonly": True, "is_writable": False, "is_deny": False, "is_custom": False},
    "deny": {"is_readonly": False, "is_writable": False, "is_deny": True, "is_custom": False},
    "": {"is_readonly": False, "is_writable": False, "is_deny": False, "is_custom": False},
}

# v0.4 : essai des comptes. Seuls ce compte et ce groupe peuvent être créés ou modifiés,
# et seulement avec ces champs. Rien n'est jamais supprimé.
ESSAI_USER = "relaxessai"
ESSAI_GROUP = "relaxgroupe"
USER_API, GROUP_API, MEMBER_API = "SYNO.Core.User", "SYNO.Core.Group", "SYNO.Core.Group.Member"
USER_GROUP_API = "SYNO.Core.User.Group"
USER_FIELDS = frozenset({"name", "password", "description", "email", "expired", "cannot_chg_passwd",
                         "passwd_never_expire", "notify_by_email", "send_password"})
# Jamais d'e-mail envoyé par l'essai (ni notification, ni mot de passe).
NO_MAIL_FIELDS = ("notify_by_email", "send_password")
GROUP_FIELDS = frozenset({"name", "description"})
EXPIRED_VALUES = ("normal", "now")  # « now » = compte désactivé, comme dans DSM

# v0.4 : essai des dossiers partagés. Seul ce dossier peut être créé ou modifié, jamais
# renommé, chiffré ni supprimé.
ESSAI_SHARE = "RelaxEssai"
SHARE_API = "SYNO.Core.Share"
SHARE_FIELDS = frozenset({"name", "name_org", "vol_path", "desc", "enable_recycle_bin",
                          "recycle_bin_admin_only", "hidden"})

# Suppression sans risque (option B) : seulement ce qui est explicitement autorisé par le
# client (`deletable`, vide par défaut), un seul élément à la fois. Le code appelant vérifie
# juste avant qu'aucune donnée ne sera perdue (dossier vide, compte jamais utilisé…).
DELETE_APIS = {"SYNO.Core.Share": "shares", "SYNO.Core.User": "users", "SYNO.Core.Group": "groups"}
NEVER_DELETE = frozenset({"administrators", "users", "http", "admin", "guest", "homes"})

# Réponse en clair à une demande HTTPS (ex. port 5000) : ce n'est pas un certificat refusé.
NOT_TLS_MARKS = ("WRONG_VERSION_NUMBER", "RECORD_LAYER_FAILURE", "HTTP_REQUEST")


class DsmError(RuntimeError):
    """Erreur DSM ou réseau.

    `code` : code d'erreur DSM, s'il y en a un.
    `kind` : nature d'une erreur réseau : "ssl" (certificat refusé), "not_tls" (le port
    répond, mais pas en HTTPS), "timeout", "unreachable",
    "interrupted" (réponse coupée) ou "not_dsm" ; "address" pour une
    adresse mal tapée.
    """

    def __init__(self, message: str, code: int | None = None, kind: str | None = None):
        super().__init__(message)
        self.code = code
        self.kind = kind


class ReadOnlyViolation(DsmError):
    """Méthode refusée par le garde-fou lecture seule (rien n'a été envoyé)."""


def check_read_only(api: str, method: str, params: dict[str, Any] | None = None,
                    allow_write: bool = False,
                    shares: frozenset[str] | set[str] = WRITABLE_SHARES,
                    users: frozenset[str] | set[str] = frozenset(),
                    groups: frozenset[str] | set[str] = frozenset(),
                    folders: frozenset[str] | set[str] = frozenset(),
                    deletable: dict[str, frozenset[str]] | None = None) -> None:
    if api == AUTH_API and method in AUTH_METHODS:
        return
    if allow_write and (is_allowed_write(api, method, params or {}, shares)
                        or is_allowed_account_write(api, method, params or {}, users, groups)
                        or is_allowed_share_write(api, method, params or {}, folders)
                        or is_allowed_delete(api, method, params or {}, deletable or {})):
        return
    if (api, method) in READ_ONLY_EXTRA:
        return
    if method not in READ_METHODS:
        raise ReadOnlyViolation(
            f"Méthode « {api}.{method} » refusée : RelaxNAS est en lecture seule."
        )


def _one_of(value: Any, allowed: frozenset[str] | set[str]) -> bool:
    """Vrai si `value` est un texte de la liste (une liste ou un nombre ne passe jamais)."""
    return isinstance(value, str) and value in allowed


def is_locked_group(name: str) -> bool:
    return name.strip().lower() in LOCKED_GROUPS


def is_allowed_write(api: str, method: str, params: dict[str, Any],
                     shares: frozenset[str] | set[str] = WRITABLE_SHARES) -> bool:
    """Vrai seulement pour UN droit simple, d'un compte ou d'un groupe, sur un dossier autorisé."""
    if (api, method) != (PERMISSION_API, "set"):
        return False
    if not _one_of(params.get("name"), shares) or not _one_of(params.get("user_group_type"),
                                                              frozenset(WRITE_TARGETS)):
        return False
    entries = params.get("permissions")
    if isinstance(entries, str):
        try:
            entries = json.loads(entries)
        except ValueError:
            return False
    if not (isinstance(entries, list) and len(entries) == 1 and isinstance(entries[0], dict)):
        return False
    who = entries[0].get("name")
    if not isinstance(who, str) or who.strip() == "":
        return False
    if params["user_group_type"] == "local_group" and is_locked_group(who):
        return False
    return ({k: v for k, v in entries[0].items() if k != "name"} in WRITE_FLAGS.values())


def _names(value: Any, allow_empty: bool = False) -> list[str] | None:
    """Liste de noms, envoyée telle quelle (lot) ou en texte JSON (requête directe)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if isinstance(value, list) and (value or allow_empty) and all(isinstance(v, str) for v in value):
        return value
    return None


def _json_value(value: Any) -> Any:
    """Valeur envoyée telle quelle (lot) ou en texte JSON (requête directe)."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def is_allowed_share_write(api: str, method: str, params: dict[str, Any],
                           shares: frozenset[str] | set[str]) -> bool:
    """Vrai seulement pour créer ou modifier un dossier autorisé : sans le renommer,
    sans chiffrement, seulement avec les champs prévus (jamais de suppression)."""
    if api != SHARE_API or method not in ("create", "set") or set(params) != {"name", "shareinfo"}:
        return False
    name, info = _json_value(params.get("name")), _json_value(params.get("shareinfo"))
    if not _one_of(name, shares) or not isinstance(info, dict) or not set(info) <= SHARE_FIELDS:
        return False
    if info.get("name") != name or info.get("name_org", "") not in ("", name):
        return False  # jamais de renommage
    vol = info.get("vol_path")
    if not (isinstance(vol, str) and vol.startswith("/volume") and "/" not in vol[1:]):
        return False
    flags = ("enable_recycle_bin", "recycle_bin_admin_only", "hidden")
    return all(isinstance(info.get(k, False), bool) for k in flags) and isinstance(info.get("desc", ""), str)


def is_allowed_delete(api: str, method: str, params: dict[str, Any],
                      deletable: dict[str, frozenset[str]]) -> bool:
    """Vrai seulement pour supprimer UN élément autorisé (jamais un élément de DSM)."""
    kind = DELETE_APIS.get(api)
    if method != "delete" or kind is None or set(params) != {"name"}:
        return False
    names = _names(params.get("name"))
    if names is None:
        names = [params["name"]] if isinstance(params.get("name"), str) else None
    if names is None or len(names) != 1:
        return False
    name = names[0]
    return (isinstance(name, str) and name.lower() not in NEVER_DELETE
            and _one_of(name, deletable.get(kind, frozenset())))


def is_allowed_account_write(api: str, method: str, params: dict[str, Any],
                             users: frozenset[str] | set[str],
                             groups: frozenset[str] | set[str]) -> bool:
    """Vrai seulement pour créer ou modifier un compte ou un groupe autorisé (jamais supprimer)."""
    if (api, method) in ((USER_API, "create"), (USER_API, "set")):
        return (_one_of(params.get("name"), users) and set(params) <= USER_FIELDS
                and params.get("expired", "normal") in EXPIRED_VALUES
                and all(params.get(k, False) in (False, "false") for k in NO_MAIL_FIELDS))
    if (api, method) in ((GROUP_API, "create"), (GROUP_API, "set")):
        return _one_of(params.get("name"), groups) and set(params) <= GROUP_FIELDS
    if (api, method) in ((MEMBER_API, "add"), (MEMBER_API, "remove")):
        names = _names(params.get("name"))
        return (_one_of(params.get("group"), groups) and params.get("group") != "administrators"
                and set(params) == {"group", "name"}
                and names is not None and all(n in users for n in names))
    if (api, method) == (USER_GROUP_API, "join"):
        lists = [_names(params.get(k), allow_empty=True) for k in ("join_group", "leave_group")]
        if set(params) != {"name", "join_group", "leave_group"} or None in lists:
            return False
        listed = lists[0] + lists[1]
        return (_one_of(params.get("name"), users) and bool(listed) and "administrators" not in listed
                and all(g in groups for g in listed))
    return False


class DsmClient:
    def __init__(
        self,
        host: str,
        port: int | None = None,
        scheme: str = "https",
        verify: bool = True,
        timeout: int = DEFAULT_TIMEOUT,
        write_enabled: bool = False,
    ):
        self.host = host
        self.scheme = scheme
        self.port = port if port is not None else (5001 if scheme == "https" else 5000)
        self.verify = verify
        self.timeout = timeout
        # Mode écriture : désactivé par défaut, à activer explicitement ; et seulement
        # sur les dossiers autorisés un par un (le dossier d'essai par défaut).
        self.write_enabled = write_enabled
        self.writable_shares: frozenset[str] = WRITABLE_SHARES
        self.writable_users: frozenset[str] = frozenset()
        self.writable_groups: frozenset[str] = frozenset()
        self.writable_folders: frozenset[str] = frozenset()  # dossiers à créer ou modifier
        self.deletable: dict[str, frozenset[str]] = {}  # suppression sans risque (option B)
        self.sid: str | None = None
        self._api_cache: dict[str, dict[str, Any]] = {}
        self.resolved_paths: dict[str, str] = {}
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"RelaxNAS/{__version__}"

    # ------------------------------------------------------------------ URLs

    @property
    def base_url(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}/webapi/entry.cgi"

    def url_for(self, api: str, path: str | None = None) -> str:
        path = path or (self._api_cache.get(api) or {}).get("path", "entry.cgi")
        if path.startswith("webapi/"):
            path = path[len("webapi/"):]
        return f"{self.scheme}://{self.host}:{self.port}/webapi/{path}"

    @property
    def api_catalog(self) -> dict[str, Any]:
        return dict(self._api_cache)

    # ------------------------------------------------------------- transport

    def _send(
        self,
        api: str,
        method: str,
        version: int,
        params: dict[str, Any],
        transport: str,
        path: str | None = None,
    ):
        """Envoie la requête et renvoie la réponse HTTP brute."""
        payload: dict[str, Any] = {"api": api, "version": version, "method": method, **params}
        if self.sid:
            payload["_sid"] = self.sid
        url = self.url_for(api, path)
        common = {"verify": self.verify, "timeout": self.timeout}

        if transport == "compound":
            element = {"api": api, "version": version, "method": method, **params}
            envelope: dict[str, Any] = {
                "api": COMPOUND_API,
                "version": 1,
                "method": "request",
                "mode": "sequential",
                "compound": json.dumps([element]),
            }
            if self.sid:
                envelope["_sid"] = self.sid
            return self.session.post(self.base_url, data=envelope, **common)
        if transport == "post":
            return self.session.post(url, data=payload, **common)
        if transport == "json":
            return self.session.post(url, json=payload, **common)
        return self.session.get(url, params=payload, **common)

    @staticmethod
    def _unwrap_compound(data: dict[str, Any], api: str, method: str) -> dict[str, Any]:
        """Extrait la réponse de l'unique sous-requête d'une enveloppe compound.

        Une enveloppe « success » sans sous-résultat exploitable est une erreur :
        on ne renvoie jamais l'enveloppe brute comme si c'était la donnée.
        """
        results = (data.get("data") or {}).get("result")
        if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
            raise DsmError(f"Réponse compound inattendue pour {api}.{method} (aucun sous-résultat).")
        sub = results[0]
        if sub.get("api") not in (None, api):
            raise DsmError(
                f"Réponse compound incohérente : attendu {api}, reçu {sub.get('api')}."
            )
        return {
            "success": bool(sub.get("success", False)),
            "error": sub.get("error") or {},
            "data": sub.get("data"),
        }

    def _call(
        self,
        api: str,
        method: str,
        version: int = 1,
        params: dict[str, Any] | None = None,
        http_method: str = "get",
        path: str | None = None,
    ) -> Any:
        if http_method not in TRANSPORTS:
            raise ValueError(f"Transport inconnu : {http_method}")
        check_read_only(api, method, params, allow_write=self.write_enabled,
                        shares=self.writable_shares, users=self.writable_users,
                        groups=self.writable_groups, folders=self.writable_folders,
                        deletable=self.deletable)

        try:
            response = self._send(api, method, version, dict(params or {}), http_method, path)
        except requests.exceptions.SSLError as exc:
            if any(mark in str(exc).upper().replace(" ", "_") for mark in NOT_TLS_MARKS):
                raise DsmError("Ce port ne répond pas en connexion sécurisée (HTTPS).",
                               kind="not_tls") from exc
            raise DsmError(
                "Le certificat HTTPS du NAS n'est pas reconnu. "
                "Active l'option « Accepter le certificat du NAS » (--insecure en ligne de commande).",
                kind="ssl",
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise DsmError(f"Le NAS n'a pas répondu en {self.timeout} s.", kind="timeout") from exc
        except requests.exceptions.ConnectionError as exc:
            raise DsmError(
                f"Impossible de joindre le NAS sur {self.scheme}://{self.host}:{self.port}. "
                "Vérifie l'IP, le port (5000 pour HTTP, 5001 pour HTTPS) et que tu es sur le même réseau.",
                kind="unreachable",
            ) from exc
        except requests.exceptions.RequestException as exc:  # réponse coupée, illisible…
            raise DsmError("L'échange avec le NAS a été interrompu.", kind="interrupted") from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise DsmError(
                f"Réponse inattendue du NAS (HTTP {response.status_code}). "
                "Vérifie l'adresse et le port.",
                kind="not_dsm",
            ) from exc
        if not isinstance(data, dict):
            raise DsmError(f"Réponse inattendue du NAS pour {api}.{method}.")

        if http_method == "compound" and data.get("success", False):
            data = self._unwrap_compound(data, api, method)

        if not data.get("success", False):
            try:
                code = int((data.get("error") or {}).get("code", -1))
            except (TypeError, ValueError):
                code = -1
            raise DsmError(friendly_error(code, api), code=code)
        return data.get("data")

    # ------------------------------------------------------------ public API

    def call(
        self,
        api: str,
        method: str,
        version: int,
        params: dict[str, Any] | None = None,
        http_method: str = "get",
    ) -> Any:
        return self._call(api, method, version=version, params=params, http_method=http_method)

    def _call_on_paths(self, paths: tuple[str, ...], api: str, method: str, **kwargs) -> Any:
        """Essaie chaque CGI tant que DSM répond « API inexistante » (code 102)."""
        last: DsmError | None = None
        for path in paths:
            try:
                data = self._call(api, method, path=path, **kwargs)
            except DsmError as exc:
                last = exc
                if exc.code == API_NOT_FOUND or exc.kind == "not_dsm":
                    continue
                raise
            self.resolved_paths[api] = path
            return data
        assert last is not None
        raise last

    def api_info(self, names: list[str]) -> dict[str, Any]:
        query = ",".join(dict.fromkeys(["SYNO.API.Info", AUTH_API, *names]))
        data = self._call_on_paths(
            INFO_PATHS, "SYNO.API.Info", "query", version=1, params={"query": query}
        )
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

    def set_share_right(self, share: str, target: str, name: str, right: str, version: int,
                        transport: str = "compound") -> None:
        """Donne `right` ("rw", "r", "deny" ou "") à un compte ou un groupe sur un dossier.

        Forme relevée dans l'interface DSM 6.2.4, vérifiée sur DSM 7.1.1 (docs/requetes-dsm.md).
        Refusée avant envoi si le mode écriture n'est pas actif ou si le dossier n'est pas autorisé.
        """
        entry = {"name": name, **WRITE_FLAGS[right]}
        # Dans un lot (compound), la liste reste une liste, comme dans l'interface DSM ;
        # en requête directe, elle est envoyée en texte JSON.
        entries = [entry] if transport == "compound" else json.dumps([entry])
        params = {"name": share, "user_group_type": target, "permissions": entries}
        self._call(PERMISSION_API, "set", version=version, params=params, http_method=transport)

    def write_test_permission(self, right: str, version: int, transport: str) -> None:
        """Essai : droit de « relaxtest » sur « RelaxTest »."""
        self.set_share_right(TEST_SHARE, "local_user", TEST_ACCOUNT, right, version, transport)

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
        if not self.has_api(AUTH_API):
            # SYNO.API.Info est public : on y apprend le bon chemin (auth.cgi sur
            # DSM 6, entry.cgi sur DSM 7) et la version d'Auth supportée.
            try:
                self.api_info([AUTH_API])
            except DsmError:
                pass
        version = self.best_version(AUTH_API, 6) or 6
        cached = (self._api_cache.get(AUTH_API) or {}).get("path")
        paths = (cached,) if cached else AUTH_PATHS
        # POST : le mot de passe ne doit pas finir dans l'URL (journaux du NAS, proxy).
        data = self._call_on_paths(
            paths, AUTH_API, "login", version=version, params=params, http_method="post"
        )
        sid = (data or {}).get("sid")
        if not sid:
            raise DsmError("Connexion réussie mais aucun ticket de session reçu.")
        self.sid = sid

    def logout(self) -> None:
        if not self.sid:
            return
        version = self.best_version(AUTH_API, 6) or 6
        try:
            self._call(
                AUTH_API,
                "logout",
                version=version,
                params={"session": AUTH_SESSION},
                path=self.resolved_paths.get(AUTH_API),
            )
        except DsmError:
            pass
        finally:
            self.sid = None
