"""Diagnostic en lecture seule : relève ce que DSM renvoie pour les réglages pas encore lus.

But : ne jamais deviner un champ. Pour les derniers points du bilan (mise à jour de DSM
disponible, « Exclure un mot de passe faible », Rsync sur DSM 6), on interroge les API
candidates, à chaque version qu'elles annoncent, et on enregistre les réponses brutes
dans un fichier à envoyer. Aucune écriture : le client reste en lecture seule ; la seule
méthode ajoutée est la vérification de mise à jour de DSM (« check »), qui ne modifie rien.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .dsm_client import INFO_PATHS, DsmClient, DsmError

# Mots qui désignent les API à relever dans le catalogue complet du NAS.
# 2e passage (22/12/2026) : « Exclure un mot de passe faible » est absent de
# SYNO.Core.User.PasswordPolicy sur DSM 6.2.4, et le service rsync de DSM 6 n'est pas
# sous SYNO.Core.FileServ : on élargit à toutes les API « Password » et de sauvegarde réseau.
TOPICS = ("Upgrade.Server", "Upgrade.Setting", "Password", "Rsync", "NetworkBackup", "Backup.Service")
# (méthode, paramètres) : méthodes de lecture seulement.
CALLS = {
    "Upgrade.Server": [("check", {})],
    "default": [("get", {}), ("list", {})],
}


def run(client: DsmClient, output: Path) -> Path:
    catalog = client._call_on_paths(INFO_PATHS, "SYNO.API.Info", "query", version=1,
                                    params={"query": "all"}) or {}
    client._api_cache = dict(catalog)
    wanted = sorted(api for api in catalog if any(t in api for t in TOPICS))
    results: dict[str, Any] = {}
    for api in wanted:
        info = catalog[api]
        low, high = int(info.get("minVersion", 1)), int(info.get("maxVersion", 1))
        calls = CALLS["Upgrade.Server"] if api == "SYNO.Core.Upgrade.Server" else CALLS["default"]
        for version in range(low, high + 1):
            for method, params in calls:
                key = f"{api} {method} v{version}"
                try:
                    results[key] = {"ok": client.call(api, method, version=version, params=params)}
                except DsmError as exc:
                    results[key] = {"erreur": str(exc), "code": exc.code}
                    if exc.kind is not None:
                        break
    info = {}
    try:
        info = client.call("SYNO.DSM.Info", "getinfo", version=client.best_version("SYNO.DSM.Info", 2) or 1)
    except DsmError:
        pass
    data = {
        "relaxnas": "diagnostic en lecture seule",
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "nas": {k: (info or {}).get(k) for k in ("model", "version_string")},
        "catalogue": {api: catalog[api] for api in wanted},
        "api_services_de_fichiers": sorted(a for a in catalog if "FileServ" in a),
        "reponses": results,
    }
    output.mkdir(parents=True, exist_ok=True)
    model = str((info or {}).get("model") or "NAS").replace("/", "-")
    path = output / f"relaxnas_diagnostic_{model}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
