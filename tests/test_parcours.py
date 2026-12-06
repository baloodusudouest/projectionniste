"""Parcours du dossier des films : exclusions (critère 5), signature (critère 6), reprise après arrêt (critère 7).
Des fichiers factices suffisent : le parcours ne lit jamais le contenu."""
from __future__ import annotations

import os

import pytest

from app import analyse, parcours
from app.base import Base


def poser(chemin, contenu=b"x"):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(contenu)
    return chemin


@pytest.fixture()
def racine(tmp_path):
    r = tmp_path / "films"
    r.mkdir()
    return r


@pytest.fixture()
def base(tmp_path):
    b = Base(tmp_path / "donnees" / "test.db")
    yield b
    b.fermer()


def test_exclusions(racine, base):
    poser(racine / "Film un (2030)" / "Film un (2030) WEBDL.mkv")
    poser(racine / "Film deux (2030)" / "Film deux (2030) WEBDL - DV corrige.mkv")        # copie corrigée de la sonde
    poser(racine / "Film deux (2030)" / "Film deux (2030) WEBDL.mkv")
    poser(racine / "#recycle" / "Film perdu (2030)" / "Film perdu (2030).mkv")
    poser(racine / "@eaDir" / "Film un (2030)" / "SYNOINDEX_MEDIA_INFO.mkv")
    poser(racine / ".cache" / "Film caché (2030)" / "Film caché (2030).mkv")
    poser(racine / "Film un (2030)" / "Film un (2030).srt")
    poser(racine / "Film un (2030)" / ".Film un.mkv")
    poser(racine / "Film trois (2030)" / "sous-dossier" / "Film trois (2030).MKV")        # profondeur et casse
    vus, erreurs = parcours.lister(racine)
    noms = sorted(os.path.basename(c) for c in vus)
    assert noms == ["Film deux (2030) WEBDL.mkv", "Film trois (2030).MKV", "Film un (2030) WEBDL.mkv"]
    assert erreurs == 0
    assert {t for _, _, t in vus.values()} == {"Film deux (2030)", "sous-dossier", "Film un (2030)"}


def test_titre_a_la_racine_prend_le_nom_du_fichier(racine, base):
    poser(racine / "Film posé là (2030).mkv")
    (_, _, titre), = parcours.lister(racine)[0].values()
    assert titre == "Film posé là (2030)"


def test_signature_fichier_inchange_non_relu_modifie_relu_disparu_retire(racine, base):
    a = poser(racine / "A (2030)" / "A.mkv", b"aaaa")
    b = poser(racine / "B (2030)" / "B.mkv", b"bbbb")
    assert parcours.parcourir(base, racine) == {"vus": 2, "nouveaux": 2, "modifies": 0, "retires": 0, "relances": 0, "incomplet": False}
    # les deux sont analysés
    for _ in range(2):
        ligne = base.prendre_suivant()
        assert base.enregistrer_resultat(ligne["id"], ligne["taille"], ligne["mtime_ns"], {"etat": "correct", "raisons": ["ok"]})
    assert base.prendre_suivant() is None
    # deuxième parcours, rien n'a bougé : personne n'est remis en file
    assert parcours.parcourir(base, racine)["nouveaux"] == 0
    assert parcours.parcourir(base, racine)["modifies"] == 0
    assert base.compteurs()["correct"] == 2 and base.compteurs()["en_attente"] == 0
    # B change (taille) : relu ; A garde son résultat
    b.write_bytes(b"bbbbbb")
    assert parcours.parcourir(base, racine)["modifies"] == 1
    assert base.compteurs()["correct"] == 1 and base.compteurs()["en_attente"] == 1
    # même taille mais date différente : relu aussi
    ligne = base.prendre_suivant()
    base.enregistrer_resultat(ligne["id"], ligne["taille"], ligne["mtime_ns"], {"etat": "correct", "raisons": []})
    st = a.stat()
    os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert parcours.parcourir(base, racine)["modifies"] == 1
    # A disparaît : retiré
    a.unlink()
    assert parcours.parcourir(base, racine)["retires"] == 1
    assert base.compteurs_total() == 1


def test_resultat_perime_jete_si_le_fichier_a_change_pendant_l_analyse(racine, base):
    f = poser(racine / "A (2030)" / "A.mkv", b"aaaa")
    parcours.parcourir(base, racine)
    ligne = base.prendre_suivant()                      # analyse commencée sur l'ancien contenu
    f.write_bytes(b"aaaaaaaa")
    parcours.parcourir(base, racine)                    # le parcours voit la modification et remet en file
    assert not base.enregistrer_resultat(ligne["id"], ligne["taille"], ligne["mtime_ns"], {"etat": "correct", "raisons": []})
    assert base.compteurs()["en_attente"] == 1 and base.compteurs()["correct"] == 0


def test_echecs_relances_seulement_sur_demande(racine, base):
    poser(racine / "A (2030)" / "A.mkv")
    parcours.parcourir(base, racine)
    ligne = base.prendre_suivant()
    base.enregistrer_resultat(ligne["id"], ligne["taille"], ligne["mtime_ns"], {"etat": "echec", "raisons": ["panne"]})
    assert parcours.parcourir(base, racine)["relances"] == 0 and base.compteurs()["echec"] == 1
    assert parcours.parcourir(base, racine, relancer_echecs=True)["relances"] == 1
    assert base.compteurs()["en_attente"] == 1


def test_dossier_vide_ou_illisible_n_efface_rien(racine, base, tmp_path):
    poser(racine / "A (2030)" / "A.mkv")
    parcours.parcourir(base, racine)
    (racine / "A (2030)" / "A.mkv").unlink()                                 # volume non monté : dossier vide
    with pytest.raises(parcours.ErreurParcours, match="volume non monté"):
        parcours.parcourir(base, racine)
    assert base.compteurs_total() == 1
    with pytest.raises(parcours.ErreurParcours, match="pas lisible"):
        parcours.parcourir(base, tmp_path / "absent")
    with pytest.raises(parcours.ErreurParcours, match="FILMS_ROOT"):
        parcours.parcourir(base, None)
    assert base.compteurs_total() == 1


def test_sous_dossier_illisible_ne_fait_rien_disparaitre(racine, base):
    poser(racine / "A (2030)" / "A.mkv")
    poser(racine / "B (2030)" / "B.mkv")
    parcours.parcourir(base, racine)
    if os.geteuid() == 0:
        pytest.skip("root lit tout : sous-dossier illisible impossible à fabriquer")
    (racine / "B (2030)").chmod(0)
    try:
        compte = parcours.parcourir(base, racine)
    finally:
        (racine / "B (2030)").chmod(0o755)
    assert compte["incomplet"] is True and compte["retires"] == 0 and base.compteurs_total() == 2


def test_remise_en_file_d_une_analyse_interrompue(racine, tmp_path):
    """Critère 7 : arrêt en pleine analyse, le film revient en file au redémarrage."""
    chemin = tmp_path / "donnees" / "projectionniste.db"
    b = Base(chemin)
    poser(racine / "A (2030)" / "A.mkv")
    parcours.parcourir(b, racine)
    assert b.prendre_suivant()["chemin"].endswith("A.mkv")
    assert b.compteurs()["en_cours"] == 1                                  # l'appli s'arrête ici
    b.fermer()
    b = Base(chemin)                                                       # redémarrage
    assert b.remettre_en_file() == 1
    assert b.compteurs()["en_attente"] == 1 and b.compteurs()["en_cours"] == 0
    b.fermer()


def test_travail_purge_au_demarrage(tmp_path):
    travail = tmp_path / analyse.DOSSIER_TRAVAIL / "film-abandonne"
    travail.mkdir(parents=True)
    (travail / "rpu.bin").write_bytes(b"x")
    analyse.purger_travail(tmp_path)
    assert not (tmp_path / analyse.DOSSIER_TRAVAIL).exists()
    analyse.purger_travail(tmp_path)                                       # rien à purger : sans erreur


def test_recherche_et_filtre_sans_caractere_special(racine, base):
    poser(racine / "Cent % vrai (2030)" / "a.mkv")
    poser(racine / "Autre (2030)" / "b.mkv")
    parcours.parcourir(base, racine)
    assert base.films(recherche="100")[1] == 0
    assert base.films(recherche="% vrai")[1] == 1
    assert base.films(recherche="_")[1] == 0
    assert base.films(etat="echec,en_attente")[1] == 2
    assert base.films(etat="nimporte")[1] == 2                              # état inconnu ignoré
