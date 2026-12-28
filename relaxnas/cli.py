"""Point d'entrée : python -m relaxnas"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

import urllib3

from . import dossier, verified
from .audit import count_by_status, format_report, run_audit
from .textes import MISSING_PDF, resume_bilan
from .connect import WRONG_PASSWORD, LoginGuard, find_nas, parse_address
from .dsm_client import DsmClient, DsmError
from .export import save_snapshot
from .inventory import SERVICE_ENABLE_KEYS, Inventory

OTP_REQUIRED_CODE = 403
OTP_INVALID_CODE = 404


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="relaxnas",
        description=(
            "RelaxNAS : configuration simple d'un NAS Synology (DSM 6.2 et 7.x). "
            "Lecture seule par défaut ; rien n'est modifié sans le mode écriture et une confirmation."
        ),
    )
    parser.add_argument(
        "host",
        nargs="?",
        default=None,
        help="Adresse du NAS (ex. 192.168.1.6 ou 192.168.1.6:5001) — optionnel avec --gui",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Ouvre l'interface graphique",
    )
    parser.add_argument(
        "--scheme",
        choices=("https", "http"),
        default=None,
        help="Protocole (défaut : détection automatique, HTTPS d'abord)",
    )
    parser.add_argument(
        "--port", type=int, default=None,
        help="Port (défaut : détection automatique, 5001 en HTTPS puis 5000 en HTTP)",
    )
    parser.add_argument("--user", "-u", default=None, help="Nom du compte administrateur")
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Accepte le certificat HTTPS auto-signé du NAS",
    )
    parser.add_argument(
        "--bilan",
        action="store_true",
        help="Affiche le bilan de sécurité détaillé (en lecture seule)",
    )
    parser.add_argument(
        "--rapport",
        action="store_true",
        help="Enregistre aussi un rapport PDF à lire ou à imprimer (fonctionne avec --depuis)",
    )
    parser.add_argument(
        "--diagnostic",
        action="store_true",
        help=("Lecture seule : enregistre ce que le NAS renvoie pour les réglages pas encore "
              "lus (mise à jour de DSM, mots de passe faibles, Rsync), dans un fichier à envoyer"),
    )
    parser.add_argument(
        "--essai-ecriture",
        action="store_true",
        help=("Essai d'écriture v0.3 : change puis remet le droit du compte « relaxtest » "
              "sur le dossier « RelaxTest », et rien d'autre"),
    )
    parser.add_argument(
        "--essai-comptes",
        action="store_true",
        help=("Essai des comptes v0.4 : crée le compte « relaxessai » (désactivé) et le groupe "
              "« relaxgroupe », les modifie et relit le NAS ; rien d'autre, aucune suppression"),
    )
    parser.add_argument(
        "--essai-dossiers",
        action="store_true",
        help=("Essai des dossiers partagés v0.4 : crée le dossier « RelaxEssai », change sa "
              "description et sa corbeille, relit le NAS ; rien d'autre, aucune suppression"),
    )
    parser.add_argument(
        "--essai-suppression",
        action="store_true",
        help=("Essai des suppressions sans risque : crée puis supprime le dossier vide « RelaxEssai », "
              "le compte « relaxessai » et le groupe « relaxgroupe » ; rien d'autre"),
    )
    parser.add_argument(
        "--depuis",
        type=Path,
        default=None,
        metavar="FICHIER.json",
        help="Calcule le bilan à partir d'une copie déjà enregistrée, sans se connecter au NAS",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help=f"Dossier où enregistrer les fichiers (défaut : « {dossier.NAME} », dans ton dossier personnel)",
    )
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> int:
    if not args.gui and args.output is None and (args.host or args.rapport):
        try:
            args.output = dossier.ready()
        except OSError as exc:  # avant toute connexion : rien n'est fait sans pouvoir l'enregistrer
            print(f"[ERREUR] Dossier {dossier.files_dir()} impossible à créer : {exc}. "
                  "Choisis-en un autre avec --output.", file=sys.stderr)
            return 2
    if args.gui:
        from .gui import run_gui

        ignored = [flag for flag, on in (("--depuis", args.depuis is not None),
                                         ("--rapport", getattr(args, "rapport", False)),
                                         ("--essai-ecriture", getattr(args, "essai_ecriture", False)),
                                         ("--essai-comptes", getattr(args, "essai_comptes", False)),
                                         ("--essai-dossiers", getattr(args, "essai_dossiers", False)),
                                         ("--essai-suppression", getattr(args, "essai_suppression", False)),
                                         ("--diagnostic", getattr(args, "diagnostic", False))) if on]
        if ignored:
            print(f"Attention : avec --gui, {', '.join(ignored)} "
                  f"{'est ignoré' if len(ignored) == 1 else 'sont ignorés'}.", file=sys.stderr)

        run_gui(host=args.host, port=args.port, user=args.user, insecure=args.insecure)
        return 0

    if args.depuis is not None:
        try:
            snapshot = json.loads(args.depuis.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"[ERREUR] Lecture de {args.depuis} : {exc}", file=sys.stderr)
            return 2
        findings = verified.apply(snapshot, run_audit(snapshot))
        print(format_report(snapshot, findings))
        return write_report(snapshot, args.output, findings) if args.rapport else 0

    if not args.host:
        print("[ERREUR] Indique l'adresse du NAS, par exemple : relaxnas 192.168.1.6", file=sys.stderr)
        return 2

    if args.insecure:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    try:
        address = parse_address(args.host, args.port, args.scheme)
        print(f"Recherche du NAS {address.host}…")
        found = find_nas(address.host, port=address.port, scheme=address.scheme, verify=not args.insecure)
    except DsmError as exc:
        print(f"[ERREUR] {exc}", file=sys.stderr)
        return 2
    client = found.client
    if found.note:
        print(f"[NOTE] {found.note}")
    inventory = Inventory(client)

    account = args.user or input("Compte administrateur DSM : ")
    guard = LoginGuard()
    while True:
        password = getpass.getpass("Mot de passe (non enregistré) : ")
        try:
            login_with_2fa(client, account, password)
            break
        except DsmError as exc:
            guard.record(address.host, account, exc)
            if exc.code == WRONG_PASSWORD and not guard.blocked(address.host, account):
                print(f"[ATTENTION] {guard.message(address.host, account)}")
                continue
            if exc.code == WRONG_PASSWORD:
                print(f"[ERREUR] {guard.message(address.host, account)}", file=sys.stderr)
            else:
                print(f"[ERREUR] Connexion : {exc}", file=sys.stderr)
            return 2

    if args.diagnostic:
        from .diagnostic import run as run_diagnostic

        try:
            path = run_diagnostic(client, args.output)
        except DsmError as exc:
            print(f"[ERREUR] {exc}", file=sys.stderr)
            return 2
        finally:
            client.logout()
        print(f"\nDiagnostic enregistré (lecture seule, rien n'a été modifié) : {path.resolve()}")
        return 0

    if args.essai_ecriture:
        try:
            return run_write_test(client, args.output)
        finally:
            client.logout()

    if getattr(args, "essai_suppression", False):
        try:
            return run_deletion_test(client, args.output)
        finally:
            client.logout()

    if getattr(args, "essai_dossiers", False):
        try:
            return run_folders_test(client, args.output)
        finally:
            client.logout()

    if args.essai_comptes:
        try:
            return run_accounts_test(client, args.output)
        finally:
            client.logout()

    print(f"Connecté à {client.base_url} — lecture de la configuration (aucune modification)…")
    try:
        snapshot = inventory.collect()
    finally:
        client.logout()

    findings = verified.apply(snapshot, run_audit(snapshot))
    snapshot["security_report"] = [f.to_dict() for f in findings]
    path = save_snapshot(snapshot, args.output)
    print_summary(snapshot)
    if args.bilan:
        print()
        print(format_report(snapshot, findings))
    else:
        counts = count_by_status(findings)
        print(f"\nBilan de sécurité : {resume_bilan(counts)}. Détail : ajoute --bilan")
    print(f"\nCopie de la configuration enregistrée : {path.resolve()}")
    return write_report(snapshot, args.output, findings) if args.rapport else 0


def run_write_test(client: DsmClient, output: Path) -> int:
    from datetime import datetime

    from .dsm_client import TEST_ACCOUNT, TEST_SHARE
    from .essai import run_test

    print(f"\nEssai d'écriture : RelaxNAS va changer 4 fois le droit du compte « {TEST_ACCOUNT} » "
          f"sur le dossier « {TEST_SHARE} », relire le NAS après chaque changement, puis remettre "
          "le droit de départ. Rien d'autre n'est modifié.")
    if input("Pour lancer l'essai, tape OUI : ").strip().upper() != "OUI":
        print("Essai annulé : rien n'a été modifié.")
        return 0
    try:
        result = run_test(client)
    except DsmError as exc:
        print(f"[ERREUR] {exc}", file=sys.stderr)
        return 2
    if result.stopped:
        print(f"[ARRÊT] {result.stopped}")
    if result.restored is not None:
        print("Droit de départ remis et vérifié." if result.restored
              else "[ATTENTION] Le droit de départ n'a pas pu être remis : vérifie-le dans DSM.")
    ok = bool(result.steps) and all(step.ok for step in result.steps)
    print("\nRÉSULTAT : l'essai est réussi." if ok else "\nRÉSULTAT : l'essai n'est pas complet.")
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"relaxnas_essai_ecriture_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Compte rendu enregistré : {path.resolve()}")
    return 0 if ok and result.restored else 1


def run_deletion_test(client: DsmClient, output: Path) -> int:
    from datetime import datetime
    from getpass import getpass

    from .dsm_client import ESSAI_GROUP, ESSAI_SHARE, ESSAI_USER
    from .essai_suppression import run_deletion_test as run

    print(f"\nEssai des suppressions : RelaxNAS va créer s'il le faut, puis SUPPRIMER, le dossier "
          f"« {ESSAI_SHARE} » (seulement s'il est vide), le compte « {ESSAI_USER} » (désactivé) et le "
          f"groupe « {ESSAI_GROUP} » (seulement s'il n'a aucun membre), en relisant le NAS. "
          "Aucun autre dossier, compte ni groupe ne peut être supprimé.")
    if input("Pour lancer l'essai, tape OUI : ").strip().upper() != "OUI":
        print("Essai annulé : rien n'a été modifié.")
        return 0
    print("Mot de passe pour le compte d'essai, s'il faut le créer (rien ne s'affiche ; il doit "
          "respecter les règles du NAS ; il n'est enregistré nulle part).")
    password = getpass("Mot de passe du compte d'essai : ")
    if not password or getpass("Retape-le : ") != password:
        print("Les deux mots de passe sont différents (ou vides) : essai annulé, rien n'a été modifié.")
        return 1
    try:
        result = run(client, password)
    except DsmError as exc:
        print(f"[ERREUR] {exc}", file=sys.stderr)
        return 2
    finally:
        password = ""
    ok = bool(result.steps) and all(step.ok or step.protected for step in result.steps) \
        and not result.stopped
    kept = [step for step in result.steps if step.protected]
    print("\nRÉSULTAT : l'essai est réussi." if ok and not kept else
          "\nRÉSULTAT : l'essai est réussi ; la protection a joué (rien de ce qui contient des "
          "données n'a été supprimé)." if ok else "\nRÉSULTAT : l'essai n'est pas complet.")
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"relaxnas_essai_suppression_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Compte rendu enregistré : {path.resolve()}")
    return 0 if ok else 1


def run_folders_test(client: DsmClient, output: Path) -> int:
    from datetime import datetime

    from .dsm_client import ESSAI_SHARE
    from .essai_dossiers import run_folders_test as run

    print(f"\nEssai des dossiers : RelaxNAS va créer le dossier partagé « {ESSAI_SHARE} » (vide), "
          "changer sa description, désactiver puis réactiver sa corbeille, en relisant le NAS "
          "après chaque étape. Aucun autre dossier n'est touché, rien n'est supprimé. À la fin, "
          "tu supprimeras toi-même ce dossier dans DSM.")
    if input("Pour lancer l'essai, tape OUI : ").strip().upper() != "OUI":
        print("Essai annulé : rien n'a été modifié.")
        return 0
    try:
        result = run(client)
    except DsmError as exc:
        print(f"[ERREUR] {exc}", file=sys.stderr)
        return 2
    if result.stopped:
        print(f"[ARRÊT] {result.stopped}")
    ok = bool(result.steps) and all(step.ok for step in result.steps) and not result.stopped
    print("\nRÉSULTAT : l'essai est réussi." if ok else "\nRÉSULTAT : l'essai n'est pas complet.")
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"relaxnas_essai_dossiers_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Compte rendu enregistré : {path.resolve()}")
    return 0 if ok else 1


def run_accounts_test(client: DsmClient, output: Path) -> int:
    from datetime import datetime
    from getpass import getpass

    from .dsm_client import ESSAI_GROUP, ESSAI_USER
    from .essai_comptes import run_accounts_test as run

    print(f"\nEssai des comptes : RelaxNAS va créer le compte « {ESSAI_USER} » (désactivé) et le "
          f"groupe « {ESSAI_GROUP} », les modifier et relire le NAS après chaque étape. "
          "Aucun autre compte ni groupe n'est touché, rien n'est supprimé. À la fin, le compte reste "
          "désactivé : tu le supprimeras toi-même dans DSM, avec le groupe.")
    if input("Pour lancer l'essai, tape OUI : ").strip().upper() != "OUI":
        print("Essai annulé : rien n'a été modifié.")
        return 0
    print("Choisis un mot de passe pour le compte d'essai (rien ne s'affiche quand tu tapes ; "
          "il doit respecter les règles de mot de passe du NAS ; il n'est enregistré nulle part).")
    password = getpass("Mot de passe du compte d'essai : ")
    if not password or getpass("Retape-le : ") != password:
        print("Les deux mots de passe sont différents (ou vides) : essai annulé, rien n'a été modifié.")
        return 1
    try:
        result = run(client, password)
    except DsmError as exc:
        print(f"[ERREUR] {exc}", file=sys.stderr)
        return 2
    finally:
        password = ""
    if result.stopped:
        print(f"[ARRÊT] {result.stopped}")
    if result.left_disabled is not None:
        print(f"Le compte « {ESSAI_USER} » est désactivé (vérifié)." if result.left_disabled
              else f"[ATTENTION] Le compte « {ESSAI_USER} » n'a pas pu être désactivé : "
                   "désactive-le ou supprime-le dans DSM.")
    ok = bool(result.steps) and all(step.ok for step in result.steps) and not result.stopped
    print("\nRÉSULTAT : l'essai est réussi." if ok else "\nRÉSULTAT : l'essai n'est pas complet.")
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"relaxnas_essai_comptes_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Compte rendu enregistré : {path.resolve()}")
    return 0 if ok and result.left_disabled else 1


def write_report(snapshot: dict, output: Path, findings: list | None = None) -> int:
    try:
        from .report import report_filename, save_report
    except ImportError:
        print(f"[ERREUR] {MISSING_PDF}", file=sys.stderr)
        return 2
    try:
        path = save_report(snapshot, output / report_filename(snapshot), findings)
    except OSError as exc:
        print(f"[ERREUR] Rapport non enregistré : {exc}", file=sys.stderr)
        return 2
    print(f"Rapport PDF enregistré : {path.resolve()}")
    return 0


def login_with_2fa(client: DsmClient, account: str, password: str) -> None:
    """Connexion ; demande le code 2FA si le compte en a un. Lève DsmError en cas d'échec."""
    try:
        client.login(account, password)
    except DsmError as exc:
        if exc.code != OTP_REQUIRED_CODE:
            raise
        print("Ce compte a la vérification en 2 étapes (2FA) activée.")
        otp = input("Code à 6 chiffres de l'application d'authentification : ").strip()
        client.login(account, password, otp_code=otp)


def account_state(expired) -> str:
    """DSM renvoie « expired » sous forme de texte : "normal" (actif),
    "now" (désactivé) ou une date d'expiration. Un simple test de vérité
    affichait donc tous les comptes comme désactivés."""
    if expired is True or (isinstance(expired, str) and expired.lower() == "now"):
        return " [désactivé]"
    if isinstance(expired, str) and expired and expired.lower() != "normal":
        return f" [expire le {expired}]"
    return ""


def print_summary(snapshot: dict) -> None:
    info = snapshot.get("dsm_info", {}) or {}
    print("\n=== Résumé ===")
    print(f"Modèle          : {info.get('model', 'inconnu')}")
    print(f"Version DSM     : {info.get('version_string', info.get('version', 'inconnu'))}")
    print(f"Nom du NAS      : {info.get('hostname', 'inconnu')}")

    users = (snapshot.get("users", {}) or {}).get("users", []) or []
    groups = (snapshot.get("groups", {}) or {}).get("groups", []) or []
    shares = (snapshot.get("shares", {}) or {}).get("shares", []) or []
    print(f"Utilisateurs    : {len(users)}")
    for user in users:
        name = user.get("name", "?")
        expired = account_state(user.get("expired"))
        print(f"  - {name}{expired}")
    print(f"Groupes         : {len(groups)}")
    for group in groups:
        print(f"  - {group.get('name', '?')}")
    print(f"Dossiers partagés : {len(shares)}")
    for share in shares:
        name = share.get("name", "?")
        recycle = " (corbeille)" if share.get("enable_recycle_bin") else ""
        print(f"  - {name}{recycle}")

    services = snapshot.get("services", {}) or {}
    enabled = []
    for key, block in services.items():
        candidates = SERVICE_ENABLE_KEYS.get(key, ("enable",))
        if isinstance(block, dict) and any(block.get(k) for k in candidates):
            enabled.append(key)
    print(f"Services activés : {', '.join(enabled) if enabled else 'aucun détecté'}")

    meta = snapshot.get("meta", {}) or {}
    errors = meta.get("errors", []) or []
    if errors:
        print(f"\nSections incomplètes ({len(errors)}) — voir meta.errors dans le JSON :")
        for err in errors:
            print(f"  - {err['section']} : {err['error']}")
    warnings = meta.get("warnings", []) or []
    if warnings:
        print(f"Sections non disponibles ({len(warnings)}) — voir meta.warnings dans le JSON :")
        for warn in warnings:
            print(f"  - {warn['section']} : {warn['error']}")


def main(argv: list[str] | None = None) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
