"""Fichiers communs recopiés du socle : une heure de copie de nuit réservée, et la même version partout."""
from app import config, journal, maison


def test_heure_de_copie_reservee_dans_le_socle():
    assert config.APPLI in maison.HEURES_COPIE


def test_journal_et_maison_viennent_de_la_meme_version_du_socle():
    assert journal.VERSION_SOCLE == maison.VERSION_SOCLE
