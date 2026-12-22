"""Rapport imprimable (PDF) d'un NAS : résumé, bilan de sécurité et configuration.

Tout est calculé sur l'instantané déjà lu : aucun appel au NAS ici.
Fond blanc et peu de couleur, pour l'impression ; chaque statut est aussi écrit
en toutes lettres, pour rester lisible en noir et blanc.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from . import __version__
from .audit import (STATUS_LABELS, STATUS_ORDER, Finding, as_bool, by_category, count_by_status,
                    run_audit)
from .inventory import SERVICE_ENABLE_KEYS
from .textes import accord, nb, resume_bilan

ASSETS = Path(__file__).parent / "assets"
FONT = "DejaVu"

INK = (33, 25, 45)
DIM = (95, 88, 108)
RULE = (214, 208, 224)
ACCENT = (200, 38, 2)
STATUS_INK = {
    "risk": (190, 25, 35),
    "warn": (165, 88, 0),
    "ok": (20, 115, 70),
    "info": (40, 85, 170),
    "verified": (20, 115, 70),
    "unknown": (95, 95, 105),
}
SERVICE_NAMES = {
    "smb": "Partage Windows (SMB)",
    "afp": "Partage Mac (AFP)",
    "ftp": "FTP",
    "nfs": "Partage Linux (NFS)",
    "rsync": "Rsync",
    "user_home": "Dossiers personnels",
}
MARGIN = 18
PRIVACY = "Ce rapport contient les noms des comptes et des dossiers : garde-le pour toi."


def report_date(snapshot: dict) -> datetime:
    """Date de lecture du NAS si elle est connue (copie relue), sinon maintenant ; heure locale."""
    meta = snapshot.get("meta") or {}
    for raw in (meta.get("collected_at"), meta.get("exported_at")):
        if isinstance(raw, str):
            try:
                return datetime.fromisoformat(raw).astimezone()
            except ValueError:
                continue
    return datetime.now().astimezone()


def nas_name(snapshot: dict) -> str:
    info = snapshot.get("dsm_info") or {}
    return str(info.get("hostname") or (snapshot.get("meta") or {}).get("host") or "NAS")


def report_filename(snapshot: dict) -> str:
    safe = re.sub(r"[^\w.-]+", "-", nas_name(snapshot)).strip("-.") or "NAS"
    return f"relaxnas_rapport_{safe}_{report_date(snapshot).strftime('%Y%m%d_%H%M%S')}.pdf"


def _named(block: Any, key: str) -> list[dict[str, Any]]:
    items = (block or {}).get(key) if isinstance(block, dict) else None
    return [i for i in items or [] if isinstance(i, dict) and i.get("name")]


def account_label(user: dict[str, Any]) -> str:
    expired = user.get("expired")
    if expired is True or (isinstance(expired, str) and expired.lower() == "now"):
        return f"{user['name']} (désactivé)"
    if isinstance(expired, str) and expired and expired.lower() != "normal":
        return f"{user['name']} (expire le {expired})"
    return str(user["name"])


def service_state(key: str, block: Any) -> str:
    """« activé », « désactivé », ou « non vérifié » si aucun champ connu n'a été lu."""
    values = [as_bool(block[k]) for k in SERVICE_ENABLE_KEYS.get(key, ("enable",))
              if isinstance(block, dict) and k in block]
    known = [value for value in values if value is not None]
    if not known:
        return "non vérifié"
    return "activé" if any(known) else "désactivé"


class _Report(FPDF):
    def __init__(self, title: str):
        super().__init__(format="A4")
        self.add_font(FONT, "", str(ASSETS / "DejaVuSans.ttf"))
        self.add_font(FONT, "B", str(ASSETS / "DejaVuSans-Bold.ttf"))
        self.set_margins(MARGIN, 16, MARGIN)
        self.c_margin = 0  # texte aligné sur les filets
        self.set_auto_page_break(True, margin=20)
        self.set_title(title)
        self.set_creator(f"RelaxNAS {__version__}")
        self.set_lang("fr-FR")
        self.nas = title

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.text_line(self.nas, size=8, color=DIM)
        self.ln(3)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font(FONT, "", 7.5)
        self.set_text_color(*DIM)
        self.cell(self.epw - 25, 5, PRIVACY)
        self.cell(25, 5, f"Page {self.page_no()}/{{nb}}", align="R")

    # -------------------------------------------------------------- briques

    def text_line(self, text: str, size: float = 9.5, bold: bool = False,
                  color: tuple[int, int, int] = INK, indent: float = 0, gap: float = 0) -> None:
        self.set_font(FONT, "B" if bold else "", size)
        self.set_text_color(*color)
        self.set_x(MARGIN + indent)
        self.multi_cell(self.epw - indent, size * 0.5, text, align="L",
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if gap:
            self.ln(gap)

    def keep(self, height: float) -> None:
        """Change de page s'il reste moins de `height` mm (pas de titre seul en bas)."""
        if self.will_page_break(height):
            self.add_page()

    def section(self, title: str, height: float = 35) -> None:
        self.keep(height)
        self.ln(4)
        self.text_line(title, size=14, bold=True, gap=1)
        self.set_draw_color(*ACCENT)
        self.set_line_width(0.6)
        self.line(MARGIN, self.get_y(), MARGIN + 16, self.get_y())
        self.ln(3)

    def subsection(self, title: str, height: float = 26) -> None:
        self.keep(height)
        self.ln(2)
        self.text_line(title, size=10.5, bold=True, color=ACCENT, gap=1)

    def height_of(self, text: str, size: float, width: float, bold: bool = False) -> float:
        self.set_font(FONT, "B" if bold else "", size)
        return self.multi_cell(width, size * 0.5, text, align="L", dry_run=True, output="HEIGHT")

    def finding(self, item: Finding, full: bool) -> None:
        """Un point du bilan, jamais coupé entre deux pages."""
        color = STATUS_INK.get(item.status, DIM)
        indent = 31
        lines: list[tuple[str, float, bool, tuple[int, int, int]]] = [(item.detail, 9, False, INK)]
        if item.advice and not item.verified_on:
            lines.append((f"→ {item.advice}", 9, True, INK))
        if item.where and not item.verified_on and (item.advice or item.status in ("risk", "warn")):
            lines.append((f"Dans DSM : {item.where}", 8, False, DIM))
        if item.verified_on:
            day = "/".join(reversed(item.verified_on.split("-")))
            lines.append((f"Vérifié à la main le {day} : RelaxNAS ne peut pas le lire lui-même.",
                          8, False, DIM))
        if full and item.help:
            lines.append((item.help, 8, False, DIM))
        width = self.epw - indent
        self.keep(self.height_of(item.title, 9.5, width, bold=True)
                  + sum(self.height_of(text, size, width, bold) for text, size, bold, _ in lines))

        top = self.get_y()
        self.set_font(FONT, "B", 8)
        self.set_text_color(*color)
        self.set_x(MARGIN + 4)
        self.cell(indent - 4, 4.75, STATUS_LABELS.get(item.status, item.status))
        self.set_y(top)
        self.text_line(item.title, size=9.5, bold=True, indent=indent)
        for text, size, bold, ink in lines:
            self.text_line(text, size=size, bold=bold, color=ink, indent=indent)
        self.set_draw_color(*color)
        self.set_line_width(1)
        self.line(MARGIN + 0.5, top + 0.5, MARGIN + 0.5, self.get_y() - 0.5)
        self.ln(3)

    def row(self, label: str, value: str, width: float = 55) -> None:
        height = max(self.height_of(label, 9, width - 3, bold=True),
                     self.height_of(value, 9, self.epw - width))
        self.keep(height + 3)
        top, page = self.get_y(), self.page
        self.set_font(FONT, "B", 9)
        self.set_text_color(*INK)
        self.multi_cell(width - 3, 4.5, label, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        bottom = self.get_y()
        self.set_y(top)
        self.text_line(value, size=9, indent=width)
        if self.page == page:  # une très longue liste peut continuer sur la page suivante
            self.set_y(max(bottom, self.get_y()))
        self.ln(1)
        self.set_draw_color(*RULE)
        self.set_line_width(0.15)
        self.line(MARGIN, self.get_y(), MARGIN + self.epw, self.get_y())
        self.ln(1.2)


def _cover(pdf: _Report, snapshot: dict, findings: list[Finding]) -> None:
    info = snapshot.get("dsm_info") or {}
    when = report_date(snapshot)
    pdf.text_line("RAPPORT RELAXNAS", size=8.5, bold=True, color=ACCENT, gap=1)
    pdf.text_line(nas_name(snapshot), size=22, bold=True, gap=1)
    facts = [f"Synology {info['model']}" if info.get("model") else "",
             str(info.get("version_string") or ""),
             f"lu le {when.strftime('%d/%m/%Y à %H:%M')}"]
    pdf.text_line(" · ".join(f for f in facts if f), size=10, color=DIM, gap=5)

    counts = count_by_status(findings)
    worst = "risk" if counts["risk"] else "warn" if counts["warn"] else "ok"
    pdf.text_line(resume_bilan(counts), size=12, bold=True, color=STATUS_INK[worst], gap=1)
    others = [nb(counts["info"], "information")] if counts["info"] else []
    if counts["unknown"]:
        others.append(f"{nb(counts['unknown'], 'point')} non {accord(counts['unknown'], 'vérifié', 'vérifiés')}"
                      " (réglage que ce NAS n'a pas permis de lire)")
    if others:
        pdf.text_line(" · ".join(others), size=9, color=DIM)
    pdf.text_line("RelaxNAS a seulement lu le NAS : rien n'a été modifié.", size=9, color=DIM)

    todo = sorted((f for f in findings if f.status in ("risk", "warn")),
                  key=lambda f: STATUS_ORDER.index(f.status))
    pdf.section("À faire")
    if not todo:
        pdf.text_line("Rien à corriger parmi les points vérifiés.")
    for item in todo:
        pdf.finding(item, full=False)


def _names(names: Iterable[str]) -> str:
    return ", ".join(names) or "aucun"


def _configuration(pdf: _Report, snapshot: dict) -> None:
    users, groups = _named(snapshot.get("users"), "users"), _named(snapshot.get("groups"), "groups")
    shares = _named(snapshot.get("shares"), "shares")
    pdf.add_page()
    pdf.section("Configuration")

    pdf.subsection("Comptes et groupes")
    pdf.row("Utilisateurs", _names(map(account_label, users)) if users else "non lus")
    pdf.row("Groupes", _names(str(g["name"]) for g in groups) if groups else "non lus")

    pdf.subsection("Dossiers partagés")
    if not shares:
        pdf.text_line("Aucun dossier partagé lu.", size=9)
    else:
        pdf.text_line("Droits réglés directement pour chaque compte et chaque groupe. Les droits des "
                      "groupes s'y ajoutent, sauf refus réglé dans DSM.", size=8, color=DIM, gap=1.5)
    for share in shares:
        name = str(share["name"])
        lines = []
        for label, section in (("utilisateurs", "share_rights"), ("groupes", "share_group_rights")):
            rights = (snapshot.get(section) or {}).get(name)
            if rights is None:
                lines.append(f"Droits des {label} : non lus")
                continue
            for right, verb in (("rw", "Lecture et écriture"), ("r", "Lecture seule"),
                                ("deny", "Pas d'accès"), ("custom", "Personnalisé")):
                who = [str(n) for n, value in rights.items() if value == right]
                if who:
                    lines.append(f"{verb}, {label} : {', '.join(who)}")
        extras = [str(share["vol_path"])] if share.get("vol_path") else []
        if share.get("enable_recycle_bin"):
            extras.append("corbeille activée")
        if extras:
            lines.append(" · ".join(extras))
        pdf.row(name, "\n".join(lines) or "Aucun droit direct")

    services = snapshot.get("services") or {}
    pdf.subsection("Services de fichiers")
    for key, label in SERVICE_NAMES.items():
        pdf.row(label, service_state(key, services.get(key)))

    errors = [e for e in (snapshot.get("meta") or {}).get("errors") or [] if isinstance(e, dict)]
    if errors:
        pdf.subsection("Ce qui n'a pas pu être lu")
        for error in errors:
            pdf.row(str(error.get("section", "?")), str(error.get("error", "")))


def build_report(snapshot: dict, findings: list[Finding] | None = None) -> bytes:
    if findings is None:
        from .verified import apply

        findings = apply(snapshot, run_audit(snapshot))
    pdf = _Report(f"Rapport RelaxNAS : {nas_name(snapshot)}")
    pdf.add_page()
    _cover(pdf, snapshot, findings)
    pdf.add_page()
    pdf.section("Bilan de sécurité, point par point")
    for label, items in by_category(findings):
        pdf.subsection(label)
        for item in items:
            pdf.finding(item, full=True)
    _configuration(pdf, snapshot)
    return bytes(pdf.output())


def save_report(snapshot: dict, path: Path, findings: list[Finding] | None = None) -> Path:
    content = build_report(snapshot, findings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path
