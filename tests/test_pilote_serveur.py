"""0.7.0, partie serveur du pilote (spécification S0 à S10) : fiche du film, verdict, gestes d'un échec d'analyse,
journal commun, secrets, dossier de données, changelog, contrat 4. Aucun réseau : Radarr et Plex sont les vrais clients
(`app.radarr.Radarr`, `app.plex.Plex`) branchés sur un faux transport. Films, titres et réglages inventés."""
from __future__ import annotations

import dataclasses
import json
import sqlite3
import time
import urllib.parse
from pathlib import Path

import pytest

from app import __version__, analyse, journal as historique, liens, main, maison, radarr as radarr_mod
from app.base import Base
from app.outils import PasDeRpu, delai_selon_taille
from app.plex import Plex
from app.radarr import Radarr
from tests.aides import connecter, demarrer
from tests.test_file import atelier, attendre, corriger, fini  # noqa: F401 — la fixture `atelier` sert au journal des corrections

RACINE_RADARR = "/Films"
RADARR_URL = "http://radarr.test:7878"
PLEX_URL = "http://plex.test:32400"
JETON_RADARR = "cle-radarr-inventee-aaaa1111"
JETON_PLEX = "jeton-plex-invente-bbbb2222"
JETON_BAZARR = "cle-bazarr-inventee-cccc3333"
JETON_WEBHOOK = "webhook-invente-dddd444455556666"
SECRETS = (JETON_RADARR, JETON_PLEX, JETON_BAZARR, JETON_WEBHOOK)


class Reponse:
    def __init__(self, corps, status=200):
        self._corps, self.status = corps, status

    def read(self, n=-1):
        return self._corps

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Reseau:
    """Faux Radarr et faux Plex (JSON écrits d'après leurs API) : note chaque appel, peut tomber en panne."""

    def __init__(self, racine: Path):
        self.racine = racine
        self.radarr_films: list[dict] = []
        self.panne_radarr = False
        self.panne_plex = False
        self.appels_radarr: list[tuple[str, str]] = []
        self.appels_plex: list[str] = []
        self.commandes: list[dict] = []
        self.plex_elements: list[dict] = []          # [{"ratingKey", "file"}]
        self.plex_section = {"key": "1"}
        self.plex_emplacement: str | None = None      # emplacement de la bibliothèque vu par Plex (défaut : la racine de l'appli)
        self.lenteur_plex = 0.0                       # secondes d'attente de chaque réponse de Plex
        self.requetes_radarr: list[str] = []

    def ajouter_film(self, dossier: str, ident=42, slug="film-a-2030"):
        self.radarr_films.append({"id": ident, "titleSlug": slug, "path": f"{RACINE_RADARR}/{dossier}",
                                  "movieFile": {"path": f"{RACINE_RADARR}/{dossier}/{dossier}.mkv"}})

    def radarr(self, req, timeout):
        chemin = urllib.parse.urlparse(req.full_url).path
        self.appels_radarr.append((req.get_method(), chemin))
        self.requetes_radarr.append(req.full_url)
        assert req.get_header("X-api-key") == JETON_RADARR and JETON_RADARR not in req.full_url
        if self.panne_radarr:
            raise OSError("réseau coupé")
        if (req.get_method(), chemin) == ("GET", "/api/v3/movie"):
            return Reponse(json.dumps(self.radarr_films).encode())
        if (req.get_method(), chemin) == ("POST", "/api/v3/command"):
            self.commandes.append(json.loads(req.data))
            return Reponse(b'{"id": 1}')
        raise AssertionError(f"appel Radarr inattendu : {req.get_method()} {chemin}")

    def plex(self, req, timeout):
        adresse = urllib.parse.urlparse(req.full_url)
        self.appels_plex.append(adresse.path)
        assert req.get_header("X-plex-token") == JETON_PLEX and JETON_PLEX not in req.full_url
        if self.lenteur_plex:
            time.sleep(self.lenteur_plex)
        if self.panne_plex:
            raise OSError("réseau coupé")
        if adresse.path == "/":
            return Reponse(json.dumps({"MediaContainer": {"machineIdentifier": "MACHINE123"}}).encode())
        if adresse.path == "/library/sections":
            return Reponse(json.dumps({"MediaContainer": {"Directory": [
                {"key": self.plex_section["key"], "Location": [{"path": self.plex_emplacement or str(self.racine)}]}]}}).encode())
        if adresse.path == f"/library/sections/{self.plex_section['key']}/all":
            return Reponse(json.dumps({"MediaContainer": {"Metadata": [
                {"ratingKey": e["ratingKey"], "Media": [{"Part": [{"file": e["file"]}]}]} for e in self.plex_elements]}}).encode())
        raise AssertionError(f"appel Plex inattendu : {adresse.path}")


@pytest.fixture()
def lancer(tmp_path, racine):
    """lancer(**champs_de_config) -> (client, reseau) ; l'appli tourne avec les vrais clients sur le faux réseau."""
    ouverts = []

    def demarrer_monde(relie=True, **champs):
        reseau = Reseau(racine)
        c = demarrer(tmp_path, racine)
        base_cfg = dict(radarr_racine=RACINE_RADARR, webhook_jeton=JETON_WEBHOOK, bazarr_jeton=JETON_BAZARR,
                        bazarr_url="http://bazarr.test:6767", lecture_seule=False)
        if relie:
            base_cfg.update(radarr_url=RADARR_URL, radarr_jeton=JETON_RADARR, plex_url=PLEX_URL, plex_jeton=JETON_PLEX)
        main.ETAT["cfg"] = dataclasses.replace(main.ETAT["cfg"], **{**base_cfg, **champs})
        if relie:
            main.ETAT["radarr"] = Radarr(RADARR_URL, JETON_RADARR, ouvrir=reseau.radarr)
            main.ETAT["plex"] = Plex(PLEX_URL, JETON_PLEX, ouvrir=reseau.plex)
        c.__enter__()
        ouverts.append(c)
        connecter(c)
        assert c.post("/api/parcours").status_code == 200
        return c, reseau

    yield demarrer_monde
    for c in ouverts:
        c.__exit__(None, None, None)
    main.ETAT.clear()


def poser(titre, etat, raisons=None, **colonnes):
    """Met un film (par son titre de dossier) dans un état de démonstration ; rend son identifiant."""
    base: Base = main.ETAT["base"]
    ident = next(r["id"] for r in base.films(limite=100)[0] if r["titre"] == titre)
    champs = {"etat": etat, "raisons": json.dumps(raisons or ["Raison inventée."], ensure_ascii=False), **colonnes}
    with base.transaction() as c:
        c.execute(f"UPDATE films SET {', '.join(f'{k} = ?' for k in champs)} WHERE id = ?", [*champs.values(), ident])
    return ident


def lignes(c, **params):
    return c.get("/api/journal", params=params).json()["lignes"]


def phrases(c):
    return [x["phrase"] for x in lignes(c)]


def json_(c, chemin, **corps):
    return c.post(chemin, json=corps)


ECHEC_DELAI = ["ErreurOutil: dovi_tool n'a pas fini en 30 min : arrêté."]
ECHEC_ABIME = ["Fichier illisible ou mal formé : à retélécharger. (dovi_tool : Error: Invalid PPS index)"]
EXPORT_L5 = json.dumps({"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 37, "bottom": 37}],
                                         "edits": {"0-99": 0}}})


# ================================================================ S3 : titre affiché dans les listes

def test_liste_sans_fichier_ni_chemin_avec_titre_affiche_verdict_et_ignore(lancer, racine):
    c, _ = lancer()
    poser("Film A (2030)", "echec", ECHEC_DELAI, ignore=1)
    poser("Film B (2030)", "a_verifier", verdict="bande")
    tout = c.get("/api/films").json()
    assert tout["total"] == 3
    for f in tout["films"]:
        assert "fichier" not in f and "chemin" not in f and ".mkv" not in json.dumps(f) and str(racine) not in json.dumps(f)
        assert f["titre_affiche"] == f["titre"] and "tt" not in f["titre_affiche"]
        assert {"verdict", "ignore", "titre_affiche"} <= set(f)
    par = {f["titre"]: f for f in tout["films"]}
    assert par["Film A (2030)"]["ignore"] is True and par["Film B (2030)"]["verdict"] == "bande"
    assert par["Film A (2030)"]["echec"]["cause"] == "delai"
    assert par["Film A (2030)"]["raisons"] == ["dovi_tool n'a pas fini de lire le film en 30 min : l'analyse a été arrêtée."]
    assert [f["titre"] for f in c.get("/api/films?ignores=non").json()["films"]] == ["Film B (2030)", "Autre C (2030)"]
    assert [f["titre"] for f in c.get("/api/films?ignores=oui").json()["films"]] == ["Film A (2030)"]
    assert c.get("/api/films?ignores=peut-etre").status_code == 400


def test_identifiant_imdb_seulement_dans_la_fiche(tmp_path, racine, lancer):
    (racine / "Film Inventé (2031) {imdb-tt7654321}").mkdir()
    (racine / "Film Inventé (2031) {imdb-tt7654321}" / "x.mkv").write_bytes(b"x")
    c, _ = lancer()
    liste = c.get("/api/films?q=Inventé").json()["films"]
    assert liste[0]["titre_affiche"] == "Film Inventé (2031)" and "tt7654321" not in json.dumps({**liste[0], "titre": ""})
    fiche = c.get(f"/api/films/{liste[0]['id']}").json()
    assert (fiche["titre"], fiche["annee"], fiche["imdb"], fiche["fichier"]) == ("Film Inventé", 2031, "tt7654321", "x.mkv")
    assert fiche["dossier"] == "Film Inventé (2031) {imdb-tt7654321}"


# ================================================================ S4 : fiche du film

CLES_FICHE = {"id", "titre", "annee", "imdb", "titre_affiche", "fichier", "dossier", "taille", "etat", "libelle", "raisons",
              "echec", "consigne", "profil", "compat", "largeur", "hauteur", "codec", "images", "duree_s", "analyse_le",
              "zones_l5", "verdict", "verdict_le", "ignore", "vu_projecteur", "signature", "en_file", "file_position",
              "liens", "historique", "gestes"}


def test_fiche_inconnue_404_et_forme_complete(lancer):
    c, _ = lancer()
    assert c.get("/api/films/9999").status_code == 404
    ident = poser("Film A (2030)", "a_verifier", ["Dolby Vision profil 8.6 : seul le 8.1 est analysé, à vérifier à la main."],
                  profil=8, compat=6, largeur=3840, hauteur=2160, codec="hevc", images=100, plages_l5=EXPORT_L5,
                  duree_s=12.5, analyse_le="2026-12-20T10:00:00+01:00")
    f = c.get(f"/api/films/{ident}").json()
    assert set(f) == CLES_FICHE
    assert (f["titre"], f["annee"], f["imdb"], f["titre_affiche"]) == ("Film A", 2030, None, "Film A (2030)")
    assert (f["fichier"], f["dossier"], f["taille"]) == ("Film A (2030).mkv", "Film A (2030)", 10)
    assert (f["etat"], f["libelle"], f["profil"], f["compat"], f["largeur"], f["hauteur"]) == ("a_verifier", "À vérifier", "8.6", 6, 3840, 2160)
    assert f["consigne"].startswith("Lance le film au Valerion") and f["consigne"].endswith("Profil Dolby Vision 8.6 : l'appli ne mesure que le 8.1.")
    assert f["zones_l5"] == [{"haut": 37, "bas": 37, "gauche": 0, "droite": 0, "images": 100, "libelle": "Haut 37 px, bas 37 px"}]
    assert f["liens"] == {"radarr": None, "plex": None} and f["en_file"] is False and f["historique"] == []
    assert [g["id"] for g in f["gestes"]] == ["verdict_bon", "verdict_bande", "ignorer"]
    assert str(Path(f["fichier"]).parent) == "." and "/" not in f["dossier"]
    ok = c.get(f"/api/films/{poser('Film B (2030)', 'correct')}").json()
    assert ok["consigne"] is None and ok["gestes"] == [] and ok["echec"] is None


def test_fiche_d_un_echec_phrase_detail_et_gestes_dans_l_ordre(lancer):
    c, _ = lancer()
    delai = c.get(f"/api/films/{poser('Film A (2030)', 'echec', ECHEC_DELAI)}").json()
    assert delai["raisons"] == ["dovi_tool n'a pas fini de lire le film en 30 min : l'analyse a été arrêtée."]
    assert delai["echec"] == {"phrase": delai["raisons"][0], "detail": ECHEC_DELAI[0], "cause": "delai"}
    assert [g["id"] for g in delai["gestes"]] == ["relancer_plus", "relancer", "retelecharger", "ignorer"]
    abime = c.get(f"/api/films/{poser('Film B (2030)', 'echec', ECHEC_ABIME)}").json()
    assert abime["echec"]["phrase"] == "dovi_tool n'a pas pu lire le flux vidéo (fichier probablement abîmé)."
    assert abime["echec"]["detail"] == ECHEC_ABIME[0] and abime["echec"]["cause"] == "illisible"
    assert [g["id"] for g in abime["gestes"]] == ["retelecharger", "relancer", "ignorer"]
    autre = c.get(f"/api/films/{poser('Autre C (2030)', 'echec', ['OSError: Input/output error'])}").json()
    assert [g["id"] for g in autre["gestes"]] == ["relancer", "relancer_plus", "retelecharger", "ignorer"]


def test_liens_radarr_et_plex_gardes_dix_minutes(lancer, racine):
    c, r = lancer()
    chemin = racine / "Film A (2030)" / "Film A (2030).mkv"
    r.ajouter_film("Film A (2030)", ident=42, slug="film-a-2030")
    r.plex_elements = [{"ratingKey": "555", "file": str(chemin)}]
    ident = poser("Film A (2030)", "correct")
    f = c.get(f"/api/films/{ident}").json()
    assert f["liens"]["radarr"] == f"{RADARR_URL}/movie/film-a-2030"
    assert f["liens"]["plex"] == f"{PLEX_URL}/web/index.html#!/server/MACHINE123/details?key=%2Flibrary%2Fmetadata%2F555"
    c.get(f"/api/films/{ident}")
    assert r.appels_radarr.count(("GET", "/api/v3/movie")) == 1                       # liste gardée
    assert r.appels_plex.count("/library/sections/1/all") == 1
    assert all(m == "GET" for m, _ in r.appels_radarr)                                  # la fiche n'écrit jamais chez Radarr
    # un autre film que Radarr ne connaît pas, et que Plex n'a pas : null, pas d'erreur
    autre = c.get(f"/api/films/{poser('Film B (2030)', 'correct')}").json()
    assert autre["liens"] == {"radarr": None, "plex": None}


def test_plex_n_est_lie_que_si_le_chemin_du_fichier_correspond(lancer, racine):
    c, r = lancer()
    r.plex_elements = [{"ratingKey": "555", "file": "/ailleurs/Film A (2030)/Film A (2030).mkv"}]
    f = c.get(f"/api/films/{poser('Film A (2030)', 'correct')}").json()
    assert f["liens"]["plex"] is None


def test_services_en_panne_ou_non_relies_liens_nuls_jamais_d_erreur(lancer, racine):
    c, r = lancer()
    r.ajouter_film("Film A (2030)")
    r.panne_radarr = r.panne_plex = True
    ident = poser("Film A (2030)", "correct")
    f = c.get(f"/api/films/{ident}")
    assert f.status_code == 200 and f.json()["liens"] == {"radarr": None, "plex": None}
    nb = len(r.appels_radarr), len(r.appels_plex)
    assert c.get(f"/api/films/{ident}").status_code == 200
    assert (len(r.appels_radarr), len(r.appels_plex)) == nb                             # l'échec est gardé : pas d'attente répétée
    main.ETAT["annuaire"].oublier()
    r.panne_radarr = r.panne_plex = False
    assert c.get(f"/api/films/{ident}").json()["liens"]["radarr"] is not None
    # services non reliés (Radarr et Plex sans adresse)
    main.ETAT["radarr"] = Radarr("", "")
    main.ETAT["plex"] = Plex("", "")
    main.ETAT["annuaire"].oublier()
    assert c.get(f"/api/films/{ident}").json()["liens"] == {"radarr": None, "plex": None}


def test_historique_du_film_vingt_lignes_au_plus(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "echec", ECHEC_DELAI)
    for _ in range(25):
        assert json_(c, f"/api/films/{ident}/relancer", plus_de_temps=False).status_code == 200
        poser("Film A (2030)", "echec", ECHEC_DELAI)
    poser("Film B (2030)", "echec", ECHEC_DELAI)
    json_(c, f"/api/films/{poser('Film B (2030)', 'echec', ECHEC_DELAI)}/relancer", plus_de_temps=True)
    h = c.get(f"/api/films/{ident}").json()["historique"]
    assert len(h) == 20 and all("Film A" in x["phrase"] for x in h)
    assert set(h[0]) == {"id", "le", "phrase", "origine", "annulable", "annulee", "detail"} and h[0]["origine"] == "ecran"


# ================================================================ S5 : consigne dans la liste et la fiche

def test_consigne_a_verifier_suit_la_raison(lancer):
    c, _ = lancer()
    mesure = c.get(f"/api/films/{poser('Film A (2030)', 'a_verifier', ['Plein cadre (3840×2160) ...', 'Mesure des bandes impossible (2 mesure(s)) : x.'], profil=8, compat=1)}").json()
    assert mesure["consigne"].endswith("La mesure des bandes n'a pas pu trancher.")
    seule = c.get(f"/api/films/{poser('Film B (2030)', 'a_verifier', ['Raison que personne ne connaît.'], profil=8, compat=1)}").json()
    assert seule["consigne"] == ("Lance le film au Valerion en Dolby Vision et regarde s'il y a une bande noire ou grise en haut ou "
                                 "en bas, ou une image décalée ; compare en HDR10.")


# ================================================================ S6 : verdict

def test_verdict_bon_sort_d_a_traiter_et_s_annule(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "a_verifier", ["Dolby Vision profil 8.6 : à vérifier."], profil=8, compat=6)
    assert c.get("/api/resume").json()["a_traiter"]["a_verifier"] == 1
    r = json_(c, f"/api/films/{ident}/verdict", verdict="bon")
    assert r.status_code == 200 and r.json()["etat"] == "correct" and r.json()["verdict"] == "bon"
    f = c.get(f"/api/films/{ident}").json()
    assert (f["etat"], f["verdict"]) == ("correct", "bon") and f["verdict_le"]
    assert f["raisons"] == [f"Vérifié à l'image le {historique.date_courte(f['verdict_le'])} : pas de bande."]
    assert f["consigne"] is None and f["gestes"] == []
    assert c.get("/api/resume").json()["a_traiter"]["a_verifier"] == 0
    assert c.get("/api/maison/a-traiter").json()["total"] == 0
    ligne = lignes(c)[0]
    assert ligne["annulable"] is True and "Verdict" in ligne["phrase"] and "Film A (2030)" in ligne["phrase"]
    assert ligne["id"] in [h["id"] for h in f["historique"]]
    ok = c.post(f"/api/journal/{ligne['id']}/annuler")
    assert ok.status_code == 200
    f = c.get(f"/api/films/{ident}").json()
    assert (f["etat"], f["verdict"], f["verdict_le"]) == ("a_verifier", None, None)
    assert f["raisons"] == ["Dolby Vision profil 8.6 : à vérifier."]
    assert c.get("/api/resume").json()["a_traiter"]["a_verifier"] == 1
    assert c.post(f"/api/journal/{ligne['id']}/annuler").status_code == 409            # déjà annulé


def test_verdict_bande_reste_a_traiter_signale(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "a_verifier", ["Dolby Vision profil 8.6 : à vérifier."], profil=8, compat=6)
    r = json_(c, f"/api/films/{ident}/verdict", verdict="bande")
    assert r.status_code == 200 and r.json()["etat"] == "a_verifier"
    f = c.get(f"/api/films/{ident}").json()
    assert (f["etat"], f["verdict"]) == ("a_verifier", "bande")
    assert f["raisons"] == ["Dolby Vision profil 8.6 : à vérifier.",
                            "Bande visible au projecteur : profil non 8.1, pas corrigeable par l'appli."]
    assert [g["id"] for g in f["gestes"]] == ["verdict_bon", "ignorer"]
    assert c.get("/api/resume").json()["a_traiter"]["a_verifier"] == 1                  # reste dans À traiter
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bande").json()["deja"] is True
    assert len([p for p in phrases(c) if p.startswith("Verdict")]) == 1                # pas de doublon au journal
    # un changement d'avis : « bon » remplace la phrase de bande
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bon").status_code == 200
    assert c.get(f"/api/films/{ident}").json()["etat"] == "correct"
    # annuler « bon » rend l'état « bande » d'avant, puis annuler « bande » rend l'état d'origine
    bon, bande = [x for x in lignes(c) if x["phrase"].startswith("Verdict")][:2]
    assert c.post(f"/api/journal/{bon['id']}/annuler").status_code == 200
    assert c.get(f"/api/films/{ident}").json()["verdict"] == "bande"
    assert c.post(f"/api/journal/{bande['id']}/annuler").status_code == 200
    f = c.get(f"/api/films/{ident}").json()
    assert (f["verdict"], f["raisons"]) == (None, ["Dolby Vision profil 8.6 : à vérifier."])


def test_annuler_un_premier_verdict_demande_un_appui_maintenu(lancer):
    """Le premier verdict est une saisie qui n'existait pas : l'annuler l'efface. Un changement d'avis, non."""
    c, _ = lancer()
    ident = poser("Film A (2030)", "a_verifier", ["Dolby Vision profil 8.6 : à vérifier."], profil=8, compat=6)
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bande").status_code == 200
    assert lignes(c)[0]["maintenir"] is True
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bon").status_code == 200
    assert not lignes(c)[0].get("maintenir")                              # « bande » → « bon » : l'ancienne valeur revient


def test_verdict_refus_et_annulation_seulement_si_inchange(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "correct")
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bon").status_code == 409
    assert json_(c, "/api/films/9999/verdict", verdict="bon").status_code == 404
    verifier = poser("Film B (2030)", "a_verifier")
    assert json_(c, f"/api/films/{verifier}/verdict", verdict="peut-être").status_code == 400
    assert json_(c, f"/api/films/{verifier}/verdict").status_code == 400
    assert c.post(f"/api/films/{verifier}/verdict", content=b"verdict=bon").status_code == 415
    assert json_(c, f"/api/films/{verifier}/verdict", verdict="bon").status_code == 200
    ligne = lignes(c)[0]
    # le film est analysé à nouveau (fichier changé) entre-temps : annuler ne touche à rien
    with main.ETAT["base"].transaction() as t:
        t.execute("UPDATE films SET mtime_ns = mtime_ns + 1 WHERE id = ?", (verifier,))
    r = c.post(f"/api/journal/{ligne['id']}/annuler")
    assert r.status_code == 409 and "changé" in r.json()["detail"]
    assert c.get(f"/api/films/{verifier}").json()["etat"] == "correct"


def test_verdict_permis_en_lecture_seule(lancer):
    c, _ = lancer(lecture_seule=True)
    ident = poser("Film A (2030)", "a_verifier")
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bon").status_code == 200
    assert c.post(f"/api/journal/{lignes(c)[0]['id']}/annuler").status_code == 200       # l'annulation aussi


def test_une_nouvelle_analyse_garde_le_verdict_tant_que_le_fichier_est_le_meme(lancer):
    """U11 : le verdict vaut tant que la signature du fichier ne change pas, remise en file par les règles comprise."""
    c, _ = lancer()
    base = main.ETAT["base"]
    # « bande » : une remise en file par version des règles ne l'efface pas, la nouvelle analyse la signale encore
    ident = poser("Film A (2030)", "a_verifier", ["x"], verdict="bande", verdict_le="2026-12-20T10:00:00+01:00", profil=8, compat=6)
    base.ecrire_meta("version_regles", "1")
    assert base.appliquer_version_regles(2) >= 1
    f = base.film(ident)
    assert (f["etat"], f["verdict"], f["verdict_le"]) == ("en_attente", "bande", "2026-12-20T10:00:00+01:00")
    poser("Film A (2030)", "en_cours", delai_x=3, ignore=1)
    f = base.film(ident)
    assert base.enregistrer_resultat(ident, f["taille"], f["mtime_ns"], {"etat": "a_verifier", "raisons": ["Nouvelle raison."],
                                                                          "profil": 8, "compat": 6})
    f = base.film(ident)
    assert (f["etat"], f["verdict"], f["delai_x"], f["ignore"]) == ("a_verifier", "bande", 1, 1)
    assert json.loads(f["raisons"]) == ["Nouvelle raison.", "Bande visible au projecteur : profil non 8.1, pas corrigeable par l'appli."]
    # « bon » : une analyse qui dit encore « à vérifier » ne remet pas le film dans À traiter
    poser("Film B (2030)", "en_cours", verdict="bon", verdict_le="2026-12-20T10:00:00+01:00", ignore=1)
    b = base.film(next(r["id"] for r in base.films(limite=50)[0] if r["titre"] == "Film B (2030)"))
    assert base.enregistrer_resultat(b["id"], b["taille"], b["mtime_ns"], {"etat": "a_verifier", "raisons": ["Autre."]})
    b = base.film(b["id"])
    assert (b["etat"], b["verdict"], b["ignore"]) == ("correct", "bon", 0)
    assert json.loads(b["raisons"]) == ["Vérifié à l'image le 20 déc. 2026 : pas de bande."]
    # une analyse qui conclut autre chose : le verdict ne dit plus rien
    poser("Autre C (2030)", "en_cours", verdict="bon", verdict_le="2026-12-20T10:00:00+01:00")
    a = base.film(next(r["id"] for r in base.films(limite=50)[0] if r["titre"] == "Autre C (2030)"))
    assert base.enregistrer_resultat(a["id"], a["taille"], a["mtime_ns"], {"etat": "a_corriger", "raisons": ["Recadré."]})
    assert base.film(a["id"])["verdict"] is None
    # le fichier change (signature) : le verdict tombe
    f = base.film(ident)
    base.synchroniser({f["chemin"]: (f["taille"] + 1, f["mtime_ns"], "Film A (2030)")}, retirer=False)
    assert (base.film(ident)["verdict"], base.film(ident)["verdict_le"]) == (None, None)


# ================================================================ S7 : gestes sur un échec d'analyse

def test_relancer_remet_en_attente_avec_ou_sans_plus_de_temps(lancer, monkeypatch):
    c, _ = lancer()
    base = main.ETAT["base"]
    poser("Film B (2030)", "correct")
    poser("Autre C (2030)", "correct")                          # seul le film relancé attend l'analyse
    ident = poser("Film A (2030)", "echec", ECHEC_DELAI)
    assert json_(c, f"/api/films/{ident}/relancer", plus_de_temps=False).json() == {"ok": True, "etat": "en_attente", "plus_de_temps": False}
    assert (base.film(ident)["etat"], base.film(ident)["delai_x"]) == ("en_attente", 1)
    assert c.get("/api/resume").json()["a_traiter"]["echec"] == 0
    poser("Film A (2030)", "echec", ECHEC_DELAI)
    assert json_(c, f"/api/films/{ident}/relancer", plus_de_temps=True).status_code == 200
    assert base.film(ident)["delai_x"] == 3
    vus = []
    monkeypatch.setattr(analyse, "analyser", lambda chemin, data, delai_x=1: vus.append(delai_x) or
                        {"etat": "correct", "raisons": ["Bon."]})
    main.ETAT["moteur"].en_pause = lambda: False
    assert main.ETAT["moteur"]._analyser_suivant() is True
    assert vus == [3] and base.film(ident)["delai_x"] == 1 and base.film(ident)["etat"] == "correct"      # remis à 1 après l'analyse
    textes = phrases(c)
    assert "Analyse de « Film A (2030) » relancée." in textes and "Analyse de « Film A (2030) » relancée avec plus de temps." in textes


def test_relancer_refuse_un_film_qui_n_est_pas_en_echec(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "correct")
    assert json_(c, f"/api/films/{ident}/relancer", plus_de_temps=False).status_code == 409
    assert json_(c, "/api/films/9999/relancer", plus_de_temps=False).status_code == 404
    echec = poser("Film B (2030)", "echec", ECHEC_DELAI)
    assert json_(c, f"/api/films/{echec}/relancer", plus_de_temps="oui").status_code == 400


def test_delai_plus_de_temps_triple_avec_plafond_de_dix_huit_heures(tmp_path, monkeypatch):
    assert delai_selon_taille(1024 ** 3) == 1800.0 and delai_selon_taille(1024 ** 3, 3) == 5400.0
    assert delai_selon_taille(200 * 1024 ** 3) == 6 * 3600 and delai_selon_taille(200 * 1024 ** 3, 3) == 18 * 3600
    film = tmp_path / "x.mkv"
    film.write_bytes(b"x" * 100)
    vus = []

    def faux_extraire(chemin, travail, delai=None):
        vus.append(delai)
        raise PasDeRpu("Aucune RPU.")

    monkeypatch.setattr(analyse, "sonder_video", lambda f: {"codec": "hevc", "largeur": 3840, "hauteur": 2160,
                                                              "dv": {"profil": 8, "compat": 1, "el": False}})
    monkeypatch.setattr(analyse, "extraire_l5", faux_extraire)
    assert analyse.analyser(film, tmp_path / "d")["etat"] == "sans_dv"
    assert analyse.analyser(film, tmp_path / "d", delai_x=3)["etat"] == "sans_dv"
    assert vus == [None, 5400.0]


def test_ignorer_sort_des_nombres_d_a_traiter_et_reste_dans_la_salle(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "echec", ECHEC_DELAI)
    poser("Film B (2030)", "a_verifier")
    assert c.get("/api/resume").json()["a_traiter"] == {"a_corriger": 0, "echec_correction": 0, "a_verifier": 1, "echec": 1,
                                                        "ignores": 0, "originaux_a_remettre": 0}
    assert json_(c, f"/api/films/{ident}/ignorer", ignore=True).json() == {"ok": True, "ignore": True}
    resume = c.get("/api/resume").json()
    assert resume["a_traiter"]["echec"] == 0 and resume["a_traiter"]["ignores"] == 1
    assert resume["compteurs"]["echec"] == 1                                              # le stock de la Salle compte tout
    nombres = {t["id"]: t["nombre"] for t in c.get("/api/maison/a-traiter").json()["tuiles"]}
    assert nombres["echec-analyse"] == 0 and nombres["a-verifier"] == 1                    # contrat 4 : même calcul
    assert c.get("/health").json()["a_verifier"] == 1
    assert ident in [f["id"] for f in c.get("/api/films?etat=echec").json()["films"]]      # toujours dans la liste de la Salle
    f = c.get(f"/api/films/{ident}").json()
    assert f["ignore"] is True and [g["id"] for g in f["gestes"]][-1] == "ne_plus_ignorer"
    ligne = lignes(c)[0]
    assert ligne["annulable"] is True and ligne["phrase"] == "« Film A (2030) » ignoré : il ne compte plus dans À traiter."
    assert json_(c, f"/api/films/{ident}/ignorer", ignore=True).json()["deja"] is True
    assert c.post(f"/api/journal/{ligne['id']}/annuler").status_code == 200
    assert c.get("/api/resume").json()["a_traiter"]["echec"] == 1
    assert json_(c, f"/api/films/{ident}/ignorer", ignore=True).status_code == 200
    assert json_(c, f"/api/films/{ident}/ignorer", ignore=False).json() == {"ok": True, "ignore": False}
    assert "« Film A (2030) » n'est plus ignoré." in phrases(c)


def test_ignorer_refuse_et_annulation_seulement_si_inchange(lancer):
    c, _ = lancer()
    assert json_(c, f"/api/films/{poser('Film A (2030)', 'correct')}/ignorer", ignore=True).status_code == 409
    assert json_(c, "/api/films/9999/ignorer", ignore=True).status_code == 404
    ident = poser("Film B (2030)", "echec", ECHEC_DELAI)
    assert json_(c, f"/api/films/{ident}/ignorer", ignore="oui").status_code == 400
    json_(c, f"/api/films/{ident}/ignorer", ignore=True)
    ligne = lignes(c)[0]
    poser("Film B (2030)", "echec", ECHEC_DELAI, ignore=0)                                  # quelqu'un l'a déjà remis à traiter
    r = c.post(f"/api/journal/{ligne['id']}/annuler")
    assert r.status_code == 409 and "changé" in r.json()["detail"]


def test_un_ignore_est_garde_si_l_echec_dure_et_perdu_si_le_film_est_bon(lancer):
    c, _ = lancer()
    base = main.ETAT["base"]
    ident = poser("Film A (2030)", "en_cours", ignore=1)
    film = base.film(ident)
    base.enregistrer_resultat(ident, film["taille"], film["mtime_ns"], {"etat": "echec", "raisons": ["OSError: x"]})
    assert base.film(ident)["ignore"] == 1                                                 # « Relancer le parcours » ne le ressort pas
    poser("Film A (2030)", "en_cours")
    film = base.film(ident)
    base.enregistrer_resultat(ident, film["taille"], film["mtime_ns"], {"etat": "correct", "raisons": ["Bon."]})
    assert base.film(ident)["ignore"] == 0


def test_retelecharger_lance_une_recherche_sans_rien_supprimer(lancer, racine):
    c, r = lancer()
    r.ajouter_film("Film A (2030)", ident=42)
    ident = poser("Film A (2030)", "echec", ECHEC_ABIME)
    rep = json_(c, f"/api/films/{ident}/retelecharger")
    assert rep.status_code == 200 and rep.json()["ok"] is True and rep.json()["message"] == main.MESSAGE_RETELECHARGER
    assert r.commandes == [{"name": "MoviesSearch", "movieIds": [42]}]
    assert {m for m, _ in r.appels_radarr} <= {"GET", "POST"} and ("POST", "/api/v3/command") in r.appels_radarr
    assert c.get(f"/api/films/{ident}").json()["etat"] == "echec"                          # le film reste en échec
    assert (racine / "Film A (2030)" / "Film A (2030).mkv").exists()
    assert lignes(c)[0]["phrase"] == "Recherche de remplacement lancée dans Radarr pour « Film A (2030) »."
    assert lignes(c)[0]["annulable"] is False and lignes(c)[0]["origine"] == "ecran"


def test_retelecharger_refus(lancer):
    c, r = lancer(lecture_seule=True)
    r.ajouter_film("Film A (2030)")
    ident = poser("Film A (2030)", "echec", ECHEC_ABIME)
    rep = json_(c, f"/api/films/{ident}/retelecharger")
    assert rep.status_code == 409 and rep.json()["detail"] == "Mode lecture seule : rien n'est écrit dans Radarr."
    assert r.commandes == [] and not [p for p in phrases(c) if "Recherche" in p]          # le refus arrive avant toute trace
    assert json_(c, "/api/films/9999/retelecharger").status_code == 404


def test_retelecharger_radarr_pas_relie_inconnu_ou_en_panne(lancer):
    c, r = lancer(relie=False)
    ident = poser("Film A (2030)", "echec", ECHEC_ABIME)
    rep = json_(c, f"/api/films/{ident}/retelecharger")
    assert rep.status_code == 409 and "Radarr n'est pas relié" in rep.json()["detail"]
    # relié mais ne connaît pas le film
    main.ETAT["radarr"] = Radarr(RADARR_URL, JETON_RADARR, ouvrir=r.radarr)
    r.ajouter_film("Un autre film (1999)", ident=7)
    rep = json_(c, f"/api/films/{ident}/retelecharger")
    assert rep.status_code == 404 and "Radarr ne connaît pas ce film" in rep.json()["detail"] and r.commandes == []
    # film importé depuis moins de 10 min : la liste est relue pour « Retélécharger »
    r.ajouter_film("Film A (2030)", ident=42)
    assert json_(c, f"/api/films/{ident}/retelecharger").status_code == 200
    # Radarr en panne
    r.panne_radarr = True
    rep = json_(c, f"/api/films/{ident}/retelecharger")
    assert rep.status_code == 503 and JETON_RADARR not in rep.text and "Radarr" in rep.json()["detail"]


# ================================================================ S8 : vus au projecteur

def test_phrase_des_vus_dans_le_resume(lancer):
    c, _ = lancer()
    assert c.get("/api/resume").json()["corrections"]["vus_phrase"] == (
        "Films corrigés vérifiés au projecteur : 0 sur 10. À 10, la correction en continu (palier 3) pourra être essayée.")
    for t in ("Film A (2030)", "Film B (2030)", "Autre C (2030)"):
        poser(t, "corrige", vu_projecteur="2026-12-20T10:00:00+01:00")
    assert c.get("/api/resume").json()["corrections"]["vus_phrase"].startswith("Films corrigés vérifiés au projecteur : 3 sur 10.")


# ================================================================ S9 : contrat 4 et dossier de données

def test_contrat_4_sans_ignores_et_tuile_donnees(lancer, monkeypatch):
    c, _ = lancer()
    monkeypatch.setenv("ANNEAU_CLE", "cle-anneau-de-test-1234567890")
    poser("Film A (2030)", "echec", ECHEC_DELAI)
    poser("Film B (2030)", "a_verifier", ignore=1)
    main.A_TRAITER.oublier()
    nombres = {t["id"]: t["nombre"] for t in c.get("/api/maison/a-traiter").json()["tuiles"]}
    assert nombres["echec-analyse"] == 1 and nombres["a-verifier"] == 0 and "donnees" not in nombres
    assert c.get("/api/etat").json() == {"donnees_ecriture": True, "lecture_seule": False, "origine_lecture_seule": "réglage par défaut"}   # lecture seule : voir lancer()
    monkeypatch.setattr(main, "_inscriptible", lambda dossier: False)
    with pytest.raises(OSError):
        main.verifier_donnees()
    assert c.get("/api/etat").json()["donnees_ecriture"] is False
    corps = c.get("/api/maison/a-traiter").json()
    donnees = [t for t in corps["tuiles"] if t["id"] == "donnees"]
    assert donnees == [{"id": "donnees", "nom": "Dossier de données", "nombre": 1, "lien": "#/a-traiter?tuile=donnees"}]
    assert c.get("/api/resume").json()["donnees_ecriture"] is False
    monkeypatch.setattr(main, "_inscriptible", lambda dossier: True)
    assert main.verifier_donnees() is True
    assert "donnees" not in {t["id"] for t in c.get("/api/maison/a-traiter").json()["tuiles"]}


def test_essai_d_ecriture_au_demarrage_et_chaque_heure(lancer, tmp_path):
    c, _ = lancer()
    assert main.ETAT["donnees_ecriture"] is True
    assert not (tmp_path / "donnees" / ".essai-ecriture").exists()
    assert any(t["nom"] == "ecriture-du-dossier" for t in c.get("/health").json()["taches"])
    assert c.post("/api/essai-ecriture").status_code in (404, 405) and c.get("/api/essai-ecriture").status_code == 404   # plus de fichier témoin


def test_la_boucle_d_une_heure_relance_l_essai(lancer, monkeypatch):
    import asyncio
    lancer()
    appels, attentes = [], []

    async def dormir(s):
        attentes.append(s)

    monkeypatch.setattr(main, "verifier_donnees", lambda: appels.append(1) or True)
    asyncio.run(main.surveiller_donnees(dormir=dormir, tours=2))
    assert attentes == [3600, 3600] and len(appels) == 2


# ================================================================ S0 : socle 0.17.1

def test_sante_changelog_et_fichiers_communs(lancer):
    c, _ = lancer()
    s = c.get("/health").json()
    assert s["version"] == __version__ and s["version_socle"] == maison.VERSION_SOCLE
    assert s["fichiers_communs"]["maison"] == {"version_socle": maison.VERSION_SOCLE, "retouche": False}
    assert s["fichiers_communs"]["journal"] == {"version_socle": maison.VERSION_SOCLE, "retouche": False}
    log = c.get("/api/changelog").json()
    assert log["version"] == __version__ and 1 <= len(log["versions"]) <= 10 and log["versions"][0]["version"] == __version__
    assert set(log["versions"][0]) == {"version", "date", "titre", "texte"} and log["versions"][0]["texte"].strip()
    c.cookies.clear()
    assert c.get("/api/changelog").status_code == 401 and c.get("/api/etat").status_code == 401 and c.get("/api/journal").status_code == 401


def test_le_dockerfile_copie_le_changelog_dans_l_image():
    racine = Path(__file__).resolve().parent.parent
    assert "COPY CHANGELOG.md ./CHANGELOG.md" in (racine / "Dockerfile").read_text()
    assert main.CHANGELOG == racine / "CHANGELOG.md" and main.CHANGELOG.is_file()


def test_reglages_avec_noms_journal_et_annulation(lancer):
    c, _ = lancer()
    assert c.get("/api/reglages").json() == {"reglages": {"corriger_auto": False}, "noms": {"corriger_auto": "Correction automatique"}}
    assert c.put("/api/reglages", json={"corriger_auto": True}).json() == {"reglages": {"corriger_auto": True}}
    ligne = lignes(c)[0]
    assert ligne["phrase"] == "Réglage modifié : Correction automatique" and ligne["annulable"] is True and ligne["origine"] == "ecran"
    assert c.put("/api/reglages", json={"corriger_auto": "pas un booléen"}).status_code == 400
    assert c.post(f"/api/journal/{ligne['id']}/annuler").status_code == 200
    assert c.get("/api/reglages").json()["reglages"] == {"corriger_auto": False}
    # annuler refusé si le réglage a changé depuis
    c.put("/api/reglages", json={"corriger_auto": True})
    ligne = lignes(c)[0]
    c.put("/api/reglages", json={"corriger_auto": False})
    c.put("/api/reglages", json={"corriger_auto": True})
    r = c.post(f"/api/journal/{lignes(c)[1]['id']}/annuler")
    assert r.status_code == 409 and "a changé depuis" in r.json()["detail"]
    assert main.REGLAGES_SECRETS == () and main.EXCLUS_SAUVEGARDE == ()


def test_restauration_notee_et_annulable(lancer):
    c, _ = lancer()
    main.ETAT["lire_anneau"] = lambda *a, **k: {"version": "0.6.0", "reglages": {"corriger_auto": True}, "dates": ["2026-12-19"]}
    assert c.get("/api/restaurer?le=2026-12-19").json()["differences"] == [{"cle": "corriger_auto", "actuel": False, "sauve": True}]
    assert c.get("/api/restaurer?le=2026-13-45").status_code == 400
    r = c.post("/api/restaurer", json={"le": "2026-12-19"}).json()
    assert r["appliques"] == ["corriger_auto"] and r["reglages"] == {"corriger_auto": True}
    ligne = lignes(c)[0]
    assert ligne["phrase"] == "Réglages restaurés depuis la sauvegarde du 19 déc. 2026 : Correction automatique"
    assert ligne["annulable"] is True
    assert c.post(f"/api/journal/{ligne['id']}/annuler").status_code == 200
    assert c.get("/api/reglages").json()["reglages"] == {"corriger_auto": False}


# ================================================================ S1 : aucun secret dans l'API

def test_secrets_jamais_dans_l_api(lancer, racine):
    c, r = lancer()
    r.ajouter_film("Film A (2030)")
    ident = poser("Film A (2030)", "echec", ECHEC_ABIME)
    json_(c, f"/api/films/{ident}/retelecharger")
    c.put("/api/reglages", json={"corriger_auto": True})
    main.ETAT["lire_anneau"] = lambda *a, **k: {"version": "0.6.0", "reglages": {"corriger_auto": False}, "dates": ["2026-12-19"]}
    chemins = ["/api/reglages", "/api/resume", "/api/films", f"/api/films/{ident}", "/api/journal", "/api/journal?origine=ecran",
               "/api/etat", "/api/changelog", "/api/langue", "/api/langue/controles", "/api/langue/stock", "/api/corrections",
               "/api/maison/services", "/api/maison/a-traiter", "/api/session", "/api/restaurer", "/api/restaurer?le=2026-12-19"]
    for chemin in chemins:
        rep = c.get(chemin)
        assert rep.status_code == 200, chemin
        for secret in SECRETS:
            assert secret not in rep.text, (chemin, "valeur d'un secret")
    c.cookies.clear()
    sante = c.get("/health")
    assert all(s not in sante.text for s in SECRETS)
    main.ETAT["lire_anneau"] = None
    assert not any(s in json.dumps(main.ETAT["reglages"].tout()) for s in SECRETS)        # pas même dans reglages.json


# ================================================================ S2 : journal commun

def ajouter_correction(base, i, titre, etat, msg, plex=None):
    with base.transaction() as t:
        t.execute("INSERT INTO corrections (film_id, titre, chemin, debut, fin, etat, etape, message, duree_s, plex) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (i, titre, f"/film/{i}.mkv", f"2026-12-1{i}T10:00:00+01:00", f"2026-12-1{i}T11:00:00+01:00", etat, "terminé",
                   msg, 3600.0, plex))


def test_migration_sans_perte_une_cle_par_correction(tmp_path, racine, lancer):
    donnees = tmp_path / "donnees"
    base = Base(donnees / "projectionniste.db")                         # une base 0.6.0 avec son journal des corrections
    ajouter_correction(base, 1, "Film A (2030)", "fait", None, "Plex actualisé (bibliothèque 1).")
    ajouter_correction(base, 2, "Film B (2030) (tt1234567)", "echec", "Contrôle rouge : simulé.")
    ajouter_correction(base, 3, "Autre C (2030)", "a_verifier", "Plex muet.")
    base.fermer()
    c, _ = lancer()
    migrees = [x for x in lignes(c) if x["origine"] == "ecran" and x["phrase"].startswith(("Corrigé", "Échec", "Correction de"))]
    textes = {x["phrase"] for x in migrees}
    assert "Corrigé : « Film A (2030) »." in textes
    assert "Échec : la correction de « Film B (2030) » a été refusée. Contrôle rouge : simulé." in textes
    assert "Correction de « Autre C (2030) » arrêtée, à vérifier : Plex muet." in textes
    assert "tt1234567" not in json.dumps(migrees) and "/film/" not in json.dumps(migrees)            # ni identifiant ni chemin
    assert len(migrees) == 3 and all(x["annulable"] is False for x in migrees)
    # U13 : le message n'est pas redit dans le détail quand la phrase le dit déjà
    echec = next(x for x in migrees if "Film B" in x["phrase"])
    assert "Contrôle rouge" not in (echec["detail"] or "") and echec["detail"] == "Durée : 60 min ; Étape : terminé"
    assert "Plex actualisé" in next(x for x in migrees if "Film A" in x["phrase"])["detail"]
    assert c.post(f"/api/journal/{migrees[0]['id']}/annuler").status_code == 409
    total = c.get("/api/journal").json()["total"]
    assert main.ETAT["journal"].conserver(jours=-1) == total - 3                                      # jamais purgées
    j = main.ETAT["journal"]
    assert main._cles_migrees(j) >= {"correction-1", "correction-2", "correction-3"}
    # un redémarrage ne reprend rien deux fois (la clé seule l'empêche : plus de marque globale)
    avant = j.lister()["total"]
    main._reprendre_anciennes_corrections(main.ETAT["base"], j)
    assert j.lister()["total"] == avant
    assert main.ETAT["base"].meta("journal_corrections") is None
    # retour arrière simulé : deux corrections de la base sont absentes du journal, elles seules sont reprises
    ajouter_correction(main.ETAT["base"], 4, "Film D (2030)", "fait", None)
    ajouter_correction(main.ETAT["base"], 5, "Film E (2030)", "echec", "Refus simulé.")
    main._reprendre_anciennes_corrections(main.ETAT["base"], j)
    assert j.lister()["total"] == avant + 2
    main._reprendre_anciennes_corrections(main.ETAT["base"], j)
    assert j.lister()["total"] == avant + 2
    assert c.get("/api/corrections").json()["corrections"][0]["titre"].startswith("Film E")          # la route reste (Réarmer)


def test_journal_de_la_file_et_des_corrections(atelier):
    i = atelier
    c = i["c"]
    film = next(f for f in c.get("/api/films").json()["films"] if f["titre"] == "Film A (2030)")
    assert corriger(i, "Film A (2030)").status_code == 200
    attendre(lambda: fini(i))
    # U14 : une correction faite par l'appli est marquée au Journal dès son début : jamais reprise en double
    avant = main.ETAT["journal"].lister()["total"]
    assert "correction-1" in main._cles_migrees(main.ETAT["journal"])
    main._reprendre_anciennes_corrections(main.ETAT["base"], main.ETAT["journal"])
    assert main.ETAT["journal"].lister()["total"] == avant
    h = c.get(f"/api/films/{film['id']}").json()["historique"]
    textes = [x["phrase"] for x in reversed(h)]
    assert textes == ["« Film A (2030) » ajouté à la file de corrections.", "Correction de « Film A (2030) » commencée.",
                      "« Film A (2030) » : l'original est remplacé par le film corrigé (il est dans la corbeille du dossier des films).",
                      "Corrigé : « Film A (2030) »."]
    assert all(x["origine"] == "ecran" and x["annulable"] is False for x in h)
    # vu au projecteur, retrait de la file, « Tout ajouter », réarmer, échec
    assert c.post(f"/api/films/{film['id']}/vu", json={}).status_code == 200
    i["fausse"].echecs.add("Film B (2030)")
    assert c.post("/api/file/tout", json={}).json()["ajoutes"] == 3                                # B, C, D (A est corrigé)
    attendre(lambda: fini(i))
    tout = [x["phrase"] for x in lignes(c)]
    assert "« Film A (2030) » noté « vu au projecteur »." in tout
    assert any(p.startswith("Tout ajouté à la file de corrections : ") for p in tout)
    assert any(p.startswith("Échec : la correction de « Film B (2030) » a été refusée. Contrôle rouge : simulé.") for p in tout)
    c.post("/api/corrections/rearmer", json={})
    assert "Corrections réarmées." in phrases(c)


def test_retrait_de_la_file_et_ajout_automatique_notes(atelier):
    i = atelier
    c = i["c"]
    i["fausse"].libre.clear()
    corriger(i, "Film A (2030)")
    assert i["fausse"].demarre.wait(10)
    corriger(i, "Film B (2030)")
    b = next(f for f in c.get("/api/films").json()["films"] if f["titre"] == "Film B (2030)")
    assert c.post(f"/api/file/{b['id']}/retirer", json={}).status_code == 200
    assert "« Film B (2030) » retiré de la file de corrections." in phrases(c)
    # ajout automatique : origine « automatique »
    d = next(f for f in c.get("/api/films").json()["films"] if f["titre"] == "Film D (2030)")
    c.put("/api/reglages", json={"corriger_auto": True})
    main.ETAT["atelier"].ajout_auto(d["id"])
    auto = [x for x in lignes(c) if "correction automatique" in x["phrase"]]
    assert len(auto) == 1 and auto[0]["origine"] == "automatique" and "Film D (2030)" in auto[0]["phrase"]
    i["fausse"].libre.set()
    attendre(lambda: fini(i))


def test_journal_de_la_langue(lancer):
    c, _ = lancer()
    controleur = main.ETAT["controleur"]
    avant = len(lignes(c))
    controleur._journaliser("Film (2020)", "ecarte")
    controleur._journaliser("Film (2020)", "sous_titres")
    controleur._journaliser("Film (2020)", "garde")
    controleur._journaliser("Film (2020)", "signale")
    ls = lignes(c)[:len(lignes(c)) - avant]
    assert len(ls) == 2 and all(x["origine"] == "externe" and x["annulable"] is False for x in ls)
    assert {x["phrase"] for x in ls} == {
        "Sortie de « Film (2020) » écartée : seulement du québécois (liste noire, fichier dans la corbeille de Radarr, nouvelle recherche).",
        "Sous-titres français demandés à Bazarr pour « Film (2020) »."}
    controleur.exclure_equipe = lambda equipe: [equipe]
    assert c.post("/api/langue/equipes/exclure", json={"equipe": "EQUIPEINVENTEE"}).status_code == 200
    assert lignes(c)[0]["phrase"] == "Équipe « EQUIPEINVENTEE » exclue du format « MULTi présumé VFF » de Radarr."
    assert lignes(c)[0]["origine"] == "ecran"


def test_parcours_note_au_journal(lancer):
    c, _ = lancer()
    assert any(p.startswith("Parcours relancé :") for p in phrases(c))


def test_une_panne_du_journal_n_empeche_aucun_geste(lancer, monkeypatch):
    c, _ = lancer()
    ident = poser("Film A (2030)", "a_verifier")

    def panne(*a, **k):
        raise sqlite3.OperationalError("disque plein")

    monkeypatch.setattr(main.ETAT["journal"], "ecrire", panne)
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bon").status_code == 200
    assert c.put("/api/reglages", json={"corriger_auto": True}).status_code == 200
    main.ETAT["journal"] = None
    c.app.state.journal = None
    assert c.get("/api/journal").status_code == 503
    assert json_(c, f"/api/films/{poser('Film B (2030)', 'a_verifier')}/verdict", verdict="bon").status_code == 200
    assert c.get(f"/api/films/{ident}").json()["historique"] == []


# ================================================================ S10 : anciennes routes

def test_anciennes_routes_toujours_la(lancer):
    c, _ = lancer()
    for chemin in ("/api/resume", "/api/films", "/api/corrections", "/api/langue", "/api/langue/stock", "/api/langue/controles",
                   "/api/restaurer", "/api/maison/services", "/api/maison/a-traiter", "/api/session"):
        rep = c.get(chemin)
        assert rep.status_code in (200, 503), chemin
    ident = poser("Film A (2030)", "a_corriger")
    assert c.get(f"/api/films/{ident}/correction").status_code == 200                    # la route voisine de la fiche
    assert c.get("/api/inconnue").status_code == 404
    r = c.get("/api/resume").json()
    assert {"version", "lecture_seule", "compteurs", "total", "en_cours", "estimation", "outils", "corrections", "langue",
            "dernier_parcours", "a_traiter", "donnees_ecriture"} <= set(r)
    assert {"vus_projecteur", "objectif_vus", "vus_phrase", "bloquees", "en_cours", "refus", "file"} <= set(r["corrections"])


# ================================================================ U1 : origine vérifiée sur toute écriture

def test_ecriture_venue_d_un_autre_site_refusee_partout(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "a_verifier")
    json_(c, f"/api/films/{ident}/verdict", verdict="bon")
    ligne = lignes(c)[0]
    autre = {"Sec-Fetch-Site": "cross-site"}
    for chemin, corps in ((f"/api/journal/{ligne['id']}/annuler", None), ("/api/parcours", None), ("/api/journal/geste/abc/annuler", None),
                          ("/api/deconnexion", None)):
        r = c.post(chemin, headers=autre)
        assert r.status_code == 403 and "autre site" in r.json()["detail"], chemin
    assert c.put("/api/reglages", json={"corriger_auto": True}, headers=autre).status_code == 403
    assert c.post("/api/restaurer", json={"le": "2026-12-19"}, headers=autre).status_code == 403
    assert c.post(f"/api/journal/{ligne['id']}/annuler", headers={"Origin": "http://autre.test", "Host": "testserver"}).status_code == 403
    assert c.get("/api/reglages", headers=autre).status_code == 200                       # la lecture n'est pas concernée
    assert c.get(f"/api/films/{ident}").json()["etat"] == "correct"                       # rien n'a été annulé
    # même site : accepté, sans JSON exigé pour l'annulation
    assert c.post(f"/api/journal/{ligne['id']}/annuler", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    # 0.7.1 : « Vérifier » d'une fiche Connexion (route du socle) aussi ; l'Anneau (sans en-tête de navigateur) passe
    r = c.post("/api/maison/services/plex/verifier", headers=autre)
    assert r.status_code == 403 and "autre site" in r.json()["detail"]
    assert c.post("/api/maison/services/plex/verifier").status_code != 403
    # la connexion est exclue (page de connexion hors session)
    assert c.post("/api/connexion", json={"mot_de_passe": "mauvais-mot-de-passe"}, headers=autre).status_code == 401


# ================================================================ U2, U3 : retélécharger

def test_retelecharger_refuse_un_film_qui_n_est_pas_en_echec(lancer):
    c, r = lancer()
    r.ajouter_film("Film A (2030)")
    for etat in ("correct", "a_verifier", "a_corriger", "echec_correction"):
        ident = poser("Film A (2030)", etat)
        rep = json_(c, f"/api/films/{ident}/retelecharger")
        assert rep.status_code == 409 and "échec d'analyse" in rep.json()["detail"], etat
    assert r.commandes == []


def test_second_refus_de_lecture_seule_au_plus_pres_de_l_ecriture(lancer):
    c, r = lancer()
    client = main.ETAT["radarr"]
    main.ETAT["cfg"] = dataclasses.replace(main.ETAT["cfg"], lecture_seule=True)           # la route est contournée : appel direct
    for ecriture in (lambda: client.rechercher(42), lambda: client.marquer_echec(5), lambda: client.supprimer_fichier(6),
                     lambda: client._appel("PUT", "/customformat/1", corps={"id": 1})):
        with pytest.raises(main.LectureSeule):
            ecriture()
    assert r.commandes == [] and all(m == "GET" for m, _ in r.appels_radarr)               # aucune requête d'écriture n'est partie
    main.ETAT["cfg"] = dataclasses.replace(main.ETAT["cfg"], lecture_seule=False)
    client.rechercher(42)
    assert r.commandes == [{"name": "MoviesSearch", "movieIds": [42]}]


# ================================================================ U4 : reprise au démarrage lisible

def test_reprise_au_demarrage_ecrite_au_journal_et_original_a_remettre_en_tuile(tmp_path, racine, lancer, monkeypatch):
    monkeypatch.setenv("ANNEAU_CLE", "cle-anneau-de-test-1234567890")
    donnees = tmp_path / "donnees"
    base = Base(donnees / "projectionniste.db")
    film_a = racine / "Film A (2030)" / "Film A (2030).mkv"
    fantome = racine / "Disparu (2030)" / "Disparu (2030).mkv"                            # le dossier n'existe plus : le lien échouera
    corbeille = tmp_path / "corbeille.mkv"
    corbeille.write_bytes(b"x" * 10)
    base.synchroniser({str(film_a): (film_a.stat().st_size, film_a.stat().st_mtime_ns, "Film A (2030)"),
                       str(fantome): (10, 1, "Disparu (2030)")})
    idents = {f["titre"]: f["id"] for f in (base.film(i) for i in range(1, 6)) if f}
    base.ouvrir_correction(base.film(idents["Film A (2030)"]))                            # interrompue avant le remplacement
    cid2 = base.ouvrir_correction(base.film(idents["Disparu (2030)"]))
    base.noter_correction(cid2, etat="remplacement", corbeille=str(corbeille), ino_origine=1)
    base.fermer()
    c, _ = lancer()
    reprises = [x for x in lignes(c) if x["phrase"].startswith("Reprise au démarrage")]
    textes = {x["phrase"] for x in reprises}
    assert "Reprise au démarrage : la correction de « Film A (2030) » était interrompue, elle est annulée (rien n'avait été remplacé)." in textes
    assert ("Reprise au démarrage : l'original de « Disparu (2030) » est à remettre à la main depuis la corbeille du dossier des "
            "films.") in textes
    assert all(x["origine"] == "automatique" and x["annulable"] is False for x in reprises)
    assert any(x["detail"] == "correction 1 : annulée" for x in reprises)                  # le message technique est dans le détail
    fiche_a = c.get(f"/api/films/{next(f['id'] for f in c.get('/api/films').json()['films'] if f['titre'] == 'Film A (2030)')}").json()
    assert any(h["phrase"].startswith("Reprise au démarrage") for h in fiche_a["historique"])          # {"film": id}
    main.A_TRAITER.oublier()
    tuile = [t for t in c.get("/api/maison/a-traiter").json()["tuiles"] if t["id"] == "original-a-remettre"]
    assert tuile and tuile[0]["nombre"] == 1 and "Disparu" not in json.dumps(tuile) and "/" not in tuile[0]["nom"]
    assert c.get("/api/resume").json()["a_traiter"]["originaux_a_remettre"] == 1
    fantome.parent.mkdir()
    fantome.write_bytes(b"x")                                                              # l'original est revenu à la main
    main.A_TRAITER.oublier()
    assert "original-a-remettre" not in {t["id"] for t in c.get("/api/maison/a-traiter").json()["tuiles"]}
    assert c.get("/api/resume").json()["a_traiter"]["originaux_a_remettre"] == 0


# ================================================================ U5, U10 : verdict

def test_verdict_bon_remet_ignore_a_zero_et_l_annulation_le_retablit(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "a_verifier", ignore=1)
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bon").status_code == 200
    f = c.get(f"/api/films/{ident}").json()
    assert (f["etat"], f["ignore"]) == ("correct", False)
    assert c.post(f"/api/journal/{lignes(c)[0]['id']}/annuler").status_code == 200
    f = c.get(f"/api/films/{ident}").json()
    assert (f["etat"], f["ignore"], f["verdict"]) == ("a_verifier", True, None)
    # « bande » ne touche pas à l'ignoré
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bande").status_code == 200
    assert c.get(f"/api/films/{ident}").json()["ignore"] is True


def test_verdict_avec_signature_facultative(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "a_verifier")
    signature = c.get(f"/api/films/{ident}").json()["signature"]
    rep = json_(c, f"/api/films/{ident}/verdict", verdict="bon", signature="1-1")
    assert rep.status_code == 409 and "changé" in rep.json()["detail"]
    assert c.get(f"/api/films/{ident}").json()["etat"] == "a_verifier"
    assert json_(c, f"/api/films/{ident}/verdict", verdict="bon", signature=signature).status_code == 200
    autre = poser("Film B (2030)", "a_verifier")
    assert json_(c, f"/api/films/{autre}/verdict", verdict="bande").status_code == 200       # sans signature : accepté


def test_phrase_de_bande_selon_le_profil(lancer):
    c, _ = lancer()
    p86 = poser("Film A (2030)", "a_verifier", ["x"], profil=8, compat=6)
    inconnu = poser("Film B (2030)", "a_verifier", ["y"], profil=8, compat=1)
    json_(c, f"/api/films/{p86}/verdict", verdict="bande")
    json_(c, f"/api/films/{inconnu}/verdict", verdict="bande")
    assert c.get(f"/api/films/{p86}").json()["raisons"][-1] == "Bande visible au projecteur : profil non 8.1, pas corrigeable par l'appli."
    assert c.get(f"/api/films/{inconnu}").json()["raisons"][-1] == \
        "Bande visible au projecteur : l'appli n'a pas su la mesurer ; à regarder à la main."


# ================================================================ U7 : liste de Radarr

def test_reponse_coupee_de_radarr_detectee_et_limite_relevee(monkeypatch):
    corps = json.dumps([{"id": i, "path": f"/Films/F{i}", "titleSlug": f"f{i}"} for i in range(50)]).encode()

    def ouvrir(req, timeout):
        return Reponse(corps)

    r = Radarr(RADARR_URL, JETON_RADARR, ouvrir=ouvrir)
    assert len(r.films()) == 50                                                          # la liste complète a sa propre limite
    assert radarr_mod.LIMITE_LISTE_FILMS > radarr_mod.LIMITE_REPONSE
    monkeypatch.setattr(radarr_mod, "LIMITE_LISTE_FILMS", len(corps) - 1)
    with pytest.raises(radarr_mod.ErreurRadarr, match="trop grosse"):
        r.films()                                                                        # une réponse tronquée n'est jamais lue
    monkeypatch.setattr(radarr_mod, "LIMITE_LISTE_FILMS", len(corps))
    assert len(r.films()) == 50                                                          # pile à la limite : acceptée


def test_film_cherche_par_tmdb_sans_lire_toute_la_liste(lancer, racine):
    (racine / "Film T (2030) {tmdb-777}").mkdir()
    (racine / "Film T (2030) {tmdb-777}" / "Film T (2030) {tmdb-777}.mkv").write_bytes(b"x")
    c, r = lancer()
    r.radarr_films.append({"id": 9, "titleSlug": "film-t", "path": f"{RACINE_RADARR}/Film T (2030) {{tmdb-777}}"})
    ident = next(f["id"] for f in c.get("/api/films?q=Film T").json()["films"])
    assert c.get(f"/api/films/{ident}").json()["liens"]["radarr"] == f"{RADARR_URL}/movie/film-t"
    assert any("tmdbId=777" in u for u in r.requetes_radarr)
    assert not any(u.endswith("/api/v3/movie") for u in r.requetes_radarr)                # pas de lecture de toute la liste


def test_echec_de_radarr_garde_dix_minutes(lancer, racine):
    horloge = {"t": 1000.0}
    c, r = lancer()
    main.ETAT["annuaire"] = liens.Annuaire(horloge=lambda: horloge["t"])
    r.ajouter_film("Film A (2030)")
    r.panne_radarr = True
    ident = poser("Film A (2030)", "correct")
    c.get(f"/api/films/{ident}")
    n = len(r.appels_radarr)
    horloge["t"] += 500
    c.get(f"/api/films/{ident}")
    assert len(r.appels_radarr) == n                                                      # 500 s plus tard : toujours gardé
    horloge["t"] += 200
    c.get(f"/api/films/{ident}")
    assert len(r.appels_radarr) > n                                                       # au-delà de 10 min : nouvel essai


# ================================================================ U8 : liens lents

def test_lien_lent_nul_puis_rempli_par_le_calcul_en_arriere_plan(lancer, racine, monkeypatch):
    c, r = lancer()
    monkeypatch.setattr(main, "DELAI_LIEN_S", 0.15)
    chemin = racine / "Film A (2030)" / "Film A (2030).mkv"
    r.plex_elements = [{"ratingKey": "555", "file": str(chemin)}]
    r.lenteur_plex = 0.4
    ident = poser("Film A (2030)", "correct")
    debut = time.monotonic()
    f = c.get(f"/api/films/{ident}")
    assert f.status_code == 200 and f.json()["liens"]["plex"] is None
    assert time.monotonic() - debut < 1.0                                                  # la fiche n'a pas attendu Plex
    fin = time.monotonic() + 8
    while time.monotonic() < fin and str(chemin) not in {k for k in main.ETAT["annuaire"]._plex}:
        time.sleep(0.05)
    r.lenteur_plex = 0
    assert c.get(f"/api/films/{ident}").json()["liens"]["plex"].endswith("MACHINE123/details?key=%2Flibrary%2Fmetadata%2F555")
    assert main.ETAT["annuaire"]._machine == "MACHINE123"                                  # l'identifiant du serveur est gardé


# ================================================================ U18 : date de la raison d'un film corrigé

def test_date_de_la_raison_d_un_film_corrige_au_format_commun(lancer):
    c, _ = lancer()
    ident = poser("Film A (2030)", "corrige", ["Zone utile remise à zéro le 20/12/2026 à 14:05 en 40 min ; original dans la corbeille "
                                               "#recycle du dossier des films.", "Plex actualisé (bibliothèque 1)."])
    attendu = "Zone utile remise à zéro le 20 déc. 2026 à 14:05 en 40 min ; original dans la corbeille #recycle du dossier des films."
    assert c.get(f"/api/films/{ident}").json()["raisons"][0] == attendu
    assert next(f for f in c.get("/api/films").json()["films"] if f["id"] == ident)["raisons"][0] == attendu


# ================================================================ U20 (a) : Plex et chemins différents

def test_plex_avec_un_autre_emplacement_de_bibliotheque_donne_un_lien_nul(lancer, racine):
    """Documenté : le lien Plex suppose que Plex voit les films au MÊME chemin que l'appli (comme la détection de lecture).
    Autre emplacement : pas de lien, jamais un lien deviné."""
    c, r = lancer()
    chemin = racine / "Film A (2030)" / "Film A (2030).mkv"
    r.plex_emplacement = "/data/films"
    r.plex_elements = [{"ratingKey": "555", "file": "/data/films/Film A (2030)/Film A (2030).mkv"}]
    f = c.get(f"/api/films/{poser('Film A (2030)', 'correct')}").json()
    assert f["liens"]["plex"] is None and chemin.exists()
