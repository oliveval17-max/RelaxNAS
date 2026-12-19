"""Accords en nombre : jamais de « (s) » à l'écran."""

from relaxnas.textes import accord, nb, resume_bilan, resume_changements


def test_nb():
    assert nb(0, "disque") == "0 disque"
    assert nb(1, "disque") == "1 disque"
    assert nb(4, "disque") == "4 disques"
    assert nb(2, "information") == "2 informations"


def test_accord():
    assert accord(1, "actif", "actifs") == "actif"
    assert accord(3, "actif", "actifs") == "actifs"


def test_resume_bilan_reassures_when_nothing_risky():
    text = resume_bilan({"risk": 0, "warn": 2, "ok": 15})
    assert text == "Aucun point risqué · 2 points à améliorer · 15 points conformes"
    assert resume_bilan({"risk": 1, "warn": 0, "ok": 1}) == "1 point risqué · rien à améliorer · 1 point conforme"
    assert "(s)" not in resume_bilan({"risk": 2, "warn": 3, "ok": 4, "info": 1, "unknown": 0}, complet=True)


def test_resume_changements():
    assert resume_changements({"ajout": 0, "retrait": 0, "modification": 0}) == "Aucun changement"
    assert resume_changements({"ajout": 1, "retrait": 0, "modification": 2}) == \
        "3 différences : 1 ajout, 0 retrait, 2 modifications"
