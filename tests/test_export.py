"""Tests de l'export JSON : nom de fichier et timezone."""

from datetime import datetime

from relaxnas.export import snapshot_filename


def test_snapshot_filename_uses_local_time(monkeypatch):
    """Sans heure fournie, le nom du fichier porte l'heure de l'ordinateur, pas l'heure UTC
    (contrairement à meta.exported_at)."""

    class Horloge(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 19, 14, 30) if tz is None else cls(2026, 12, 19, 13, 30, tzinfo=tz)

    monkeypatch.setattr("relaxnas.export.datetime", Horloge)
    assert snapshot_filename("192.168.1.6") == "relaxnas_snapshot_192.168.1.6_20261219_143000.json"


def test_snapshot_filename_sanitizes_host():
    name = snapshot_filename("192.168.1.6:5001", now=datetime(2026, 1, 1))
    assert ":" not in name
    assert "/" not in name
    assert name.startswith("relaxnas_snapshot_192.168.1.6-5001_")
