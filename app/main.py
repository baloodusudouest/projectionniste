"""Projectionniste : repère les films Dolby Vision dont la zone utile (L5) fait griser une bande d'image au projecteur.

Palier 1 (0.1.0), lecture seule : parcours de FILMS_ROOT, analyse de chaque film, rapport, écran Salle.
Aucune route n'écrit dans les films ; le conteneur les monte en lecture seule.

Routes : /health (publique), /api/session, /api/connexion, /api/deconnexion,
/api/resume (compteurs, film en cours, estimation du palier 2, versions des outils), /api/films (filtre état, recherche),
POST /api/parcours, /api/reglages et /api/restaurer, /externe/sauvegarde (jeton commun, pour l'Anneau),
/api/maison/services et /api/maison/services/{id}/verifier (contrat 3), puis l'interface.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from . import __version__, maison, outils, regles
from .analyse import (TACHE_ANALYSE, TACHE_PARCOURS, PERIODE_PARCOURS_S, Moteur, ParcoursEnCours,
                      purger_travail)
from .auth import COMMUN, DUREE, Sessions, en_https
from .base import NOM_BASE, Base
from .config import APPLI, Config, charger
from .parcours import ErreurParcours

ETAT: dict = {}
PUBLIQUES = ("/api/connexion", "/api/session")
journal = logging.getLogger("projectionniste")

# Heure de Paris de la copie de nuit de la base : maison.HEURES_COPIE ne connaît pas encore Projectionniste.
# À faire inscrire dans le socle (maison.py ne se retouche pas dans l'appli) ; en attendant, créneau libre à 02:30.
HEURE_COPIE = "02:30"
DOSSIER_COPIES = "copies"

# Estimation du palier 2 : 25 minutes de travail pour 13 Go (mesuré par la sonde 0.0.1 sur le DS1520+).
MINUTES_POUR_13_GO = 25
OCTETS_PAR_GO = 1024 ** 3

# ---------------------------------------------------------------- réglages d'usage (contrat 2)
# Palier 1 : aucun réglage d'usage (le parcours et les règles sont fixes). Les routes, la sauvegarde nocturne par
# l'Anneau et « Restaurer » restent là, comme dans le socle, pour que le premier réglage ajouté s'y branche tout seul.
REGLAGES_DEFAUTS: dict = {}
REGLAGES_VARIABLES: dict = {}
EXCLUS_SAUVEGARDE: tuple[str, ...] = ()
JOUR = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _fichier_generation(cfg: Config) -> Path:
    return cfg.data / "session_generation"


def _lire_generation(cfg: Config) -> int:
    try:
        return int(_fichier_generation(cfg).read_text().strip())
    except (OSError, ValueError):
        return 0


def _racine_lisible(cfg: Config) -> bool:
    r = cfg.films_root
    return bool(r) and r.is_dir() and os.access(r, os.R_OK | os.X_OK)


@asynccontextmanager
async def cycle(app: FastAPI):
    cfg = ETAT.get("cfg") or charger()
    cfg.data.mkdir(parents=True, exist_ok=True)
    purger_travail(cfg.data)                       # restes d'une analyse interrompue
    base = Base(cfg.data / NOM_BASE)
    remises = base.remettre_en_file()              # une analyse « en cours » quand l'appli s'est arrêtée : retour en file
    if remises:
        journal.warning("%d analyse(s) interrompue(s) remise(s) en file", remises)
    moteur = Moteur(base, cfg)
    ETAT.update(cfg=cfg, sessions=Sessions(APPLI, cfg.password, _lire_generation(cfg)),
                demarrage=datetime.now().astimezone(), debut=time.monotonic(), base=base, moteur=moteur,
                versions=await asyncio.to_thread(outils.versions))
    reglages = maison.Reglages(cfg.data / "reglages.json", REGLAGES_DEFAUTS, REGLAGES_VARIABLES)
    ETAT["reglages"] = reglages
    ETAT.setdefault("lire_anneau", None)           # les tests y mettent un faux Anneau (argument lire= de maison)
    maison.TACHES.declarer(TACHE_PARCOURS, PERIODE_PARCOURS_S)
    maison.TACHES.declarer(TACHE_ANALYSE, type="demande")
    taches: list[asyncio.Task] = []
    if cfg.taches_de_fond:
        taches = [asyncio.create_task(moteur.boucle_parcours()), asyncio.create_task(moteur.boucle_analyse()),
                  asyncio.create_task(maison.planifier_copie(APPLI, [base.chemin], cfg.data / DOSSIER_COPIES, HEURE_COPIE))]
    ETAT["taches"] = taches
    try:
        yield
    finally:
        for t in taches:
            t.cancel()
        await asyncio.gather(*taches, return_exceptions=True)
        base.fermer()


app = FastAPI(title=APPLI, version=__version__, lifespan=cycle, docs_url=None, redoc_url=None)


# ================================================================ sécurité

@app.middleware("http")
async def garde(request: Request, appel):
    # /externe/… n'est pas gardé ici : chaque route y vérifie le jeton commun elle-même.
    chemin = request.url.path
    if chemin.startswith("/api/"):
        if chemin not in PUBLIQUES and not ETAT["sessions"].connecte(request.cookies):
            return JSONResponse({"detail": "Connexion nécessaire."}, status_code=401)
    reponse = await appel(request)
    if chemin.startswith(("/api/", "/externe/")):
        reponse.headers["Cache-Control"] = "no-store"
    return reponse


# ================================================================ fiche « Connexion » (contrat 3)
# Un seul service : le dossier des films. L'essai est léger : le dossier est-il lisible, combien de fichiers vus.
# Aucun chemin dans le détail (il serait nettoyé de toute façon).
SERVICES = maison.Services(APPLI)


def _essai_films() -> tuple[bool, str]:
    cfg = ETAT.get("cfg")
    if cfg is None or not _racine_lisible(cfg):
        return False, "Le dossier des films n'est pas lisible."
    n = ETAT["base"].compteurs_total()
    return True, f"Lisible, {n} fichier{'s' if n > 1 else ''} vu{'s' if n > 1 else ''}."


SERVICES.ajouter(
    "dossier-films", "Dossier des films", genre="exterieur",
    lit="La liste des fichiers .mkv (nom, taille, date) et, pour chaque film Dolby Vision, ses zones utiles L5.",
    ecrit="Rien : le dossier est monté en lecture seule (palier 1).",
    regle=lambda: bool("cfg" in ETAT and ETAT["cfg"].films_root), reglage="FILMS_ROOT",
    essai=_essai_films,
)
# Monté APRÈS la garde : le dernier middleware ajouté passe en premier (la garde ne voit pas ces deux routes).
maison.monter_services(app, SERVICES, lambda r: "sessions" in ETAT and ETAT["sessions"].connecte(r.cookies))


# ================================================================ public

@app.get("/health")
def sante(request: Request):
    # version_socle, taches, copie_base (maison.sante) ; messages d'erreur seulement avec le jeton commun ou une session.
    # Des nombres, jamais de titre : la route est publique.
    session_ok = "sessions" in ETAT and ETAT["sessions"].connecte(request.cookies)
    base: Base | None = ETAT.get("base")
    c = base.compteurs() if base else {}
    return {"ok": True, "version": __version__, **maison.sante(request, session_ok=session_ok),
            "analyses": base.nombre_analyses() if base else 0,
            "a_corriger": c.get("a_corriger", 0), "a_verifier": c.get("a_verifier", 0)}


# ================================================================ connexion

@app.get("/api/session")
def session(request: Request):
    s = ETAT["sessions"]
    return {"connecte": s.connecte(request.cookies), "version": __version__,
            "lecture_seule": ETAT["cfg"].lecture_seule,
            "origine_lecture_seule": ETAT["cfg"].origine_lecture_seule}


@app.post("/api/connexion")
async def connexion(request: Request, corps: dict = Body(...)):
    s = ETAT["sessions"]
    if ETAT["cfg"].attente_connexion:
        await asyncio.sleep(s.attente())
    if not s.verifier_mot_de_passe(str(corps.get("mot_de_passe", ""))):
        raise HTTPException(401, "Mot de passe incorrect.")
    r = JSONResponse({"ok": True})
    r.set_cookie(s.cookie, s.creer(), max_age=DUREE, httponly=True, samesite="strict", secure=en_https(request))
    return r


@app.post("/api/deconnexion")
def deconnexion():
    s = ETAT["sessions"]
    s.generation += 1
    try:
        _fichier_generation(ETAT["cfg"]).write_text(str(s.generation))
    except OSError:
        pass  # volume en lecture seule : la déconnexion vaut jusqu'au prochain redémarrage
    r = JSONResponse({"ok": True})
    r.delete_cookie(s.cookie)
    r.delete_cookie(COMMUN)      # « Se déconnecter » ferme aussi la connexion commune
    return r


# ================================================================ films

def _film(ligne) -> dict:
    """Une ligne de la base, telle que l'écran la montre : plages L5 lisibles « haut/bas » et raisons."""
    try:
        l5 = json.loads(ligne["plages_l5"]) if ligne["plages_l5"] else None
    except ValueError:
        l5 = None
    plages = regles.resumer_plages(l5)
    for p in plages:
        p["libelle"] = regles.libelle_plage(p)
    try:
        raisons = json.loads(ligne["raisons"] or "[]")
    except ValueError:
        raisons = []
    profil = ligne["profil"]
    if profil == 8 and ligne["compat"] is not None:
        profil_libelle = f"8.{ligne['compat']}"
    else:
        profil_libelle = str(profil) if profil is not None else None
    return {"id": ligne["id"], "titre": ligne["titre"], "fichier": ligne["fichier"], "taille": ligne["taille"],
            "largeur": ligne["largeur"], "hauteur": ligne["hauteur"], "codec": ligne["codec"],
            "profil": profil_libelle, "images": ligne["images"], "plages": plages,
            "etat": ligne["etat"], "etat_libelle": regles.ETATS.get(ligne["etat"], ligne["etat"]),
            "raisons": raisons, "duree_s": ligne["duree_s"], "analyse_le": ligne["analyse_le"]}


@app.get("/api/films")
def lister_films(etat: str = "", q: str = "", limite: int = 200, decalage: int = 0):
    lignes, total = ETAT["base"].films(etat=etat, recherche=q, limite=limite, decalage=decalage)
    return {"total": total, "films": [_film(r) for r in lignes]}


@app.get("/api/resume")
def resume():
    base: Base = ETAT["base"]
    moteur: Moteur = ETAT["moteur"]
    c = base.compteurs()
    cours = base.en_cours()
    octets = base.total_octets("a_corriger")
    go = octets / OCTETS_PAR_GO
    return {
        "version": __version__,
        "lecture_seule": ETAT["cfg"].lecture_seule,
        "origine_lecture_seule": ETAT["cfg"].origine_lecture_seule,
        "compteurs": c,
        "total": sum(c.values()),
        "en_cours": {"titre": cours["titre"], "depuis": moteur.en_cours_depuis} if cours else None,
        # Estimation du palier 2 : films à corriger, place qu'ils pèsent, durée à 25 min pour 13 Go
        "estimation": {"a_corriger": c.get("a_corriger", 0), "go": round(go, 1),
                       "minutes": round(go * MINUTES_POUR_13_GO / 13)},
        "outils": ETAT["versions"],
        "dossier_lisible": _racine_lisible(ETAT["cfg"]),
        "dernier_parcours": moteur.dernier_parcours,
    }


@app.post("/api/parcours")
async def relancer_parcours():
    """« Relancer le parcours » : protégé par la session (garde). Remet aussi en file les échecs d'analyse."""
    try:
        return {"ok": True, **await ETAT["moteur"].parcours(relancer_echecs=True)}
    except ParcoursEnCours as exc:
        raise HTTPException(409, str(exc)) from exc
    except ErreurParcours as exc:
        raise HTTPException(503, str(exc)) from exc


# ================================================================ réglages (contrat 2)
# Réglages internes de l'appli : les changer ou les restaurer est permis même en lecture seule.

@app.get("/api/reglages")
def lire_reglages():
    return {"reglages": ETAT["reglages"].tout()}


@app.put("/api/reglages")
def changer_reglages(corps=Body(...)):
    if not isinstance(corps, dict):
        raise HTTPException(400, "Réglages attendus sous la forme {clé: valeur}.")
    try:
        return {"reglages": ETAT["reglages"].changer(corps)}
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"Valeur refusée : {exc}.") from exc


# ================================================================ sauvegarde (contrat de sauvegarde 1)

@app.get("/externe/sauvegarde")
def externe_sauvegarde(request: Request):
    """Lue chaque nuit par l'Anneau, avec le jeton commun. Réglages publics et version seulement."""
    acceptes = maison.jetons()
    if not acceptes:
        raise HTTPException(404, "Not Found")                 # MAISON_JETON vide : porte fermée
    if not maison.jeton_valide(maison.jeton_propose(request.headers), acceptes):
        raise HTTPException(401, "Jeton commun manquant ou invalide.")
    return maison.sauvegarde(APPLI, __version__, ETAT["reglages"].tout(), exclus=EXCLUS_SAUVEGARDE)


def _demander_anneau(le: str = "") -> dict:
    """Demande à l'Anneau ; ses pannes deviennent des messages clairs (404 rien à restaurer, 503 injoignable)."""
    if le and not JOUR.match(le):
        raise HTTPException(400, "Date attendue sous la forme AAAA-MM-JJ.")
    try:
        reponse = maison.lire_sauvegarde(APPLI, le, lire=ETAT.get("lire_anneau"))
    except Exception as exc:                                  # noqa: BLE001 — urllib, réseau, JSON…
        if getattr(exc, "code", None) == 404:
            raise HTTPException(404, "L'Anneau n'a aucune sauvegarde de Projectionniste"
                                     f"{' le ' + le if le else ''}.") from exc
        raise HTTPException(503, "L'Anneau ne répond pas : restauration impossible pour l'instant "
                                 f"({exc.__class__.__name__}).") from exc
    if not isinstance(reponse, dict):
        raise HTTPException(503, "Réponse de l'Anneau illisible.")
    if le and not isinstance(reponse.get("reglages"), dict):
        raise HTTPException(404, f"L'Anneau n'a aucune sauvegarde de Projectionniste le {le}.")
    return reponse


@app.get("/api/restaurer")
def restaurer_voir(le: str = ""):
    if not le:
        dates = _demander_anneau().get("dates") or []
        return {"dates": [d for d in dates if isinstance(d, str)]}
    sauve = _demander_anneau(le)
    return {"le": le, "version": sauve.get("version", ""),
            "differences": maison.differences(ETAT["reglages"].tout(), sauve["reglages"], EXCLUS_SAUVEGARDE)}


@app.post("/api/restaurer")
def restaurer(corps: dict = Body(...)):
    le = str(corps.get("le", ""))
    if not le:
        raise HTTPException(400, "Choisis la date de la sauvegarde à restaurer.")
    sauve = _demander_anneau(le)
    reglages = ETAT["reglages"]
    appliques, ignores = [], []
    for d in maison.differences(reglages.tout(), sauve["reglages"], EXCLUS_SAUVEGARDE):
        try:
            reglages.changer({d["cle"]: d["sauve"]})
            appliques.append(d["cle"])
        except (TypeError, ValueError):
            ignores.append(d["cle"])          # valeur d'une ancienne version qui n'a plus le bon type
    journal.warning("réglages restaurés depuis la sauvegarde du %s : %s", le, ", ".join(appliques) or "aucun")
    return {"le": le, "appliques": appliques, "ignores": ignores, "reglages": reglages.tout()}


# ================================================================ interface

PREFIXES_MACHINE = ("api", "ha", "externe")   # socle 0.12.5 : adresses lues par des programmes, jamais la page d'accueil


@app.get("/{chemin:path}")
def interface(chemin: str):
    # socle 0.12.5 : une adresse de programme inconnue répond 404 en JSON. Avant, elle recevait index.html en 200 :
    # l'écran n'arrivait pas à lire le JSON et restait sur « Lecture… » (audit du 12/12/2026).
    if chemin.split("/", 1)[0] in PREFIXES_MACHINE:
        raise HTTPException(404, "Adresse inconnue.")
    statique = ETAT["cfg"].static
    fichier = (statique / chemin).resolve() if chemin else None
    if fichier and fichier.is_file() and statique.resolve() in fichier.parents:
        return FileResponse(fichier)
    index = statique / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "Interface non compilée."}, status_code=404)
