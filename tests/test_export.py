"""Tests de l'export JSON : nom de fichier et timezone."""

from datetime import datetime, timezone

from relaxnas.export import snapshot_filename


def test_snapshot_filename_uses_local_time():
    """snapshot_filename utilise l'heure locale (datetime naive), pas UTC.

    C'est voulu : le nom du fichier reflète l'heure locale de l'utilisateur,
    contrairement à meta.exported_at qui est en UTC.
    """
    # Un datetime naive (heure locale) doit être accepté tel quel.
    local = datetime(2026, 12, 19, 14, 30, 0)
    name = snapshot_filename("192.168.1.6", now=local)
    assert name == "relaxnas_snapshot_192.168.1.6_20261219_143000.json"

    # Un datetime UTC aware est aussi acceptable (converti implicitement).
    utc = datetime(2026, 12, 19, 14, 30, 0, tzinfo=timezone.utc)
    name = snapshot_filename("nas", now=utc)
    assert name == "relaxnas_snapshot_nas_20261219_143000.json"


def test_snapshot_filename_sanitizes_host():
    name = snapshot_filename("192.168.1.6:5001", now=datetime(2026, 1, 1))
    assert ":" not in name
    assert "/" not in name
    assert name.startswith("relaxnas_snapshot_192.168.1.6-5001_")
