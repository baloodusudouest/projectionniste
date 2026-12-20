"""0.7.0 : fonctions pures de la fiche d'un film (titre affiché, consigne, échec lisible, gestes). Films inventés."""
from __future__ import annotations

import pytest

from app import fiche


@pytest.mark.parametrize("brut,titre,annee,imdb", [
    ("Le Film (2019) (tt1234567)", "Le Film", 2019, "tt1234567"),
    ("Le Film (2019) {imdb-tt1234567}", "Le Film", 2019, "tt1234567"),
    ("Le Film (2019) [tt1234567]", "Le Film", 2019, "tt1234567"),
    ("Le Film (2019) [imdbid-tt1234567]", "Le Film", 2019, "tt1234567"),
    ("Le Film (2019) {tmdb-4242} {imdb-tt7654321}", "Le Film", 2019, "tt7654321"),
    ("Le Film (2019)", "Le Film", 2019, None),
    ("Le Film (tt1234567)", "Le Film", None, "tt1234567"),
    ("Le Film", "Le Film", None, None),
    ("Le Film (Director's Cut) (2019) (tt1234567)", "Le Film (Director's Cut)", 2019, "tt1234567"),
    ("2001 : Un film inventé (1968)", "2001 : Un film inventé", 1968, None),
    ("  Le   Film  (2019)  ", "Le Film", 2019, None),
    ("", "", None, None),
])
def test_titre_affiche(brut, titre, annee, imdb):
    assert fiche.titre_affiche(brut) == {"titre": titre, "annee": annee, "imdb": imdb}


def test_libelle_titre_sans_identifiant_ni_fichier():
    assert fiche.libelle_titre("Le Film (2019) (tt1234567)") == "Le Film (2019)"
    assert fiche.libelle_titre("Le Film") == "Le Film"
    assert "tt" not in fiche.libelle_titre("Le Film (2019) {imdb-tt1234567}")


def test_consigne_a_verifier_selon_la_cause():
    base = fiche.CONSIGNE_BASE
    assert base.startswith("Lance le film au Valerion en Dolby Vision") and "compare en HDR10." in base
    c = fiche.consigne_a_verifier({"raisons": ["Dolby Vision profil 8.6 : seul le 8.1 est analysé."], "profil": 8, "compat": 6})
    assert c == base + " Profil Dolby Vision 8.6 : l'appli ne mesure que le 8.1."
    c = fiche.consigne_a_verifier({"raisons": ["Plein cadre (3840×2160) avec ...", "Mesure des bandes impossible (2 mesure(s)) : x."],
                                   "profil": 8, "compat": 1})
    assert c.endswith("La mesure des bandes n'a pas pu trancher.")
    c = fiche.consigne_a_verifier({"raisons": ["ffprobe n'a pas pu lire le fichier (mkvmerge si) : inconnu."], "profil": None, "compat": None})
    assert "ffprobe n'a pas pu" in c
    assert fiche.consigne_a_verifier({"raisons": [], "profil": 8, "compat": 1}) == base      # cause inconnue : consigne seule
    assert "vous" not in base.lower()                                                         # tutoiement


@pytest.mark.parametrize("raison,cause", [
    ("ErreurOutil: dovi_tool n'a pas fini en 30 min : arrêté.", "delai"),
    ("Fichier illisible ou mal formé : à retélécharger. (dovi_tool : Error: Invalid PPS index)", "illisible"),
    ("ErreurOutil: ffprobe a échoué (code 1) : moov atom not found", "illisible"),
    ("ErreurOutil: mkvmerge a échoué (code 2) : rien", "illisible"),
    ("ErreurOutil: mkvmerge ne reconnaît pas le fichier.", "illisible"),
    ("ErreurOutil: Aucune piste vidéo dans le fichier.", "illisible"),
    ("ErreurOutil: dovi_tool est introuvable dans l'image.", "autre"),
    ("OSError: [Errno 5] Input/output error", "autre"),
    ("", "autre"),
])
def test_cause_echec(raison, cause):
    assert fiche.cause_echec(raison) == cause


def test_phrase_echec_traduit_les_cas_connus_et_garde_le_brut():
    brut = "Fichier illisible ou mal formé : à retélécharger. (dovi_tool : Error: Invalid PPS index)"
    p = fiche.phrase_echec(brut)
    assert p == {"phrase": "dovi_tool n'a pas pu lire le flux vidéo (fichier probablement abîmé).", "detail": brut}
    # forme courte de la spécification
    assert fiche.phrase_echec("ErreurOutil: dovi_tool : Error: Invalid PPS index")["phrase"] == \
        "dovi_tool n'a pas pu lire le flux vidéo (fichier probablement abîmé)."
    p = fiche.phrase_echec("ErreurOutil: dovi_tool n'a pas fini en 30 min : arrêté.")
    assert p["phrase"] == "dovi_tool n'a pas fini de lire le film en 30 min : l'analyse a été arrêtée."
    assert p["detail"].startswith("ErreurOutil:")                   # le texte brut reste, replié à l'écran
    assert "ErreurOutil" not in p["phrase"]
    assert fiche.phrase_echec("ErreurOutil: ffprobe a échoué (code 1) : moov atom not found")["phrase"] == \
        "ffprobe n'arrive pas à lire le fichier (probablement abîmé)."
    assert fiche.phrase_echec("ErreurOutil: dovi_tool est introuvable dans l'image.")["phrase"] == \
        "L'outil dovi_tool manque dans l'image de l'appli."
    assert fiche.phrase_echec("ErreurOutil: dovi_tool a échoué (code 3) : autre chose")["phrase"] == "dovi_tool a échoué (code 3)."
    inconnu = fiche.phrase_echec("OSError: Input/output error")
    assert inconnu["phrase"] == "Input/output error." and inconnu["detail"] == "OSError: Input/output error"
    assert fiche.phrase_echec("")["phrase"].startswith("L'analyse a échoué")


def noms(gestes):
    return [g["id"] for g in gestes]


def test_ordre_des_gestes_selon_la_cause():
    delai = fiche.gestes_du_film("echec", ["ErreurOutil: dovi_tool n'a pas fini en 30 min : arrêté."], None, False)
    assert noms(delai) == ["relancer_plus", "relancer", "retelecharger", "ignorer"]
    abime = fiche.gestes_du_film("echec", ["Fichier illisible ou mal formé : à retélécharger. (dovi_tool : Invalid PPS index)"], None, False)
    assert noms(abime) == ["retelecharger", "relancer", "ignorer"]
    autre = fiche.gestes_du_film("echec", ["OSError: Input/output error"], None, False)
    assert noms(autre) == ["relancer", "relancer_plus", "retelecharger", "ignorer"]
    for g in (delai, abime, autre):
        assert g[-1]["id"] == "ignorer"                              # Ignorer toujours dernier
    assert [g["nom"] for g in delai] == ["Relancer avec plus de temps", "Relancer l'analyse", "Retélécharger (Radarr)", "Ignorer"]
    assert {g["id"]: g["ecrit"] for g in delai} == {"relancer_plus": False, "relancer": False, "retelecharger": True, "ignorer": False}


def test_gestes_a_verifier_et_ignore():
    assert noms(fiche.gestes_du_film("a_verifier", [], None, False)) == ["verdict_bon", "verdict_bande", "ignorer"]
    assert noms(fiche.gestes_du_film("a_verifier", [], "bande", False)) == ["verdict_bon", "ignorer"]
    assert noms(fiche.gestes_du_film("a_verifier", [], None, True)) == ["verdict_bon", "verdict_bande", "ne_plus_ignorer"]
    assert fiche.gestes_du_film("correct", [], None, False) == []
    assert fiche.gestes_du_film("a_corriger", [], None, False) == []
    assert {g["id"]: g["famille"] for g in fiche.gestes_du_film("a_verifier", [], None, False)}["verdict_bon"] == "valider"


def test_phrases_du_verdict_et_des_vus():
    assert fiche.phrase_verdict_bon("2026-12-20") == "Vérifié à l'image le 20 déc. 2026 : pas de bande."
    assert fiche.phrase_bande(8, 6) == "Bande visible au projecteur : profil non 8.1, pas corrigeable par l'appli."
    assert fiche.phrase_bande(8, 1) == "Bande visible au projecteur : l'appli n'a pas su la mesurer ; à regarder à la main."
    assert fiche.phrase_bande(None, None) == fiche.PHRASE_BANDE_INCONNUE and fiche.phrase_bande(5, None) == fiche.PHRASE_BANDE_INCONNUE
    assert fiche.sans_verdict(["Autre.", fiche.PHRASE_BANDE_PROFIL, fiche.PHRASE_BANDE_INCONNUE,
                               fiche.phrase_verdict_bon("2026-12-20")]) == ["Autre."]
    assert fiche.phrase_vus(3) == ("Films corrigés vérifiés au projecteur : 3 sur 10. "
                                   "À 10, la correction en continu (palier 3) pourra être essayée.")
    assert "peut maintenant être essayée" in fiche.phrase_vus(10)


def test_zones_l5_lisibles():
    export = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 37, "bottom": 37},
                                          {"id": 1, "left": 0, "right": 8, "top": 0, "bottom": 0}],
                              "edits": {"0-59": 0, "60-99": 1}}}
    z = fiche.zones_l5_resume(export)
    assert z[0] == {"haut": 37, "bas": 37, "gauche": 0, "droite": 0, "images": 60, "libelle": "Haut 37 px, bas 37 px"}
    assert z[1]["libelle"] == "Haut 0 px, bas 0 px, gauche 0 px, droite 8 px" and z[1]["images"] == 40
    assert fiche.zones_l5_resume(None) == [] and fiche.zones_l5_resume("pas du json") == []


def test_cause_delai_seulement_pour_dovi_tool():
    """« Relancer avec plus de temps » ne sert que si la lecture complète (dovi_tool) a été coupée."""
    assert fiche.cause_echec("ErreurOutil: dovi_tool n'a pas fini en 30 min : arrêté.") == "delai"
    assert fiche.cause_echec("ErreurOutil: ffprobe n'a pas fini en 5 min : arrêté.") == "autre"
    assert fiche.cause_echec("ErreurOutil: mkvmerge n'a pas fini en 5 min : arrêté.") == "autre"
    assert noms(fiche.gestes_du_film("echec", ["ErreurOutil: ffprobe n'a pas fini en 5 min : arrêté."], None, False)) == \
        ["relancer", "relancer_plus", "retelecharger", "ignorer"]
    p = fiche.phrase_echec("ErreurOutil: ffprobe n'a pas fini en 5 min : arrêté.")
    assert p["phrase"] == "ffprobe n'a pas fini de lire le film en 5 min : l'analyse a été arrêtée."


def test_dates_communes_des_raisons():
    from datetime import datetime
    assert fiche.date_heure_courte(datetime(2026, 12, 20, 14, 5)) == "20 déc. 2026 à 14:05"
    assert fiche.date_heure_courte(datetime(2026, 3, 1, 9, 7)) == "1 mars 2026 à 09:07"
    anciennes = ["Zone utile remise à zéro le 20/12/2026 à 14:05 en 40 min ; original dans la corbeille.", "Autre phrase."]
    assert fiche.moderniser_dates(anciennes) == [
        "Zone utile remise à zéro le 20 déc. 2026 à 14:05 en 40 min ; original dans la corbeille.", "Autre phrase."]
    assert fiche.moderniser_dates(["le 40/13/2026 à 10:00"]) == ["le 40/13/2026 à 10:00"]            # mois impossible : intact
