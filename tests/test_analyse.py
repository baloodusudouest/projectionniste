"""Analyse de vrais petits fichiers Dolby Vision fabriqués (ffmpeg, dovi_tool, mkvmerge) : critères de fin 1 à 4.

Sautés proprement si un outil manque en local ; la CI les installe (voir .github/workflows/tests.yml) et les exécute.
"""
from __future__ import annotations

import json
import os
import shutil
import sys

import pytest

from app import analyse, outils
from tests.fabrique import IMAGES, Fabrique, outils_presents

pytestmark = pytest.mark.skipif(not outils_presents(), reason="dovi_tool, ffmpeg, ffprobe ou mkvmerge absents")

# nom du film -> (largeur, hauteur, paramètres de Fabrique.film, état attendu, mot attendu dans la raison)
CAS = {
    "Film recadré (2030)": (640, 268, {"l5": [(37, 37), (0, 0)]}, "a_corriger", "Recadré"),                 # critère 1
    "Film à format variable (2030)": (640, 360, {"l5": [(0, 46)]}, "a_corriger", "asymétrique"),            # critère 2
    # 0.2.0 : la mesure des bandes tranche « à vérifier » (avenant § B.7, critère de fin 2)
    "Film plein cadre à bandes (2030)": (640, 360, {"l5": [(46, 46)], "bandes": (46, 46, 24)}, "correct", "conformes"),
    "Film zone fixe et format variable (2030)": (640, 360, {"l5": [(46, 46)], "bandes": (46, 46, 12)}, "a_corriger",
                                                 "Bandes mesurées"),
    "Film plein cadre sans vraies bandes (2030)": (640, 360, {"l5": [(46, 46)]}, "a_corriger", "Bandes mesurées"),
    "Film un pixel d'écart (2030)": (640, 360, {"l5": [(45, 46)], "bandes": (46, 46, 24)}, "correct", "conformes"),
    "Film recadré un pixel (2030)": (640, 268, {"l5": [(0, 1)]}, "correct", "2 px au plus"),               # tolérance
    "Film propre (2030)": (640, 360, {"l5": [(0, 0)]}, "correct", "à zéro"),                               # critère 4
    "Film recadré propre (2030)": (640, 268, {"l5": [(0, 0)]}, "correct", "à zéro"),
    "Film sans DV (2030)": (640, 360, {"dv": False}, "sans_dv", "Pas de configuration"),                   # critère 4
    "Film ancien codec (2030)": (640, 360, {"codec": "mpeg4"}, "sans_dv", "Pas de configuration"),          # 0.2.0 : sans DV
    "Film profil 5 (2030)": (640, 360, {"l5": [(0, 0)], "profil": "5"}, "non_pris_en_charge", "profil 5"),
    "Film profil 8-4 (2030)": (640, 360, {"l5": [(0, 0)], "profil": "8.4"}, "a_verifier", "8.4"),
}


@pytest.fixture(scope="module")
def bibliotheque(tmp_path_factory):
    fab = Fabrique(tmp_path_factory.mktemp("fabrique"))
    racine = tmp_path_factory.mktemp("films")
    films = {}
    for nom, (larg, haut, params, *_reste) in CAS.items():
        films[nom] = fab.film(racine / nom / f"{nom} WEBDL.mkv", larg, haut, **params)
    return films


@pytest.fixture()
def donnees(tmp_path):
    return tmp_path / "donnees"


@pytest.fixture(autouse=True)
def mesure_courte(monkeypatch):
    """Films fabriqués de 24 images : une image par instant mesuré (sur un vrai film, 12 images ≈ une demi-seconde)."""
    monkeypatch.setattr(outils, "IMAGES_MESURE", 1)


@pytest.mark.parametrize("nom", CAS)
def test_etat_de_chaque_film_fabrique(bibliotheque, donnees, nom):
    larg, haut, _params, etat, mot = CAS[nom]
    r = analyse.analyser(bibliotheque[nom], donnees)
    assert r["etat"] == etat, r["raisons"]
    assert mot in " ".join(r["raisons"])
    assert (r["largeur"], r["hauteur"]) == (larg, haut)
    assert r["duree_s"] >= 0
    # rien ne reste dans le dossier de travail après le film
    travail = donnees / analyse.DOSSIER_TRAVAIL
    assert not travail.exists() or list(travail.iterdir()) == []


def test_dv_81_garde_profil_images_et_plages_brutes(bibliotheque, donnees):
    r = analyse.analyser(bibliotheque["Film recadré (2030)"], donnees)
    assert (r["profil"], r["compat"], r["images"]) == (8, 1, IMAGES)
    presets = r["plages_l5"]["active_area"]["presets"]
    assert sorted((p["top"], p["bottom"]) for p in presets) == [(0, 0), (37, 37)]
    assert r["plages_l5"]["active_area"]["edits"]                      # plages brutes gardées pour toute règle future
    json.dumps(r["plages_l5"])                                          # et enregistrables en base


def test_pre_filtre_ne_lit_pas_le_film_en_entier(bibliotheque, donnees, monkeypatch):
    """Sans DV, non HEVC ou profil autre que 8.1 : dovi_tool n'est jamais lancé."""
    def interdit(*a, **k):
        raise AssertionError("dovi_tool lancé alors que le pré-filtre suffit")
    monkeypatch.setattr(analyse, "extraire_l5", interdit)
    for nom in ("Film sans DV (2030)", "Film ancien codec (2030)", "Film profil 5 (2030)", "Film profil 8-4 (2030)"):
        assert analyse.analyser(bibliotheque[nom], donnees)["etat"] != "echec"


@pytest.mark.parametrize("dv,etat", [({"profil": 7, "compat": 6, "el": True}, "non_pris_en_charge"),
                                      ({"profil": 10, "compat": 1, "el": False}, "non_pris_en_charge"),
                                      ({"profil": 8, "compat": 1, "el": True}, "non_pris_en_charge"),
                                      ({"profil": 8, "compat": 2, "el": False}, "a_verifier"),
                                      ({"profil": 8, "compat": None, "el": False}, "a_verifier")])
def test_profils_7_10_el_et_8_autre_que_81(monkeypatch, donnees, tmp_path, dv, etat):
    monkeypatch.setattr(analyse, "sonder_video", lambda f: {"codec": "hevc", "largeur": 3840, "hauteur": 2160, "dv": dv})
    monkeypatch.setattr(analyse, "extraire_l5", lambda *a: (_ for _ in ()).throw(AssertionError("RPU lue")))
    assert analyse.analyser(tmp_path / "x.mkv", donnees)["etat"] == etat


def test_outil_qui_echoue_donne_echec_avec_message_masque(donnees, tmp_path):
    faux = tmp_path / "Dossier secret" / "pas un film.mkv"
    faux.parent.mkdir()
    faux.write_bytes(b"ceci n'est pas du matroska")
    r = analyse.analyser(faux, donnees)
    assert r["etat"] == "echec" and r["raisons"]
    texte = " ".join(r["raisons"])
    assert "Dossier secret" not in texte and str(tmp_path) not in texte and len(texte) <= 200


def test_film_disparu_donne_echec(donnees, tmp_path):
    assert analyse.analyser(tmp_path / "disparu.mkv", donnees)["etat"] == "echec"


def test_outil_absent_donne_echec_lisible(bibliotheque, donnees, monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    r = analyse.analyser(bibliotheque["Film propre (2030)"], donnees)
    assert r["etat"] == "echec" and "introuvable" in r["raisons"][0]


def test_travail_hors_du_dossier_du_film(bibliotheque, donnees, monkeypatch):
    """dovi_tool n'écrit que dans le dossier de travail des données, jamais à côté du film."""
    vus = []
    reel = outils.lancer

    def espion(commande, **kw):
        if "dovi_tool" in commande[0] and "-o" in commande:
            vus.append(commande[commande.index("-o") + 1])
        return reel(commande, **kw)

    monkeypatch.setattr(outils, "lancer", espion)
    film = bibliotheque["Film propre (2030)"]
    analyse.analyser(film, donnees)
    assert vus and all(str(donnees) in v and str(film.parent) not in v for v in vus)


def test_priorite_basse_nice_19():
    """Le sous-processus tourne à la priorité processeur la plus basse (os.nice(19))."""
    sortie = outils.lancer([sys.executable, "-c", "import os; print(os.nice(0))"], delai=30)
    assert sortie.strip() == "19"


def test_ionice_facultatif(monkeypatch):
    """Sans ionice utilisable, la commande se lance quand même."""
    monkeypatch.setattr(outils, "ionice_utilisable", lambda: False)
    assert outils.commande_basse_priorite(["echo", "a"])[0] == sys.executable
    assert outils.lancer(["echo", "bonjour"]).strip() == "bonjour"
    monkeypatch.setattr(outils, "ionice_utilisable", lambda: shutil.which("ionice") is not None)
    assert outils.lancer(["echo", "encore"]).strip() == "encore"


def test_versions_des_outils():
    v = outils.versions()
    assert set(v) == {"dovi_tool", "mkvmerge", "ffprobe"}
    assert all(v.values()), v
    assert v["mkvmerge"].startswith("v") and v["dovi_tool"][0].isdigit()


def test_versions_outil_absent(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    assert outils.versions() == {"dovi_tool": None, "mkvmerge": None, "ffprobe": None}


def test_fichiers_de_travail_effaces_meme_en_cas_d_echec(bibliotheque, donnees, monkeypatch):
    def casse(film, travail):
        (travail / "rpu.bin").write_bytes(b"x")
        raise outils.ErreurOutil("dovi_tool a échoué")
    monkeypatch.setattr(analyse, "extraire_l5", casse)
    assert analyse.analyser(bibliotheque["Film propre (2030)"], donnees)["etat"] == "echec"
    travail = donnees / analyse.DOSSIER_TRAVAIL
    assert list(travail.iterdir()) == []
    assert os.path.isdir(travail)
