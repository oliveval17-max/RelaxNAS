"""Bilan de sécurité : règles, lecture tolérante, absence de faux « conforme »."""

import json

import pytest

from relaxnas.audit import count_by_status, find, format_report, run_audit

BASE = {
    "dsm_info": {"hostname": "nas-test", "version_string": "DSM 7.2"},
    "users": {"users": [
        {"name": "admin", "expired": "now"},
        {"name": "guest", "expired": "now"},
        {"name": "alice", "expired": "normal"},
    ]},
    "services": {"smb": {"enable_samba": True, "smb_min_protocol": 2}, "ftp": {"enable_ftp": False},
                 "rsync": {"enable": False}},
    "terminal": {"enable_ssh": False, "enable_telnet": False},
    "autoblock": {"enable": True},
    "security": {
        "web": {"enable_https_redirect": True, "http_port": 5000, "https_port": 5001},
        "firewall": {"enable_firewall": True},
        "dos": {"enable_dos": True},
        "quickconnect": {"enabled": False},
        "upgrade": {"autoupdate_type": "hotfix"},
        "update_available": {"update": {"available": False}},
        "password_policy": {"strong_password_enable": True, "min_length": 10,
                            "mixed_case": True, "included_numeric_char": True},
        "otp_policy": {"otp_enforce_option": "admin"},
        "admin_members": {"users": [{"name": "admin"}, {"name": "alice"}]},
        "interfaces": [{"ip": "192.168.1.6", "use_dhcp": False}],
        "ntp": {"enable_ntp": True, "server": "pool.ntp.org"},
        "password_expiry": {"password_expire_enable": False},
        "account_protection": {"enable": True},
        "snmp": {"enable_snmp": False},
        "ipv6": {"eth0": {"addrs": [{"addr": "fe80::211:32ff:fe00:1", "prefix_length": 64}]}},
        "certificates": {"certificates": [{
            "is_default": True, "is_broken": False,
            "issuer": {"common_name": "R11"}, "valid_till": "Dec 31 23:59:59 2099 GMT"}]},
        "router_conf": {"router_brand": "", "router_model": ""},
        "quickconnect_upnp": {"enabled": True},
        "users_detail": {"alice": {"users": [{"name": "alice", "cannot_chg_passwd": False}]}},
        "storage": {
            "disks": [{"name": "Disque 1", "smart_status": "normal", "temp": 38}],
            "volumes": [{"display_name": "Volume 1", "status": "normal",
                         "size": {"total": "1000", "used": "300"}}],
        },
    },
}


def by_id(findings):
    return {f.id: f for f in findings}


def clone():
    return json.loads(json.dumps(BASE))


def test_well_configured_nas_has_no_risk_or_warning():
    counts = count_by_status(run_audit(BASE))
    assert counts["risk"] == 0
    assert counts["warn"] == 0
    assert counts["unknown"] == 0


def test_2fa_is_never_a_reproach():
    for option in ("none", "admin", "user"):
        snap = clone()
        snap["security"]["otp_policy"]["otp_enforce_option"] = option
        assert by_id(run_audit(snap))["2fa"].status == "info"


def test_2fa_help_explains_how_not_to_get_locked_out():
    help_text = by_id(run_audit(BASE))["2fa"].help
    assert "Tes fichiers ne risquent rien" in help_text
    assert "administrateur de secours" in help_text
    assert "ne l'impose jamais" in help_text


def test_active_admin_and_guest_are_risky():
    snap = clone()
    snap["users"]["users"][0]["expired"] = "normal"
    snap["users"]["users"][1]["expired"] = "normal"
    f = by_id(run_audit(snap))
    assert f["account_admin"].status == "risk"
    assert f["account_guest"].status == "risk"


def test_missing_settings_are_unknown_not_ok():
    snap = {"dsm_info": {}, "users": {"users": []}}
    findings = run_audit(snap)
    f = by_id(findings)
    for key in ("https_redirect", "firewall", "autoblock", "password_rules", "quickconnect", "telnet"):
        assert f[key].status == "unknown", key
    # admin/guest absents du NAS : c'est conforme (le compte n'existe pas)
    assert f["account_admin"].status == "ok"


def test_insecure_settings_are_flagged():
    snap = clone()
    sec = snap["security"]
    sec["web"]["enable_https_redirect"] = False
    sec["firewall"]["enable_firewall"] = False
    sec["quickconnect"]["enabled"] = True
    sec["password_policy"] = {"strong_password_enable": False}
    snap["terminal"] = {"enable_ssh": True, "enable_telnet": True}
    snap["services"]["smb"]["smb_min_protocol"] = "SMB1"
    snap["services"]["ftp"]["enable_ftp"] = True
    snap["autoblock"] = {"enable": False}
    f = by_id(run_audit(snap))
    assert f["https_redirect"].status == "warn"
    assert f["firewall"].status == "warn"
    assert f["quickconnect"].status == "warn"
    assert f["password_rules"].status == "warn"
    assert f["ssh"].status == "warn"
    assert f["telnet"].status == "risk"
    assert f["smb1"].status == "risk"
    assert f["ftp"].status == "warn"
    assert f["autoblock"].status == "risk"


def test_disks_and_volumes():
    snap = clone()
    snap["security"]["storage"]["disks"][0]["smart_status"] = "failing"
    snap["security"]["storage"]["volumes"][0]["size"]["used"] = "950"
    f = by_id(run_audit(snap))
    assert f["disks"].status == "risk"
    assert f["volumes"].status == "warn"


def test_dhcp_is_information_with_advice():
    snap = clone()
    snap["security"]["interfaces"][0]["use_dhcp"] = True
    ip = by_id(run_audit(snap))["ip"]
    assert ip.status == "info" and ip.advice


def test_every_finding_explains_itself():
    for finding in run_audit(BASE):
        assert finding.title and finding.detail and finding.help, finding.id


def test_find_searches_nested_keys():
    assert find({"a": {"b": [{"min_length": 8}]}}, "min_length") == 8


def test_format_report_is_readable():
    text = format_report(BASE)
    assert "Bilan de sécurité : nas-test" in text
    assert "Aucun point risqué" in text and "(s)" not in text
    assert "[INFORMATION] Vérification en 2 étapes (2FA)" in text


def test_cli_depuis_snapshot(tmp_path, capsys):
    from relaxnas.cli import main

    path = tmp_path / "snap.json"
    path.write_text(json.dumps(BASE), encoding="utf-8")
    assert main(["--depuis", str(path)]) == 0
    assert "Bilan de sécurité : nas-test" in capsys.readouterr().out


# Valeurs réelles lues sur DS411 / DSM 6.2.4 (14/12/2026)
DS411 = {
    "autoblock": {"attempts": 10, "enable": False, "expire_day": 0, "within_mins": 5},
    "smb": {"enable_samba": True, "smb_max_protocol": 3, "smb_min_protocol": 1, "workgroup": "WORKGROUP"},
    # 22/12/2026 : v3 relue, DSM affiche « M'avertir et me laisser décider »
    "upgrade": {"autoupdate_type": "notify", "smart_nano_enabled": True},
    "ntp": {"date": "2026/12/14", "enable_ntp": "ntp", "server": "time.google.com"},
}


def test_real_ds411_values():
    snap = clone()
    snap["autoblock"] = DS411["autoblock"]
    snap["services"]["smb"] = DS411["smb"]
    snap["security"]["upgrade"] = DS411["upgrade"]
    snap["security"]["ntp"] = DS411["ntp"]
    f = by_id(run_audit(snap))
    assert f["autoblock"].status == "risk"           # case décochée dans DSM
    assert f["smb1"].status == "ok"                  # DSM affiche « SMB2 » pour 1
    assert f["auto_update"].status == "warn"         # DSM prévient seulement (vu dans DSM)
    assert f["ntp"].status == "ok"
    assert "time.google.com" in f["ntp"].detail


def test_smb_numeric_codes():
    for code, expected in ((0, "risk"), (1, "ok"), (2, "ok"), (3, "ok")):
        snap = clone()
        snap["services"]["smb"]["smb_min_protocol"] = code
        assert by_id(run_audit(snap))["smb1"].status == expected, code


def test_manual_time_and_no_auto_update():
    snap = clone()
    snap["security"]["ntp"] = {"enable_ntp": "manual"}
    snap["security"]["upgrade"] = {"autoupdate_type": "none"}
    f = by_id(run_audit(snap))
    assert f["ntp"].status == "warn"
    assert f["auto_update"].status == "warn"


# Valeurs réelles lues sur DS415+ / DSM 7.1.1 (19/12/2026)
DS415 = {
    "password_expiry": {"allow_reset_after_expired": True, "enable_login_prompt": False,
                        "password_expire_enable": False},
    "certificates": {"certificates": [{
        "id": "x", "is_broken": False, "is_default": True,
        "issuer": {"common_name": "Synology Inc. CA", "organization": "Synology Inc."},
        "subject": {"common_name": "synology"}, "valid_till": "Jun 10 08:11:36 2030 GMT"}]},
    "router_conf": {"router_brand": "", "router_model": "", "support_upnp": ""},
    "quickconnect_upnp": {"enabled": True},
    "quickconnect": {"enabled": False},
}


def test_real_ds415_values():
    snap = clone()
    snap["security"].update(DS415)
    f = by_id(run_audit(snap))
    assert f["password_expiry"].status == "info"
    assert "Désactivée" in f["password_expiry"].detail
    assert f["certificate"].status == "info"
    assert "Synology" in f["certificate"].detail and "2030" in f["certificate"].detail
    assert f["upnp"].status == "ok"   # QuickConnect désactivé : son UPnP est sans effet


def test_upnp_warns_when_quickconnect_can_open_ports():
    snap = clone()
    snap["security"]["quickconnect"] = {"enabled": True}
    snap["security"]["quickconnect_upnp"] = {"enabled": True}
    assert by_id(run_audit(snap))["upnp"].status == "warn"


def test_certificate_expired_and_soon():
    from datetime import datetime, timezone

    from relaxnas.audit import check_certificate

    snap = clone()
    cert = snap["security"]["certificates"]["certificates"][0]
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    cert["valid_till"] = "Dec 1 00:00:00 2026 GMT"
    assert check_certificate(snap, now).status == "risk"
    cert["valid_till"] = "Jan 10 00:00:00 2027 GMT"
    assert check_certificate(snap, now).status == "warn"
    cert["valid_till"] = "unparsable"
    assert check_certificate(snap, now).status == "ok"


def test_password_change_right_is_information():
    snap = clone()
    snap["security"]["users_detail"] = {"alice": {"users": [{"cannot_chg_passwd": True}]}}
    f = by_id(run_audit(snap))["password_change_right"]
    assert f.status == "info" and "ne peuvent pas : alice" in f.detail
    snap["security"]["users_detail"] = {}
    assert by_id(run_audit(snap))["password_change_right"].status == "unknown"


def test_menu_paths_follow_dsm_version():
    snap = clone()
    snap["dsm_info"]["version_string"] = "DSM 7.1.1-42962 Update 10"
    f = by_id(run_audit(snap))
    assert "Portail de connexion" in f["https_redirect"].where
    assert "Options régionales → Temps" in f["ntp"].where
    assert "Utilisateur et groupe → Avancé → Configuration du mot de passe" in f["password_rules"].where
    snap["dsm_info"]["version_string"] = "DSM 6.2.4-25556 Update 8"
    f = by_id(run_audit(snap))
    assert "Réseau → Paramètres DSM" in f["https_redirect"].where
    assert "Sécurité → Compte → Blocage auto" in f["autoblock"].where
    assert not f["ntp"].where.endswith("*")
    snap["dsm_info"] = {}
    f = by_id(run_audit(snap))
    assert "DSM 7 :" in f["https_redirect"].where and "DSM 6 :" in f["https_redirect"].where


def test_every_finding_has_a_menu_path():
    snap = clone()
    snap["security"]["interfaces"] = [{"ip": "192.168.1.6", "ipv6": ["2a01:db8::1/64"]}]
    for finding in run_audit(snap):
        assert finding.where, finding.id


def test_ipv6_public_without_firewall_warns():
    snap = clone()
    snap["security"]["interfaces"] = [{"ip": "192.168.1.6",
                                       "ipv6": ["2a01:db8::1/64", "fe80::1/64"]}]
    snap["security"]["firewall"] = {"enable_firewall": False}
    f = by_id(run_audit(snap))["ipv6"]
    assert f.status == "warn"
    assert "2a01" not in f.detail          # l'adresse n'est jamais affichée
    snap["security"]["firewall"] = {"enable_firewall": True}
    assert by_id(run_audit(snap))["ipv6"].status == "info"
    snap["security"]["interfaces"] = [{"ip": "192.168.1.6", "ipv6": ["fe80::1/64", "fd00::5/64"]}]
    assert by_id(run_audit(snap))["ipv6"].status == "ok"


def test_ipv6_not_read_is_unknown_not_ok():
    """Cas réel DS415+ : la liste des interfaces ne contient que l'IPv4."""
    snap = clone()
    snap["security"]["interfaces"] = [{"ifname": "eth0", "ip": "192.168.1.6", "use_dhcp": True}]
    snap["security"].pop("ipv6", None)
    assert by_id(run_audit(snap))["ipv6"].status == "unknown"
    snap["security"]["ipv6"] = {"eth0": {"addrs": [{"addr": "2a01:db8::5", "prefix_length": 64}]}}
    snap["security"]["firewall"] = {"enable_firewall": False}
    assert by_id(run_audit(snap))["ipv6"].status == "warn"


def test_snmp_and_account_protection():
    snap = clone()
    snap["security"]["snmp"] = {"enable_snmp": True, "enable_snmpv1v2c": True}
    snap["security"]["account_protection"] = {"enable": False}
    f = by_id(run_audit(snap))
    assert f["snmp"].status == "warn"
    assert f["account_protection"].status == "info"


def test_password_rules_dsm6_details():
    """Forme réelle renvoyée par DSM 6.2.4 (DS411, 21/12/2026)."""
    snap = clone()
    snap["dsm_info"]["version_string"] = "DSM 6.2.4-25556 Update 8"
    snap["security"]["password_policy"] = {
        "enable_reset_passwd_by_email": False, "password_must_change": False,
        "strong_password": {"exclude_username": True, "history_num": 0,
                            "included_numeric_char": True, "included_special_char": False,
                            "min_length": 8, "min_length_enable": True, "mixed_case": True}}
    f = by_id(run_audit(snap))["password_rules"]
    assert f.status == "ok"
    assert f.detail == ("Règles en place : 8 caractères minimum, majuscules et minuscules, chiffres, "
                        "sans le nom ni la description du compte. Non exigé : caractères spéciaux.")
    assert f.where.endswith("Utilisateur → Avancé → Configuration du mot de passe")

    rules = snap["security"]["password_policy"]["strong_password"]
    rules.update(min_length_enable=False, history_num=3, included_special_char=True)
    f = by_id(run_audit(snap))["password_rules"]
    assert f.status == "warn"  # sans longueur minimale imposée
    assert "différent des 3 derniers" in f.detail
    assert "Non exigé : longueur minimale." in f.detail


def test_no_unverified_menu_path_left():
    from relaxnas.audit import MENU_PATHS

    assert not [k for k, paths in MENU_PATHS.items() if any(p.endswith("*") for p in paths)]


@pytest.mark.parametrize("answer, status", [
    ({"update": {"available": False}}, "ok"),       # DSM 6.2.4, v2 (relevé le 22/12/2026)
    ({"available": False}, "ok"),                   # DSM 6.2.4, v1
    ({"update": {"available": True, "version": "DSM 6.2.4-25556 Update 10"}}, "warn"),
    (None, "unknown"),
])
def test_update_available(answer, status):
    snap = clone()
    if answer is None:
        snap["security"].pop("update_available", None)
    else:
        snap["security"]["update_available"] = answer
    f = by_id(run_audit(snap))["update_available"]
    assert f.status == status
    if status == "warn":
        assert "Update 10" in f.detail


def test_auto_update_never_trusts_upgrade_type_alone():
    """Faux « conforme » du 21/12/2026 : v1 renvoyait upgrade_type "hotfix" pour « M'avertir »."""
    snap = clone()
    snap["security"]["upgrade"] = {"auto_download": True, "upgrade_type": "hotfix"}
    assert by_id(run_audit(snap))["auto_update"].status == "unknown"
    snap["security"]["upgrade"] = {"autoupdate_enable": True, "autoupdate_type": "notify", "upgrade_type": "hotfix"}
    assert by_id(run_audit(snap))["auto_update"].status == "warn"


@pytest.mark.parametrize("rsync, status", [
    ({"enable": False, "enable_custom_config": False, "enable_rsync_account": False,
      "rsync_sshd_port": "22"}, "ok"),  # DSM 6.2.4, SYNO.Backup.Service.NetworkBackup (DS411, 22/12/2026)
    ({"enable": True}, "info"),
    (None, "unknown"),
])
def test_rsync(rsync, status):
    snap = clone()
    if rsync is None:
        snap["services"].pop("rsync", None)
    else:
        snap["services"]["rsync"] = rsync
    assert by_id(run_audit(snap))["rsync"].status == status


def test_password_rules_dsm7_after_saving():
    """Réponse réelle du DS415+ (DSM 7.1.1, 22/12/2026), cases « faible » et « spéciaux » cochées."""
    snap = clone()
    snap["security"]["password_policy"] = {"strong_password": {
        "exclude_common_password": True, "exclude_history": False, "exclude_username": True,
        "history_num": 1, "included_numeric_char": True, "included_special_char": True,
        "min_length": 8, "min_length_enable": True, "mixed_case": True}}
    f = by_id(run_audit(snap))["password_rules"]
    assert f.detail == ("Règles en place : 8 caractères minimum, majuscules et minuscules, chiffres, "
                        "caractères spéciaux, refus des mots de passe faibles, "
                        "sans le nom ni la description du compte.")
    assert "différent" not in f.detail  # historique décoché malgré history_num 1
    snap["security"]["password_policy"]["strong_password"]["exclude_common_password"] = False
    assert "Non exigé : refus des mots de passe faibles" in by_id(run_audit(snap))["password_rules"].detail


def test_auto_update_dsm7_recommended():
    snap = clone()
    snap["security"]["upgrade"] = {"autoupdate_type": "hotfix-security", "smart_nano_enabled": True}
    f = by_id(run_audit(snap))["auto_update"]
    assert f.status == "ok" and "recommandé" in f.detail


def test_http_group_only_reported_when_a_person_is_inside():
    from relaxnas.audit import check_system_groups

    snap = {"users": {"users": [{"name": "Alice"}, {"name": "Bob"}]},
            "group_members": {"http": [], "users": ["Alice", "Bob"]}}
    assert check_system_groups(snap) == []
    assert check_system_groups({"users": snap["users"]}) == []  # membres non lus : rien
    snap["group_members"]["http"] = ["Bob", "http"]  # « http » n'est pas une personne
    (finding,) = check_system_groups(snap)
    assert finding.status == "warn" and "Bob" in finding.detail and "http :" in finding.detail
