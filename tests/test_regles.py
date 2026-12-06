"""Règles de décision (pures) : dossier § 3 et critères de fin 1 à 4, avec les cas réels vus par la sonde
(valeurs seulement : aucun titre de film)."""
import pytest

from app import regles


def presets(*couples):
    return [{"id": i, "left": g, "right": d, "top": h, "bottom": b} for i, (h, b, g, d) in enumerate(couples)]


def haut_bas(*couples):
    return presets(*[(h, b, 0, 0) for h, b in couples])


@pytest.mark.parametrize("larg,haut,attendu", [(3840, 2160, False), (1920, 1080, False), (3840, 1600, True), (3840, 1608, True),
                                               (3840, 2150, False), (640, 268, True), (640, 360, False), (0, 0, False)])
def test_recadre_a_un_pour_cent_pres(larg, haut, attendu):
    assert regles.est_recadre(larg, haut) is attendu


def test_cas_reel_recadre_deux_presets():
    """3840×1600, presets 37/37 puis 0/0 : à corriger, raison « recadré »."""
    etat, raisons = regles.decider(3840, 1600, haut_bas((37, 37), (0, 0)))
    assert etat == "a_corriger" and len(raisons) == 1 and raisons[0].startswith("Recadré")


def test_cas_reel_format_variable_asymetrique():
    """3840×2160, un preset unique haut 0 / bas 276 : à corriger, raison « asymétrique »."""
    etat, raisons = regles.decider(3840, 2160, haut_bas((0, 276)))
    assert etat == "a_corriger" and len(raisons) == 1 and "asymétrique" in raisons[0]


def test_plein_cadre_symetrique_a_verifier():
    etat, raisons = regles.decider(3840, 2160, haut_bas((276, 276)))
    assert etat == "a_verifier" and "Plein cadre" in raisons[0]


def test_tout_a_zero_est_correct_recadre_ou_non():
    assert regles.decider(3840, 2160, haut_bas((0, 0)))[0] == "correct"
    assert regles.decider(3840, 1600, haut_bas((0, 0), (0, 0)))[0] == "correct"
    assert regles.decider(3840, 1600, [])[0] == "correct"                  # aucun preset : rien d'à corriger


def test_gauche_droite_asymetrique_compte():
    assert regles.decider(3840, 2160, presets((0, 0, 0, 12)))[0] == "a_corriger"
    assert regles.decider(3840, 2160, presets((0, 0, 8, 8)))[0] == "a_verifier"


def test_recadre_et_asymetrique_donne_les_deux_raisons():
    etat, raisons = regles.decider(3840, 1600, haut_bas((0, 20)))
    assert etat == "a_corriger" and len(raisons) == 2


def test_lecture_de_l_export_dovi_tool():
    export = {"active_area": {"crop": True, "presets": [{"id": 0, "left": 0, "right": 0, "top": 37, "bottom": 37},
                                                         {"id": 1, "left": 0, "right": 0, "top": 0, "bottom": 0}],
                              "edits": {"12-23": 1, "0-11": 0}}}
    assert regles.compter_images(export) == 24
    plages = regles.resumer_plages(export)
    assert [(p["haut"], p["bas"], p["images"]) for p in plages] == [(37, 37, 12), (0, 0, 12)]
    assert regles.libelle_plage(plages[0]) == "37/37"
    assert regles.libelle_plage({"haut": 0, "bas": 0, "gauche": 0, "droite": 8}) == "0/0 (g/d 0/8)"
    assert regles.compter_images({}) is None and regles.compter_images({"active_area": {"edits": {}}}) is None
    assert regles.lire_plages({"active_area": {"edits": {"5": 0, "x": 1}}}) == [(5, 5, 0)]
