"""0.3.0 : contrôle de la langue à l'import (webhook de Radarr), avec un faux Radarr et un faux Bazarr écrits d'après
leurs API réelles (Radarr v3 relevé le 12/12/2026 ; Bazarr `api/movies/movies_subtitles.py`). Aucun réseau."""
from __future__ import annotations

import base64
import dataclasses
import json
import shutil

import pytest

from app import main, vfq
from app.bazarr import Bazarr, ErreurBazarr
from app.radarr import NOM_CONDITION_EQUIPES, Radarr, ajouter_equipe, equipes_de_condition
from tests.aides import connecter, demarrer
from tests.test_langue import fabriquer

JETON = "jeton-webhook-de-test-123456"
mkv = pytest.mark.skipif(not shutil.which("mkvmerge"), reason="mkvmerge absent")


class FauxRadarr:
    """Même interface que app.radarr.Radarr ; note chaque écriture."""

    def __init__(self, langue_originale="English", corbeille="/Films/#recycle/", recherche_apres_echec=True, grab=True):
        self.regle = True
        self.ecritures: list[tuple] = []
        self.langue_originale = langue_originale
        self.corbeille = corbeille
        self.recherche_apres_echec = recherche_apres_echec
        self.grab = grab
        self.fmt = {"id": 21, "name": vfq.NOM_FORMAT_MULTI, "specifications": [
            {"name": "MULTi", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True,
             "fields": [{"name": "value", "value": "\\b(MULTI)\\b"}]}]}

    def essai(self):
        return True, "Répond, version 5."

    def film(self, film_id):
        return {"id": film_id, "originalLanguage": {"id": 1, "name": self.langue_originale}}

    def reglages(self):
        return {"corbeille": self.corbeille, "ne_plus_suivre": False, "recherche_apres_echec": self.recherche_apres_echec}

    def sortie_telechargee(self, film_id, download_id):
        return {"id": 6408, "eventType": "grabbed", "downloadId": download_id} if self.grab and download_id else None

    def marquer_echec(self, hid):
        self.ecritures.append(("echec", hid))

    def supprimer_fichier(self, fid):
        self.ecritures.append(("suppression", fid))

    def rechercher(self, film_id):
        self.ecritures.append(("recherche", film_id))

    def _appel(self, methode, chemin, params=None, corps=None):
        assert (methode, chemin) == ("GET", "/customformat")
        return [{"id": 3, "name": "VFF", "specifications": []}, json.loads(json.dumps(self.fmt))]

    def format(self, fid):
        return json.loads(json.dumps(self.fmt))

    def modele_condition(self, implementation):
        assert implementation == "ReleaseGroupSpecification"
        return {"id": 0, "name": "", "implementation": implementation, "negate": False, "required": False,
                "fields": [{"name": "value", "value": ""}]}

    def ecrire_format(self, fmt):
        self.ecritures.append(("format", fmt["id"]))
        self.fmt = json.loads(json.dumps(fmt))
        return self.fmt


class FauxBazarr:
    def __init__(self, inconnu_fois=0):
        self.regle = True
        self.demandes: list[tuple] = []
        self.inconnu_fois = inconnu_fois

    def essai(self):
        return True, "Répond."

    def demander_sous_titres(self, rid, langue="fr"):
        if self.inconnu_fois:
            self.inconnu_fois -= 1
            raise ErreurBazarr("Bazarr ne connaît pas encore ce film.", inconnu=True)
        self.demandes.append((rid, langue))


@pytest.fixture()
def monde(tmp_path, racine):
    """L'appli avec faux Radarr et Bazarr, la correspondance /Films → racine, et un temps qui ne s'écoule pas."""
    def lancer(radarr=None, bazarr=None, lecture_seule=False, webhook=JETON):
        c = demarrer(tmp_path, racine)
        main.ETAT["cfg"] = dataclasses.replace(main.ETAT["cfg"], radarr_racine="/Films", webhook_jeton=webhook,
                                               lecture_seule=lecture_seule)
        main.ETAT["radarr"] = radarr or FauxRadarr()
        main.ETAT["bazarr"] = bazarr or FauxBazarr()
        main.ETAT["dormir"] = lambda s: None
        return c
    yield lancer
    main.ETAT.clear()


def entetes(mdp=JETON):
    return {"Authorization": "Basic " + base64.b64encode(f"radarr:{mdp}".encode()).decode()}


def evenement(chemin="/Films/Film A (2030)/film.mkv", film_id=7, groupe="EQUIPE", download="ABC123", **plus):
    return {"eventType": "Download", "isUpgrade": False, "downloadId": download,
            "movie": {"id": film_id, "title": "Film A", "year": 2030},
            "movieFile": {"id": 99, "path": chemin, "releaseGroup": groupe, "sceneName": "Film.A.2030.MULTi.1080p-" + groupe},
            **plus}


def poser_film(racine, pistes, dossier="Film A (2030)"):
    (racine / dossier).mkdir(exist_ok=True)
    return fabriquer(racine / dossier, pistes, nom="film.mkv")


# ================================================================ webhook : porte

@pytest.mark.parametrize("jeton", ["", "court-15-signes"])
def test_webhook_ferme_sans_jeton_ou_jeton_trop_court(monde, jeton):
    with monde(webhook=jeton) as c:
        assert c.post("/externe/radarr", json=evenement(), headers=entetes(jeton)).status_code == 404


def test_webhook_identifiants(monde):
    with monde() as c:
        assert c.post("/externe/radarr", json=evenement()).status_code == 401
        assert c.post("/externe/radarr", json=evenement(), headers=entetes("faux")).status_code == 401
        assert c.post("/externe/radarr", json=evenement(), headers={"Authorization": "Basic %%%"}).status_code == 401
        assert c.post("/externe/radarr", json=evenement(), headers={"Authorization": f"Bearer {JETON}"}).status_code == 202
        # le jeton dans l'adresse ne compte pas (il finirait dans les journaux)
        assert c.post(f"/externe/radarr?jeton={JETON}", json=evenement()).status_code == 401


def test_webhook_test_et_autres_evenements_ignores(monde):
    with monde() as c:
        r = c.post("/externe/radarr", json={"eventType": "Test"}, headers=entetes())
        assert r.status_code == 200 and r.json()["ignore"] == "Test"
        assert c.post("/externe/radarr", json={"eventType": "Grab"}, headers=entetes()).status_code == 200
        assert c.post("/externe/radarr", content=b"pas du json", headers=entetes()).status_code == 400
        assert main.ETAT["base"].compteurs_controles()["en_attente"] == 0


# ================================================================ traitement

def _recevoir_et_traiter(c, evt=None):
    r = c.post("/externe/radarr", json=evt or evenement(), headers=entetes())
    assert r.status_code == 202
    cid = r.json()["controle"]
    return main.ETAT["controleur"].traiter(cid), main.ETAT["base"].controle(cid)


@mkv
def test_vff_garde_rien_chez_radarr(monde, racine):
    poser_film(racine, [("fr-FR", "VFF"), ("en", "VO")])
    radarr = FauxRadarr()
    with monde(radarr=radarr) as c:
        action, ligne = _recevoir_et_traiter(c)
    assert action == "garde" and ligne["langue"] == "vff" and radarr.ecritures == []


@mkv
def test_vfq_seul_ecarte(monde, racine):
    poser_film(racine, [("fr-CA", "VFQ"), ("en", "VO")])
    radarr = FauxRadarr()
    with monde(radarr=radarr) as c:
        action, ligne = _recevoir_et_traiter(c)
    assert action == "ecarte", ligne["message"]
    assert radarr.ecritures == [("echec", 6408), ("suppression", 99)]      # Radarr relance lui-même la recherche
    assert (racine / "Film A (2030)" / "film.mkv").exists()                 # Projectionniste n'efface rien lui-même


@mkv
def test_vfq_seul_recherche_si_radarr_ne_la_relance_pas(monde, racine):
    poser_film(racine, [("fr-CA", "")])
    radarr = FauxRadarr(recherche_apres_echec=False)
    with monde(radarr=radarr) as c:
        assert _recevoir_et_traiter(c)[0] == "ecarte"
    assert radarr.ecritures[-1] == ("recherche", 7)


@mkv
@pytest.mark.parametrize("radarr, mot", [
    (FauxRadarr(corbeille=""), "corbeille"),
    (FauxRadarr(grab=False), "introuvable"),
])
def test_vfq_seul_signale_sans_garde_fou(monde, racine, radarr, mot):
    poser_film(racine, [("fr-CA", "VFQ")])
    with monde(radarr=radarr) as c:
        action, ligne = _recevoir_et_traiter(c)
    assert action == "signale" and mot in ligne["message"] and radarr.ecritures == []


@mkv
def test_lecture_seule_rien_n_est_ecrit(monde, racine):
    poser_film(racine, [("fr-CA", "VFQ")])
    radarr, bazarr = FauxRadarr(), FauxBazarr()
    with monde(radarr=radarr, bazarr=bazarr, lecture_seule=True) as c:
        action, ligne = _recevoir_et_traiter(c)
    assert action == "signale" and "lecture seule" in ligne["message"]
    assert radarr.ecritures == [] and bazarr.demandes == []


@mkv
def test_limite_de_trois_ecarts_par_film(monde, racine):
    poser_film(racine, [("fr-CA", "VFQ")])
    radarr = FauxRadarr()
    with monde(radarr=radarr) as c:
        actions = [_recevoir_et_traiter(c)[0] for _ in range(4)]
    assert actions == ["ecarte", "ecarte", "ecarte", "signale"]


@mkv
def test_vo_francaise_sous_titres_demandes_a_bazarr(monde, racine):
    poser_film(racine, [("fr-CA", "")])
    radarr, bazarr = FauxRadarr(langue_originale="French"), FauxBazarr(inconnu_fois=2)
    with monde(radarr=radarr, bazarr=bazarr) as c:
        action, ligne = _recevoir_et_traiter(c)
    assert action == "sous_titres" and bazarr.demandes == [(7, "fr")] and radarr.ecritures == []


@mkv
def test_vo_francaise_avec_sous_titres_rien_a_faire(monde, racine):
    film = poser_film(racine, [("fr-CA", "")])
    (film.parent / "film.fr.srt").write_text("1\n")
    radarr, bazarr = FauxRadarr(langue_originale="French"), FauxBazarr()
    with monde(radarr=radarr, bazarr=bazarr) as c:
        assert _recevoir_et_traiter(c)[0] == "garde"
    assert bazarr.demandes == [] and radarr.ecritures == []


def test_fichier_jamais_visible_signale(monde, racine, monkeypatch):
    monkeypatch.setattr(vfq, "ATTENTE_FICHIER_S", 0)
    with monde() as c:
        action, ligne = _recevoir_et_traiter(c, evenement(chemin="/Films/Absent (2030)/film.mkv"))
    assert action == "signale" and "pas visible" in ligne["message"]


@pytest.mark.parametrize("chemin", ["/Autre/Film/film.mkv", "/Films/../etc/passwd", "/Films"])
def test_chemin_hors_du_dossier_refuse(monde, chemin):
    with monde() as c:
        action, ligne = _recevoir_et_traiter(c, evenement(chemin=chemin))
    assert action == "echec" and "/" not in (ligne["message"] or "").replace("/Films", "")


def test_reprise_au_demarrage(monde, tmp_path, racine):
    with monde() as c:
        c.post("/externe/radarr", json=evenement(), headers=entetes())
    # nouveau démarrage sur la même base : le contrôle resté en attente repart en file
    with monde() as c:
        assert main.ETAT["controleur"]._file.qsize() == 1


# ================================================================ équipes

def test_ajouter_equipe_garde_les_autres_conditions():
    fmt = FauxRadarr().fmt
    modele = FauxRadarr().modele_condition("ReleaseGroupSpecification")
    un = ajouter_equipe(fmt, "EQUIPEX", modele)
    assert fmt["specifications"][0]["name"] == "MULTi" and len(fmt["specifications"]) == 1     # original intact
    assert [s["name"] for s in un["specifications"]] == ["MULTi", NOM_CONDITION_EQUIPES]
    cond = un["specifications"][1]
    assert cond["negate"] is True and cond["required"] is True and "id" not in cond
    deux = ajouter_equipe(un, "Q.C-Team", modele)
    assert equipes_de_condition(deux) == ["EQUIPEX", "Q.C-Team"]
    assert ajouter_equipe(deux, "equipex", modele) == deux                                       # déjà là
    assert len(deux["specifications"]) == 2


@mkv
def test_equipe_proposee_apres_deux_ecarts_puis_exclue(monde, racine):
    poser_film(racine, [("fr-CA", "VFQ")])
    poser_film(racine, [("fr-CA", "VFQ")], dossier="Film B (2030)")
    radarr = FauxRadarr()
    with monde(radarr=radarr) as c:
        connecter(c)
        _recevoir_et_traiter(c, evenement(groupe="FAUTIF"))
        assert c.get("/api/langue").json()["propositions"] == []
        _recevoir_et_traiter(c, evenement(chemin="/Films/Film B (2030)/film.mkv", film_id=8, groupe="FAUTIF"))
        langue = c.get("/api/langue").json()
        assert [p["equipe"] for p in langue["propositions"]] == ["FAUTIF"]
        # le bouton : JSON exigé, même origine
        assert c.post("/api/langue/equipes/exclure", content=b"x", headers={"content-type": "text/plain"}).status_code == 415
        assert c.post("/api/langue/equipes/exclure", json={"equipe": "INCONNUE"}).status_code == 409
        r = c.post("/api/langue/equipes/exclure", json={"equipe": "FAUTIF"})
        assert r.status_code == 200 and r.json()["exclues"] == ["FAUTIF"]
        assert equipes_de_condition(radarr.fmt) == ["FAUTIF"]
        assert c.get("/api/langue").json()["propositions"] == []
        assert [e["equipe"] for e in c.get("/api/langue").json()["exclues"]] == ["FAUTIF"]
        copies = list(main.ETAT["cfg"].data.glob("radarr-formats/*.json"))
        assert len(copies) == 1 and NOM_CONDITION_EQUIPES not in copies[0].read_text()     # le format d'avant


@mkv
def test_exclure_refuse_en_lecture_seule(monde, racine):
    poser_film(racine, [("fr-CA", "VFQ")])
    with monde(lecture_seule=True) as c:
        connecter(c)
        assert c.post("/api/langue/equipes/exclure", json={"equipe": "X"}).status_code == 409


# ================================================================ stock

@mkv
def test_stock_lu_et_signale(monde, racine):
    poser_film(racine, [("fr-CA", "VFQ")], dossier="Film A (2030)")
    with monde() as c:
        connecter(c)
        c.post("/api/parcours")
        controleur = main.ETAT["controleur"]
        assert controleur.lire_stock_un_lot() == 4            # 3 films factices (illisibles) + le vrai
        assert controleur.lire_stock_un_lot() == 0            # rien à relire tant que les fichiers ne changent pas
        r = c.get("/api/langue/stock", params={"etat": "vfq"}).json()["films"]
        assert [f["titre"] for f in r] == ["Film A (2030)"]
        stock = c.get("/api/langue").json()["stock"]
        assert stock["vfq"] == 1 and stock["echec"] == 3 and stock["a_lire"] == 0
        assert c.get("/health").json()["vfq_stock"] == 1


# ================================================================ clients réels (adresse, en-têtes)

class Reponse:
    def __init__(self, corps=b"", status=200):
        self._corps, self.status = corps, status

    def read(self, n=-1):
        return self._corps

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_client_radarr_cle_en_entete_jamais_dans_l_adresse():
    vus = []

    def ouvrir(req, timeout):
        vus.append(req)
        return Reponse(b"[]")

    r = Radarr("http://radarr.invalid:7878", "cle-secrete", ouvrir=ouvrir)
    r.marquer_echec(5)
    r.supprimer_fichier(6)
    r.sortie_telechargee(7, "ABC")
    assert [(q.get_method(), q.full_url) for q in vus] == [
        ("POST", "http://radarr.invalid:7878/api/v3/history/failed/5"),
        ("DELETE", "http://radarr.invalid:7878/api/v3/moviefile/6"),
        ("GET", "http://radarr.invalid:7878/api/v3/history/movie?movieId=7&eventType=1")]
    assert all(q.get_header("X-api-key") == "cle-secrete" and "cle-secrete" not in q.full_url for q in vus)


def test_client_bazarr_demande_et_film_inconnu():
    vus = []

    def ouvrir(req, timeout):
        vus.append(req)
        return Reponse(b"", 204)

    Bazarr("http://bazarr.invalid:6767", "cle", ouvrir=ouvrir).demander_sous_titres(7)
    q = vus[0]
    assert q.get_method() == "PATCH" and q.get_header("X-api-key") == "cle"
    assert q.full_url == "http://bazarr.invalid:6767/api/movies/subtitles?radarrid=7&language=fr&forced=False&hi=False"

    class Http404(Exception):
        code = 404

    def introuvable(req, timeout):
        raise Http404()

    with pytest.raises(ErreurBazarr) as e:
        Bazarr("http://b.invalid", "cle", ouvrir=introuvable).demander_sous_titres(7)
    assert e.value.inconnu and "cle" not in str(e.value)
