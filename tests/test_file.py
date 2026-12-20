"""0.5.0 : file de corrections et correction automatique (dossier § H).

La correction elle-même (palier 2, testée sur de vrais fichiers dans test_correction.py) est remplacée ici par une
fausse, qu'on peut retenir pour simuler une correction longue. Faux Plex en mémoire, corbeille #recycle dans un dossier
temporaire, films inventés. Aucun outil lourd, aucun réseau.
"""
from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import analyse, correction, main
from app.config import Config
from tests.aides import MOT_DE_PASSE, connecter

TITRES = ("Film A (2030)", "Film B (2030)", "Film C (2030)", "Film D (2030)")
CLE = "cle-anneau-de-test-1234567890"


class FauxPlex:
    def __init__(self):
        self.lectures: set[str] = set()
        self.regle = True

    def en_lecture(self, chemin):
        return str(chemin) in self.lectures

    def actualiser(self, dossier):
        return "1"

    def essai(self):
        return True, "Répond."


class FausseCorrection:
    """Remplace correction.corriger : note l'ordre, peut être retenue, échoue pour les titres demandés."""

    def __init__(self, plex: FauxPlex):
        self.plex = plex
        self.ordre: list[str] = []
        self.echecs: set[str] = set()
        self.lecture_au_remplacement: set[str] = set()
        self.libre = threading.Event()
        self.libre.set()
        self.demarre = threading.Event()

    def __call__(self, film_row, films_root, base, plex, cid, etape=lambda nom: None):
        titre = film_row["titre"]
        self.ordre.append(titre)
        etape("remultiplexage")
        self.demarre.set()
        assert self.libre.wait(20), "correction retenue trop longtemps"
        if titre in self.lecture_au_remplacement:          # lecture commencée pendant la correction
            self.lecture_au_remplacement.discard(titre)
            self.plex.lectures.add(film_row["chemin"])
            message = "Le film est en cours de lecture dans Plex : remplacement annulé."
            base.noter_correction(cid, etat="echec", message=message)
            base.marquer_film(film_row["id"], "echec_correction", [message])
            return {"ok": False, "etat": "echec_correction", "raisons": [message], "duree_s": 0}
        if titre in self.echecs:
            message = "Contrôle rouge : simulé."
            base.noter_correction(cid, etat="echec", message=message)
            base.marquer_film(film_row["id"], "echec_correction", [message])
            return {"ok": False, "etat": "echec_correction", "raisons": [message], "duree_s": 0}
        base.marquer_film(film_row["id"], "corrige", ["Corrigé (simulé)."])
        base.noter_correction(cid, etat="fait", etape="terminé")
        return {"ok": True, "etat": "corrige", "raisons": ["Corrigé (simulé)."], "duree_s": 0}


@pytest.fixture()
def atelier(tmp_path, monkeypatch):
    racine = tmp_path / "films"
    for titre in TITRES:
        (racine / titre).mkdir(parents=True)
        (racine / titre / f"{titre}.mkv").write_bytes(b"x" * 10)
    (racine / "#recycle").mkdir()
    monkeypatch.setattr(correction, "PLANCHER_OCTETS", 0)
    monkeypatch.setenv("ANNEAU_CLE", CLE)
    plex = FauxPlex()
    fausse = FausseCorrection(plex)
    monkeypatch.setattr(correction, "corriger", fausse)
    main.ETAT.clear()
    main.A_TRAITER.oublier()
    main.SERVICES._dernier.clear()
    main.ETAT["cfg"] = Config(password=MOT_DE_PASSE, data=tmp_path / "donnees", static=tmp_path / "s",
                              attente_connexion=False, films_root=racine, taches_de_fond=False, lecture_seule=False)
    main.ETAT["plex"] = plex
    with TestClient(main.app) as c:
        connecter(c)
        assert c.post("/api/parcours").status_code == 200
        with main.ETAT["base"].transaction() as t:
            t.execute("UPDATE films SET etat = 'a_corriger'")
        main.ETAT["atelier"].periode_s = 0.2               # pause : la cause est revérifiée vite dans les tests
        yield {"c": c, "plex": plex, "fausse": fausse, "racine": racine, "base": main.ETAT["base"],
               "atelier": main.ETAT["atelier"]}
        fausse.libre.set()
        attendre(lambda: main.ETAT["atelier"].en_cours is None)
    main.ETAT.clear()


def attendre(condition, delai=15.0):
    fin = time.time() + delai
    while time.time() < fin:
        if condition():
            return True
        time.sleep(0.05)
    raise AssertionError("condition jamais remplie")


def film(i, titre):
    f = next(f for f in i["c"].get("/api/films").json()["films"] if f["titre"] == titre)
    return f


def corriger(i, titre):
    f = film(i, titre)
    return i["c"].post(f"/api/films/{f['id']}/corriger", json={"signature": f["signature"]})


def file_(i):
    return i["c"].get("/api/resume").json()["corrections"]["file"]


def fini(i):
    corr = i["c"].get("/api/resume").json()["corrections"]
    return not corr["en_cours"] and not corr["file"]["films"]


def etat(i, titre):
    return film(i, titre)["etat"]


# ---------------------------------------------------------------- file

def test_ajout_pendant_une_correction_va_dans_la_file_dans_l_ordre(atelier):
    i = atelier
    i["fausse"].libre.clear()
    r = corriger(i, "Film A (2030)")
    assert r.status_code == 200 and r.json()["en_file"] is False and r.json()["message"] == "Correction lancée."
    assert i["fausse"].demarre.wait(10)
    # pendant la correction : plus de refus « déjà en cours », le film prend sa place dans la file
    r = corriger(i, "Film C (2030)")
    assert r.status_code == 200 and r.json() == {**r.json(), "en_file": True, "position": 1, "message": "En file, position 1."}
    r = corriger(i, "Film B (2030)")
    assert r.json()["position"] == 2
    assert corriger(i, "Film B (2030)").status_code == 409                 # un film n'y est qu'une fois
    f = file_(i)
    assert [(x["titre"], x["origine"], x["position"]) for x in f["films"]] == [("Film C (2030)", "main", 1),
                                                                              ("Film B (2030)", "main", 2)]
    assert f["pause"] is None
    liste = i["c"].get("/api/films").json()
    assert liste["occupe"] is True
    assert {x["titre"]: x["file_position"] for x in liste["films"]}["Film B (2030)"] == 2
    voir = i["c"].get(f"/api/films/{film(i, 'Film D (2030)')['id']}/correction").json()
    assert voir["possible"] is True and voir["occupe"] is True and voir["position"] is None
    en_cours = i["c"].get("/api/resume").json()["corrections"]["en_cours"]
    assert en_cours["titre"] == "Film A (2030)"
    i["fausse"].libre.set()
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film A (2030)", "Film C (2030)", "Film B (2030)"]
    assert all(etat(i, t) == "corrige" for t in ("Film A (2030)", "Film B (2030)", "Film C (2030)"))
    assert etat(i, "Film D (2030)") == "a_corriger"
    assert i["c"].get("/api/films").json()["occupe"] is False


def test_echec_d_un_film_les_suivants_passent_sans_blocage(atelier):
    i = atelier
    i["fausse"].echecs.add("Film A (2030)")
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    corriger(i, "Film C (2030)")
    i["fausse"].libre.set()
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film A (2030)", "Film B (2030)", "Film C (2030)"]
    assert etat(i, "Film A (2030)") == "echec_correction"
    assert "simulé" in film(i, "Film A (2030)")["raisons"][0]
    assert etat(i, "Film B (2030)") == etat(i, "Film C (2030)") == "corrige"
    corr = i["c"].get("/api/resume").json()["corrections"]
    assert corr["bloquees"] is False and corr["refus"] == []
    assert corriger(i, "Film D (2030)").status_code == 200                # pas de réarmement à faire
    attendre(lambda: fini(i))
    assert etat(i, "Film D (2030)") == "corrige"


def test_refus_general_met_la_file_en_pause_sans_perte_puis_reprise(atelier):
    i = atelier
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    corriger(i, "Film C (2030)")
    (i["racine"] / "#recycle").rmdir()                                     # corbeille DSM désactivée entre-temps
    i["fausse"].libre.set()
    attendre(lambda: (file_(i)["pause"] or "").startswith("La corbeille #recycle"))
    f = file_(i)
    assert [x["titre"] for x in f["films"]] == ["Film B (2030)", "Film C (2030)"]   # rien n'est retiré
    assert etat(i, "Film B (2030)") == "a_corriger" and i["fausse"].ordre == ["Film A (2030)"]
    time.sleep(0.5)                                                         # plusieurs tours : toujours en pause
    assert len(file_(i)["films"]) == 2
    (i["racine"] / "#recycle").mkdir()                                     # la cause disparaît : reprise seule
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film A (2030)", "Film B (2030)", "Film C (2030)"]
    assert file_(i)["pause"] is None


def test_plex_non_regle_met_en_pause_et_le_bouton_reste_refuse(atelier):
    i = atelier
    i["plex"].regle = False
    r = corriger(i, "Film A (2030)")
    assert r.status_code == 409 and "Plex n'est pas réglé" in r.json()["detail"]
    assert i["c"].post("/api/file/tout", json={}).status_code == 409


def test_lecture_plex_la_file_attend_sans_retirer(atelier):
    i = atelier
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    corriger(i, "Film C (2030)")
    chemin_b = i["base"].film(film(i, "Film B (2030)")["id"])["chemin"]
    i["plex"].lectures.add(chemin_b)
    i["fausse"].libre.set()
    attendre(lambda: "lecture dans Plex" in (file_(i)["pause"] or ""))
    assert [x["titre"] for x in file_(i)["films"]] == ["Film B (2030)", "Film C (2030)"]
    time.sleep(0.5)
    assert i["fausse"].ordre == ["Film A (2030)"]                          # la file attend, elle ne saute pas B
    i["plex"].lectures.clear()
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film A (2030)", "Film B (2030)", "Film C (2030)"]


def test_lecture_commencee_pendant_la_correction_le_film_reprend_sa_place(atelier):
    i = atelier
    i["fausse"].lecture_au_remplacement.add("Film A (2030)")
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    i["fausse"].libre.set()
    attendre(lambda: "lecture dans Plex" in (file_(i)["pause"] or ""))
    assert [x["titre"] for x in file_(i)["films"]] == ["Film A (2030)", "Film B (2030)"]
    assert etat(i, "Film A (2030)") == "a_corriger"                         # pas « échec de correction »
    i["plex"].lectures.clear()
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film A (2030)", "Film A (2030)", "Film B (2030)"]
    assert etat(i, "Film A (2030)") == "corrige"


def test_signature_changee_le_film_est_retire_jamais_corrige(atelier):
    i = atelier
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    corriger(i, "Film C (2030)")
    (i["racine"] / "Film B (2030)" / "Film B (2030).mkv").write_bytes(b"y" * 20)   # Radarr l'a remplacé
    i["fausse"].libre.set()
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film A (2030)", "Film C (2030)"]
    sortis = file_(i)["sortis"]
    assert sortis[0]["titre"] == "Film B (2030)" and "a changé" in sortis[0]["raison"]
    assert "a changé" in film(i, "Film B (2030)")["raisons"][0]


def test_place_insuffisante_le_film_est_saute_et_reste_a_corriger(atelier, monkeypatch):
    i = atelier
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    corriger(i, "Film C (2030)")
    vraie = correction.place_suffisante
    appels = []

    def place(racine, taille):                  # le premier film vérifié dans la file (B) manque de place
        appels.append(taille)
        return (False, 5 * 1024 ** 3, 40 * 1024 ** 3) if len(appels) == 1 else vraie(racine, taille)
    monkeypatch.setattr(correction, "place_suffisante", place)
    i["fausse"].libre.set()
    attendre(lambda: fini(i))
    assert "Film B (2030)" not in i["fausse"].ordre and "Film C (2030)" in i["fausse"].ordre
    b = film(i, "Film B (2030)")
    assert b["etat"] == "a_corriger" and "place insuffisante" in b["raisons"][0]
    assert "place insuffisante" in file_(i)["sortis"][0]["raison"]


# ---------------------------------------------------------------- tout ajouter, retirer

def test_tout_ajouter_puis_retirer(atelier):
    i = atelier
    with i["base"].transaction() as t:
        t.execute("UPDATE films SET etat = 'echec_correction' WHERE titre = 'Film D (2030)'")
    a = i["base"].film(film(i, "Film A (2030)")["id"])
    i["plex"].lectures.add(a["chemin"])                                    # la file attend A : on a le temps de regarder
    assert i["c"].get("/api/resume").json()["corrections"]["file"]["hors_file"] == 3
    r = i["c"].post("/api/file/tout", json={})
    assert r.status_code == 200 and r.json()["ajoutes"] == 3              # D (échec de correction) n'y est pas
    attendre(lambda: "lecture dans Plex" in (file_(i)["pause"] or ""))
    f = file_(i)
    assert [x["titre"] for x in f["films"]] == ["Film A (2030)", "Film B (2030)", "Film C (2030)"]
    assert f["hors_file"] == 0
    assert i["c"].post("/api/file/tout", json={}).json()["ajoutes"] == 0   # rien en double
    b = film(i, "Film B (2030)")["id"]
    # garde du bouton : JSON exigé, même site
    assert i["c"].post(f"/api/file/{b}/retirer", content="x", headers={"Content-Type": "text/plain"}).status_code == 415
    assert i["c"].post(f"/api/file/{b}/retirer", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert i["c"].post(f"/api/file/{b}/retirer", json={}).status_code == 200
    assert i["c"].post(f"/api/file/{b}/retirer", json={}).status_code == 404
    assert [x["titre"] for x in file_(i)["films"]] == ["Film A (2030)", "Film C (2030)"]
    assert file_(i)["hors_file"] == 1
    i["plex"].lectures.clear()
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film A (2030)", "Film C (2030)"]
    assert etat(i, "Film B (2030)") == "a_corriger" and etat(i, "Film D (2030)") == "echec_correction"


# ---------------------------------------------------------------- correction automatique

def _analyse_trouve(monkeypatch, etat_trouve="a_corriger"):
    monkeypatch.setattr(analyse, "analyser", lambda chemin, data, delai_x=1: {"etat": etat_trouve, "raisons": ["Trouvé (simulé)."],
                                                                    "duree_s": 0})


def test_auto_eteint_rien_n_est_ajoute(atelier, monkeypatch):
    i = atelier
    _analyse_trouve(monkeypatch)
    assert i["c"].get("/api/reglages").json()["reglages"]["corriger_auto"] is False
    with i["base"].transaction() as t:
        t.execute("UPDATE films SET etat = 'en_attente' WHERE titre = 'Film B (2030)'")
    assert main.ETAT["moteur"]._analyser_suivant() is True
    assert etat(i, "Film B (2030)") == "a_corriger"
    time.sleep(0.3)
    assert file_(i)["films"] == [] and i["fausse"].ordre == [] and file_(i)["auto"] is False


def test_auto_allume_le_film_trouve_est_ajoute(atelier, monkeypatch):
    i = atelier
    _analyse_trouve(monkeypatch)
    r = i["c"].put("/api/reglages", json={"corriger_auto": True})
    assert r.status_code == 200 and r.json()["reglages"]["corriger_auto"] is True
    i["plex"].regle = False                                                # file en pause : on la regarde
    with i["base"].transaction() as t:
        t.execute("UPDATE films SET etat = 'en_attente' WHERE titre IN ('Film B (2030)', 'Film C (2030)')")
    assert main.ETAT["moteur"]._analyser_suivant() is True                 # B : à corriger → file
    attendre(lambda: (file_(i)["pause"] or "").startswith("Plex n'est pas réglé"))
    f = file_(i)
    assert [(x["titre"], x["origine"]) for x in f["films"]] == [("Film B (2030)", "auto")] and f["auto"] is True
    assert main.ETAT["moteur"]._analyser_suivant() is True                 # en pause, l'analyse continue : C → file
    assert [x["titre"] for x in file_(i)["films"]] == ["Film B (2030)", "Film C (2030)"]
    # un film trouvé autre que « à corriger » n'entre pas dans la file
    _analyse_trouve(monkeypatch, "a_verifier")
    with i["base"].transaction() as t:
        t.execute("UPDATE films SET etat = 'en_attente' WHERE titre = 'Film D (2030)'")
    assert main.ETAT["moteur"]._analyser_suivant() is True
    assert len(file_(i)["films"]) == 2
    i["plex"].regle = True                                                 # Plex réglé : reprise seule
    attendre(lambda: fini(i))
    assert i["fausse"].ordre == ["Film B (2030)", "Film C (2030)"]


def test_analyse_attend_tant_que_la_file_avance(atelier, monkeypatch):
    i = atelier
    _analyse_trouve(monkeypatch, "correct")
    with i["base"].transaction() as t:
        t.execute("UPDATE films SET etat = 'en_attente' WHERE titre = 'Film D (2030)'")
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    assert main.ETAT["moteur"]._analyser_suivant() is False                # une correction tourne : l'analyse attend
    i["fausse"].libre.set()
    attendre(lambda: fini(i))
    assert main.ETAT["moteur"]._analyser_suivant() is True


# ---------------------------------------------------------------- « À traiter » (contrat 4)

def test_a_traiter_recalcule_quand_le_travailleur_finit(atelier):
    i = atelier

    def a_corriger():
        r = i["c"].get("/api/maison/a-traiter", headers={"Authorization": f"Bearer {CLE}"}).json()
        return {t["id"]: t["nombre"] for t in r["tuiles"]}["a-corriger"]

    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    assert a_corriger() == 4                       # les films en file comptent une fois, dans « À corriger »
    i["fausse"].libre.set()
    attendre(lambda: fini(i))
    assert a_corriger() == 2                       # sans geste d'écran : le travailleur a fait oublier le calcul
