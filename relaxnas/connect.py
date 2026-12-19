"""Assistant de connexion : trouver le NAS et limiter les essais de mot de passe.

- Détection du port : sans port indiqué, on essaie HTTPS (5001) puis HTTP (5000).
  On ne repasse jamais en HTTP parce que le certificat HTTPS est refusé : ce serait
  une connexion moins sûre à l'insu de l'utilisateur. On le dit, et on propose
  l'option « certificat auto-signé ».
- Deux essais de mot de passe au maximum par NAS et par compte : au-delà, le blocage
  automatique du NAS risquerait de bannir l'adresse de l'ordinateur.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .dsm_client import DEFAULT_TIMEOUT, DsmClient, DsmError
from .textes import nb

PROBE_TIMEOUT = 5
DEFAULT_CANDIDATES = (("https", 5001), ("http", 5000))
MAX_PASSWORD_ATTEMPTS = 2
WRONG_PASSWORD = 400


@dataclass
class Found:
    client: DsmClient
    scheme: str
    port: int
    note: str = ""  # message à afficher (ex. « connecté en HTTP »)


def candidates(port: int | None, scheme: str | None) -> list[tuple[str, int]]:
    if port is not None:
        schemes = [scheme] if scheme else ["https", "http"]
        return [(s, port) for s in schemes]
    if scheme == "http":
        return [("http", 5000)]
    if scheme == "https":
        return [("https", 5001)]
    return list(DEFAULT_CANDIDATES)


def find_nas(host: str, port: int | None = None, scheme: str | None = None,
             verify: bool = True) -> Found:
    """Renvoie un client prêt pour la connexion, ou lève DsmError avec un message simple."""
    tried: list[str] = []
    last: DsmError | None = None
    for cand_scheme, cand_port in candidates(port, scheme):
        client = DsmClient(host=host, port=cand_port, scheme=cand_scheme, verify=verify,
                           timeout=PROBE_TIMEOUT)
        try:
            client.api_info(["SYNO.API.Auth"])
        except DsmError as exc:
            if exc.kind == "ssl":
                # Le NAS répond en HTTPS : on ne se rabat pas en HTTP.
                raise DsmError(
                    f"Le NAS répond sur {cand_scheme}://{host}:{cand_port}, mais son certificat n'est "
                    "pas reconnu. C'est normal pour la plupart des NAS : active l'option "
                    "« Accepter le certificat du NAS » (--insecure en ligne de commande).",
                    kind="ssl",
                ) from exc
            tried.append(f"{cand_scheme}:{cand_port}")
            last = exc
            continue
        client.timeout = DEFAULT_TIMEOUT
        note = ""
        if cand_scheme == "http" and port is None and scheme is None:
            note = ("Connexion en HTTP (port 5000) : HTTPS n'a pas répondu. "
                    "Le mot de passe circule sans chiffrement sur le réseau local.")
        return Found(client=client, scheme=cand_scheme, port=cand_port, note=note)

    kinds = {getattr(last, "kind", None)}
    if kinds <= {"not_dsm"}:
        message = (f"L'adresse {host} répond, mais ce n'est pas un NAS Synology "
                   f"(essayé : {', '.join(tried)}). Vérifie l'adresse et le port.")
    else:
        message = (f"Aucun NAS trouvé à l'adresse {host} (essayé : {', '.join(tried)}). "
                   "Vérifie l'adresse IP (find.synology.com), que le NAS est allumé "
                   "et que l'ordinateur est sur le même réseau.")
    raise DsmError(message, kind=getattr(last, "kind", None) or "unreachable")


@dataclass
class LoginGuard:
    """Compte les mots de passe refusés, par NAS et par compte, pour la session."""

    limit: int = MAX_PASSWORD_ATTEMPTS
    failures: dict[tuple[str, str], int] = field(default_factory=dict)

    @staticmethod
    def _key(host: str, account: str) -> tuple[str, str]:
        return (host.strip().lower(), account.strip().lower())

    def remaining(self, host: str, account: str) -> int:
        return max(0, self.limit - self.failures.get(self._key(host, account), 0))

    def blocked(self, host: str, account: str) -> bool:
        return self.remaining(host, account) == 0

    def record(self, host: str, account: str, error: DsmError) -> None:
        if error.code == WRONG_PASSWORD:
            key = self._key(host, account)
            self.failures[key] = self.failures.get(key, 0) + 1

    def success(self, host: str, account: str) -> None:
        self.failures.pop(self._key(host, account), None)

    def message(self, host: str, account: str) -> str:
        left = self.remaining(host, account)
        if left == 0:
            return ("Deux mots de passe refusés : RelaxNAS s'arrête là pour éviter que le NAS "
                    "bloque ton adresse. Vérifie le mot de passe en te connectant à DSM dans "
                    "le navigateur, puis relance RelaxNAS.")
        return (f"Mot de passe refusé. Il te reste {nb(left, 'essai')} avant que RelaxNAS s'arrête, "
                "pour ne pas déclencher le blocage automatique du NAS.")
