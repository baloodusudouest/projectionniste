"""API : santé publique, garde, films, résumé et estimation, parcours à la demande, lecture seule.
Les tâches de fond sont coupées (Config.taches_de_fond=False) sauf dans les tests de bout en bout."""
from __future__ import annotations

import json
import time

import pytest

from app import __version__, main
from tests.aides import MOT_DE_PASSE, connecter, demarrer
from tests.fabrique import Fabrique, outils_presents

def poser_resultat(client, etat, titre, **champs):
    """Écrit directement un résultat en base pour un film connu (états de démonstration)."""
    base = main.ETAT["base"]
    with base.transaction() as c:
        c.execute("UPDATE films SET etat = ?, raisons = ?, largeur = ?, hauteur = ?, profil = 8, compat = 1, images = ?, "
                  "plages_l5 = ?, taille = COALESCE(?, taille) WHERE titre = ?",
                  (etat, json.dumps(champs.get("raisons", ["Raison inventée."]), ensure_ascii=False),
                   champs.get("largeur", 3840), champs.get("hauteur", 2160), champs.get("images", 100),
                   json.dumps(champs.get("l5")) if champs.get("l5") else None, champs.get("taille"), titre))


def test_sante_publique_sans_titre(client):
    connecter(client)
    client.post("/api/parcours")
    poser_resultat(client, "a_corriger", "Film A (2030)")
    poser_resultat(client, "a_verifier", "Film B (2030)")
    client.cookies.clear()
    r = client.get("/health")
    assert r.status_code == 200
    s = r.json()
    assert s["ok"] is True and s["version"] == __version__ and s["version_socle"]
    assert (s["analyses"], s["a_corriger"], s["a_verifier"]) == (2, 1, 1)
    assert "Film A" not in r.text and "(2030)" not in r.text
    assert {t["nom"] for t in s["taches"]} >= {"parcours-quotidien", "analyse"}


def test_api_fermee_sans_connexion(client):
    for chemin in ("/api/films", "/api/resume", "/api/reglages", "/api/restaurer"):
        assert client.get(chemin).status_code == 401, chemin
    assert client.post("/api/parcours").status_code == 401
    assert client.get("/api/session").json()["connecte"] is False


def test_lecture_seule_par_variable_au_palier_2(monkeypatch):
    """0.2.0 : la lecture seule suit PROJECTIONNISTE_LECTURE_SEULE, sinon MAISON_LECTURE_SEULE ; vide = écriture permise."""
    from app.config import charger
    monkeypatch.setenv("MAISON_PASSWORD", MOT_DE_PASSE)
    for propre, commune, attendu in (("", "", False), ("oui", "", True), ("", "oui", True), ("non", "oui", False)):
        monkeypatch.setenv("PROJECTIONNISTE_LECTURE_SEULE", propre)
        monkeypatch.setenv("MAISON_LECTURE_SEULE", commune)
        assert charger().lecture_seule is attendu, (propre, commune)


def test_parcours_puis_films_filtre_et_recherche(client):
    connecter(client)
    r = client.post("/api/parcours").json()
    assert r["ok"] is True and r["nouveaux"] == 3 and r["vus"] == 3
    poser_resultat(client, "a_corriger", "Film A (2030)", largeur=3840, hauteur=1600, raisons=["Recadré."],
                   l5={"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 37, "bottom": 37},
                                                    {"id": 1, "left": 0, "right": 0, "top": 0, "bottom": 0}],
                                       "edits": {"0-59": 0, "60-99": 1}}})
    poser_resultat(client, "correct", "Film B (2030)")
    tout = client.get("/api/films").json()
    assert tout["total"] == 3 and [f["titre"] for f in tout["films"]] == ["Film A (2030)", "Autre C (2030)", "Film B (2030)"]  # à traiter d'abord
    a = next(f for f in tout["films"] if f["titre"] == "Film A (2030)")
    assert a["etat"] == "a_corriger" and a["etat_libelle"] == "À corriger" and a["profil"] == "8.1"
    assert [p["libelle"] for p in a["plages"]] == ["37/37", "0/0"] and [p["images"] for p in a["plages"]] == [60, 40]
    assert a["raisons"] == ["Recadré."] and (a["largeur"], a["hauteur"]) == (3840, 1600) and "fichier" not in a and "chemin" not in a   # 0.7.0 : le nom du fichier n'est que dans la fiche
    assert "chemin" not in a and str(client.app) not in json.dumps(a)
    assert client.get("/api/films?etat=a_corriger").json()["total"] == 1
    assert client.get("/api/films?etat=a_corriger,correct").json()["total"] == 2
    assert client.get("/api/films?q=autre").json()["films"][0]["titre"] == "Autre C (2030)"
    assert client.get("/api/films?q=film&etat=correct").json()["total"] == 1
    assert len(client.get("/api/films?limite=1").json()["films"]) == 1
    assert client.get("/api/films?limite=1&decalage=2").json()["films"][0]["titre"] == "Film B (2030)"


def test_resume_compteurs_estimation_et_outils(client):
    connecter(client)
    client.post("/api/parcours")
    go = 1024 ** 3
    poser_resultat(client, "a_corriger", "Film A (2030)", taille=13 * go)
    poser_resultat(client, "a_corriger", "Film B (2030)", taille=13 * go)
    s = client.get("/api/resume").json()
    assert s["compteurs"]["a_corriger"] == 2 and s["compteurs"]["en_attente"] == 1 and s["total"] == 3
    assert s["estimation"] == {"a_corriger": 2, "go": 26.0, "minutes": 90}          # 45 min pour 13 Go (0.2.0)
    assert s["en_cours"] is None and s["version"] == __version__ and s["lecture_seule"] is True
    assert set(s["outils"]) == {"dovi_tool", "mkvmerge", "ffprobe"}
    assert s["dossier_lisible"] is True and s["dernier_parcours"]["nouveaux"] == 3
    assert set(s["compteurs"]) >= {"en_attente", "en_cours", "correct", "a_corriger", "a_verifier", "sans_dv",
                                   "non_pris_en_charge", "echec"}


def test_resume_film_en_cours(client):
    connecter(client)
    client.post("/api/parcours")
    ligne = main.ETAT["base"].prendre_suivant()
    s = client.get("/api/resume").json()
    assert s["en_cours"]["titre"] == ligne["titre"] and s["compteurs"]["en_cours"] == 1


def test_parcours_sans_films_root_ou_dossier_illisible(tmp_path):
    with demarrer(tmp_path, None) as c:
        connecter(c)
        r = c.post("/api/parcours")
        assert r.status_code == 503 and "FILMS_ROOT" in r.json()["detail"]
        assert c.get("/api/resume").json()["dossier_lisible"] is False
    with demarrer(tmp_path, tmp_path / "absent") as c:
        connecter(c)
        assert c.post("/api/parcours").status_code == 503
    main.ETAT.clear()


def test_parcours_deja_en_cours_refuse(client):
    connecter(client)
    moteur = main.ETAT["moteur"]
    assert moteur._verrou_parcours.acquire(blocking=False)
    try:
        assert client.post("/api/parcours").status_code == 409
    finally:
        moteur._verrou_parcours.release()


def test_outils_versions_dans_resume_et_service(client, monkeypatch):
    connecter(client)
    fiche = client.get("/api/maison/services").json()["services"][0]
    assert fiche["id"] == "dossier-films" and fiche["nom"] == "Dossier des films" and fiche["etat"] == "relie"
    assert "bouton" in fiche["ecrit"] and "corbeille" in fiche["ecrit"] and fiche["reglage"] is None


def test_service_dossier_des_films_voyant_et_nombre(tmp_path, racine):
    with demarrer(tmp_path, racine) as c:
        connecter(c)
        c.post("/api/parcours")
        f = c.post("/api/maison/services/dossier-films/verifier").json()
        assert f["etat"] == "repond" and f["detail"] == "Lisible, 3 fichiers vus."
        assert str(racine) not in json.dumps(f)
    with demarrer(tmp_path, None) as c:
        connecter(c)
        f = c.post("/api/maison/services/dossier-films/verifier").json()
        assert f["etat"] == "pas_relie" and f["reglage"] == "FILMS_ROOT"
    with demarrer(tmp_path, tmp_path / "absent") as c:
        connecter(c)
        f = c.post("/api/maison/services/dossier-films/verifier").json()
        assert f["etat"] == "ne_repond_pas" and "pas lisible" in f["detail"]
    main.ETAT.clear()


def test_sauvegarde_de_nuit_avec_le_reglage_automatique(client, monkeypatch):
    """0.5.0 : premier réglage d'usage, « corriger_auto » (éteint par défaut), dans la copie de nuit de l'Anneau."""
    monkeypatch.setenv("MAISON_JETON", "jeton-commun-de-test-12345")
    assert client.get("/externe/sauvegarde").status_code == 401
    r = client.get("/externe/sauvegarde", headers={"Authorization": "Bearer jeton-commun-de-test-12345"})
    assert r.status_code == 200 and r.json()["appli"] == "projectionniste" and r.json()["reglages"] == {"corriger_auto": False}
    monkeypatch.delenv("MAISON_JETON")
    assert client.get("/externe/sauvegarde").status_code == 404


def test_cookie_secure_seulement_en_https(client):
    r = client.post("/api/connexion", json={"mot_de_passe": MOT_DE_PASSE})
    assert "secure" not in r.headers["set-cookie"].lower()
    r = client.post("/api/connexion", json={"mot_de_passe": MOT_DE_PASSE}, headers={"X-Forwarded-Proto": "https"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_deconnexion_invalide_les_anciens_cookies(client, tmp_path):
    connecter(client)
    ancien = client.cookies.get("projectionniste_session")
    assert client.post("/api/deconnexion").status_code == 200
    client.cookies.set("projectionniste_session", ancien)
    assert client.get("/api/resume").status_code == 401
    assert (tmp_path / "donnees" / "session_generation").read_text() == "1"


def test_remise_en_file_au_demarrage_de_l_appli(tmp_path, racine):
    """Critère 7 côté appli : un film « en cours » au moment de l'arrêt repart en file au démarrage suivant."""
    with demarrer(tmp_path, racine) as c:
        connecter(c)
        c.post("/api/parcours")
        main.ETAT["base"].prendre_suivant()
        assert c.get("/api/resume").json()["compteurs"]["en_cours"] == 1
    with demarrer(tmp_path, racine) as c:                                  # redémarrage
        connecter(c)
        k = c.get("/api/resume").json()["compteurs"]
        assert k["en_cours"] == 0 and k["en_attente"] == 3
    main.ETAT.clear()


def test_copie_de_la_base_planifiee_et_declaree(tmp_path, racine):
    with demarrer(tmp_path, racine, taches=True) as c:
        connecter(c)
        noms = {t["nom"] for t in c.get("/health").json()["taches"]}
        assert {"parcours-quotidien", "analyse", "copie-des-bases"} <= noms
        assert c.get("/health").json()["copie_base"]["bases"] == ["projectionniste.db"]
    main.ETAT.clear()


def attendre_analyses(client, delai=90):
    fin = time.time() + delai
    while time.time() < fin:
        k = client.get("/api/resume").json()["compteurs"]
        if k["en_attente"] == 0 and k["en_cours"] == 0 and sum(k.values()) > 0:
            return k
        time.sleep(0.2)
    raise AssertionError("analyses non terminées à temps")


@pytest.mark.skipif(not outils_presents(), reason="dovi_tool, ffmpeg, ffprobe ou mkvmerge absents")
def test_de_bout_en_bout_parcours_au_demarrage_puis_analyse_de_fond(tmp_path):
    fab = Fabrique(tmp_path / "fabrique")
    racine = tmp_path / "films"
    fab.film(racine / "Film recadré (2030)" / "Film recadré (2030).mkv", 640, 268, l5=[(37, 37), (0, 0)])
    fab.film(racine / "Film propre (2030)" / "Film propre (2030).mkv", 640, 360, l5=[(0, 0)])
    fab.film(racine / "Film sans DV (2030)" / "Film sans DV (2030).mkv", 640, 360, dv=False)
    fab.film(racine / "Film sans DV (2030)" / "Film sans DV (2030) - DV corrige.mkv", 640, 360, l5=[(0, 0)])   # exclu
    with demarrer(tmp_path, racine, taches=True) as c:
        connecter(c)
        k = attendre_analyses(c)
        assert (k["a_corriger"], k["correct"], k["sans_dv"], sum(k.values())) == (1, 1, 1, 3)
        recadre = c.get("/api/films?etat=a_corriger").json()["films"][0]
        assert recadre["titre"] == "Film recadré (2030)" and recadre["images"] == 24
        assert recadre["raisons"][0].startswith("Recadré") and recadre["duree_s"] is not None
        assert c.get("/health").json()["a_corriger"] == 1
        taches = {t["nom"]: t for t in c.get("/health").json()["taches"]}
        assert taches["analyse"]["etat"] == "ok" and taches["parcours-quotidien"]["etat"] == "ok"
        # un second parcours à la demande ne relit rien
        analyse_le = {f["titre"]: f["analyse_le"] for f in c.get("/api/films").json()["films"]}
        assert c.post("/api/parcours").json()["modifies"] == 0
        time.sleep(0.5)
        assert {f["titre"]: f["analyse_le"] for f in c.get("/api/films").json()["films"]} == analyse_le
    main.ETAT.clear()
