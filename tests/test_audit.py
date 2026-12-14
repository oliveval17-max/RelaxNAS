"""Bilan de sécurité : règles, lecture tolérante, absence de faux « conforme »."""

import json

from relaxnas.audit import count_by_status, find, format_report, run_audit

BASE = {
    "dsm_info": {"hostname": "nas-test", "version_string": "DSM 7.2"},
    "users": {"users": [
        {"name": "admin", "expired": "now"},
        {"name": "guest", "expired": "now"},
        {"name": "alice", "expired": "normal"},
    ]},
    "services": {"smb": {"enable_samba": True, "smb_min_protocol": 2}, "ftp": {"enable_ftp": False}},
    "terminal": {"enable_ssh": False, "enable_telnet": False},
    "autoblock": {"enable": True},
    "security": {
        "web": {"enable_https_redirect": True, "http_port": 5000, "https_port": 5001},
        "firewall": {"enable_firewall": True},
        "dos": {"enable_dos": True},
        "quickconnect": {"enabled": False},
        "upgrade": {"autoupdate_type": "hotfix"},
        "password_policy": {"strong_password_enable": True, "min_length": 10,
                            "mixed_case": True, "included_numeric_char": True},
        "otp_policy": {"otp_enforce_option": "admin"},
        "admin_members": {"users": [{"name": "admin"}, {"name": "alice"}]},
        "interfaces": [{"ip": "192.168.1.6", "use_dhcp": False}],
        "ntp": {"enable_ntp": True, "server": "pool.ntp.org"},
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
    assert "0 risqué(s)" in text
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
    "upgrade": {"auto_download": True, "upgrade_type": "hotfix"},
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
    assert f["auto_update"].status == "ok"           # correctifs importants automatiques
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
    snap["security"]["upgrade"] = {"upgrade_type": "none"}
    f = by_id(run_audit(snap))
    assert f["ntp"].status == "warn"
    assert f["auto_update"].status == "warn"
