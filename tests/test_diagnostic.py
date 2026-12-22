"""Diagnostic : lecture seule, réponses et erreurs enregistrées."""

import json

import pytest

from relaxnas.diagnostic import run
from relaxnas.dsm_client import ReadOnlyViolation, check_read_only
from tests.test_essai import Response


def test_only_read_methods_are_added():
    check_read_only("SYNO.Core.Upgrade.Server", "check")
    with pytest.raises(ReadOnlyViolation):
        check_read_only("SYNO.Core.Upgrade.Server", "start")
    with pytest.raises(ReadOnlyViolation):
        check_read_only("SYNO.Core.Share", "check")


def test_diagnostic_file(tmp_path):
    from relaxnas.dsm_client import DsmClient

    class Nas(DsmClient):
        def __init__(self):
            super().__init__("nas", verify=False)
            self.calls = []

        def _send(self, api, method, version, params, transport, path=None):
            self.calls.append((api, method, version))
            if api == "SYNO.API.Info":
                return Response({"success": True, "data": {
                    "SYNO.Core.Upgrade.Server": {"minVersion": 1, "maxVersion": 2, "path": "entry.cgi"},
                    "SYNO.Core.User.PasswordPolicy": {"minVersion": 1, "maxVersion": 1, "path": "entry.cgi"},
                    "SYNO.Core.Share": {"minVersion": 1, "maxVersion": 1, "path": "entry.cgi"},
                    "SYNO.DSM.Info": {"minVersion": 1, "maxVersion": 2, "path": "entry.cgi"}}})
            if (api, method) == ("SYNO.Core.Upgrade.Server", "check"):
                return Response({"success": True, "data": {"update": {"available": True}}})
            if api == "SYNO.DSM.Info":
                return Response({"success": True, "data": {"model": "DS411", "version_string": "DSM 6"}})
            return Response({"success": False, "error": {"code": 103}})

    nas = Nas()
    data = json.loads(run(nas, tmp_path).read_text(encoding="utf-8"))
    assert data["reponses"]["SYNO.Core.Upgrade.Server check v2"] == {"ok": {"update": {"available": True}}}
    assert "erreur" in data["reponses"]["SYNO.Core.User.PasswordPolicy get v1"]
    assert "SYNO.Core.Share" not in data["catalogue"]
    assert all(m in ("query", "get", "list", "check", "status", "getinfo") for _, m, _ in nas.calls)
