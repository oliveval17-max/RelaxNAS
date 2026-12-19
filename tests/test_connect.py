"""Assistant de connexion : détection du port, certificat, limite des essais."""

import pytest

from relaxnas.connect import LoginGuard, candidates, find_nas
from relaxnas.dsm_client import DsmError


class FakeClient:
    """Simule un NAS qui ne répond que sur certaines combinaisons protocole/port."""

    behaviour: dict = {}
    created: list = []

    def __init__(self, host, port, scheme, verify, timeout):
        self.host, self.port, self.scheme, self.verify, self.timeout = host, port, scheme, verify, timeout
        FakeClient.created.append((scheme, port))

    def api_info(self, names):
        outcome = FakeClient.behaviour.get((self.scheme, self.port), "unreachable")
        if outcome == "ok":
            return {"SYNO.API.Auth": {}}
        raise DsmError("erreur simulée", kind=outcome)


@pytest.fixture
def nas(monkeypatch):
    FakeClient.created = []
    monkeypatch.setattr("relaxnas.connect.DsmClient", FakeClient)
    return FakeClient


def test_candidates():
    assert candidates(None, None) == [("https", 5001), ("http", 5000)]
    assert candidates(8443, "https") == [("https", 8443)]
    assert candidates(8080, None) == [("https", 8080), ("http", 8080)]


def test_https_found_first(nas):
    nas.behaviour = {("https", 5001): "ok", ("http", 5000): "ok"}
    found = find_nas("nas")
    assert (found.scheme, found.port) == ("https", 5001)
    assert found.note == ""
    assert found.client.timeout == 20


def test_falls_back_to_http_with_note(nas):
    nas.behaviour = {("http", 5000): "ok"}
    found = find_nas("nas")
    assert (found.scheme, found.port) == ("http", 5000)
    assert "HTTP" in found.note


def test_never_downgrades_on_certificate_error(nas):
    nas.behaviour = {("https", 5001): "ssl", ("http", 5000): "ok"}
    with pytest.raises(DsmError) as err:
        find_nas("nas")
    assert err.value.kind == "ssl"
    assert "Accepter le certificat du NAS" in str(err.value)
    assert ("http", 5000) not in nas.created


def test_nothing_found(nas):
    nas.behaviour = {}
    with pytest.raises(DsmError, match="Aucun NAS trouvé"):
        find_nas("nas")


def test_not_a_synology(nas):
    nas.behaviour = {("https", 5001): "not_dsm", ("http", 5000): "not_dsm"}
    with pytest.raises(DsmError, match="pas un NAS Synology"):
        find_nas("nas")


def test_login_guard_two_attempts():
    guard = LoginGuard()
    wrong = DsmError("x", code=400)
    assert guard.remaining("NAS", "Bob") == 2
    guard.record("nas", "bob", wrong)
    assert not guard.blocked("nas", "bob")
    assert "1 essai" in guard.message("nas", "bob")
    guard.record("NAS ", "BOB", wrong)
    assert guard.blocked("nas", "bob")
    assert "s'arrête" in guard.message("nas", "bob")
    # un autre compte n'est pas concerné
    assert not guard.blocked("nas", "alice")


def test_login_guard_ignores_other_errors_and_resets():
    guard = LoginGuard()
    guard.record("nas", "bob", DsmError("2FA", code=403))
    assert guard.remaining("nas", "bob") == 2
    guard.record("nas", "bob", DsmError("x", code=400))
    guard.success("nas", "bob")
    assert guard.remaining("nas", "bob") == 2


def test_cli_stops_after_two_wrong_passwords(tmp_path, monkeypatch, capsys):
    from relaxnas.cli import parse_args, run

    class Client:
        def __init__(self, **kw):
            self.logins = 0

        def api_info(self, names):
            return {}

        def login(self, account, password, otp_code=None):
            raise DsmError("Compte inexistant ou mot de passe incorrect", code=400)

    monkeypatch.setattr("relaxnas.connect.DsmClient", lambda **kw: Client(**kw))
    asked = []
    monkeypatch.setattr("getpass.getpass", lambda *a: asked.append(1) or "faux")
    monkeypatch.chdir(tmp_path)
    code = run(parse_args(["nas", "--user", "bob"]))
    assert code == 2
    assert len(asked) == 2
    out = capsys.readouterr()
    assert "Il te reste 1 essai" in out.out
    assert "s'arrête" in out.err
