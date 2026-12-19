"""Assistant de connexion : détection du port, certificat, limite des essais."""

import socket
import threading

import pytest

from relaxnas.connect import Address, LoginGuard, candidates, find_nas, parse_address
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


@pytest.mark.parametrize("text, expected", [
    ("192.168.1.6", Address("192.168.1.6")),
    ("  192.168.1.6  ", Address("192.168.1.6")),
    ("192.168.1.6:5001", Address("192.168.1.6", 5001)),
    ("192.168.1.6:", Address("192.168.1.6")),
    ("192.168.1.6/", Address("192.168.1.6")),
    ("https://192.168.1.6:5001/#/signin", Address("192.168.1.6", 5001, "https")),
    ("HTTPS://nas.local", Address("nas.local", None, "https")),
    ("http://192.168.1.6:5000", Address("192.168.1.6", 5000)),  # HTTPS reste essayé d'abord
    ("mon-nas", Address("mon-nas")),
    ("fe80::1", Address("[fe80::1]")),
    ("[fe80::1]:5001", Address("[fe80::1]", 5001)),
])
def test_parse_address(text, expected):
    assert parse_address(text) == expected


@pytest.mark.parametrize("text", [
    "", "   ", "https://", "ftp://nas", "192.168.1", "192.168.1.600", "192,168,1,6", "a..b",
    "mon nas", "nas:abc", "nas:0", "nas:70000", "1:2:3", "moi@nas",
])
def test_parse_address_explains_mistakes(text):
    with pytest.raises(DsmError, match="Exemple d'adresse") as err:
        parse_address(text)
    assert err.value.kind == "address"


def test_parse_address_with_other_fields():
    assert parse_address("nas:5001", port=5001).port == 5001
    with pytest.raises(DsmError, match="Deux ports différents"):
        parse_address("nas:5001", port=5000)
    # « https:// » tapé dans l'adresse n'est jamais affaibli par une option
    assert parse_address("https://nas", scheme="http").scheme == "https"
    assert parse_address("nas", scheme="http").scheme == "http"


def test_http_port_in_address_is_reported_as_unencrypted(nas):
    nas.behaviour = {("https", 5000): "not_tls", ("http", 5000): "ok"}
    found = find_nas("nas", port=5000)
    assert found.scheme == "http"
    assert "sans chiffrement" in found.note


def test_https_on_plain_port_is_not_a_certificate_problem():
    """Vrai échange réseau local : un port HTTP interrogé en HTTPS donne « not_tls »."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        def answer():
            conn, _ = server.accept()
            with conn:
                conn.recv(4096)
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        with pytest.raises(DsmError, match="pas en connexion sécurisée") as err:
            find_nas("127.0.0.1", port=server.getsockname()[1], scheme="https")
        thread.join(5)
    assert err.value.kind == "not_tls"


def test_cli_explains_bad_address(capsys):
    from relaxnas.cli import parse_args, run

    assert run(parse_args(["192.168.1.600"])) == 2
    assert "quatre nombres" in capsys.readouterr().err
