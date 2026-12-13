"""Projectionniste : repère les films Dolby Vision dont la zone utile (L5) fait griser une bande d'image au projecteur.

Palier 1 (0.1.0), lecture seule : parcours de FILMS_ROOT, analyse de chaque film, rapport, écran Salle.
Aucune route n'écrit dans les films ; le conteneur les monte en lecture seule.

Routes : /health (publique), /api/session, /api/connexion, /api/deconnexion,
/api/resume (compteurs, film en cours, estimation du palier 2, versions des outils), /api/films (filtre état, recherche),
POST /api/parcours, /api/reglages et /api/restaurer, /externe/sauvegarde (jeton commun, pour l'Anneau),
0.3.0 : POST /externe/radarr (webhook « Connect » de Radarr, mot de passe propre), /api/langue, /api/langue/stock,
/api/langue/controles, POST /api/langue/equipes/exclure,
/api/maison/services et /api/maison/services/{id}/verifier (contrat 3),
0.5.0 : file de corrections (POST /api/films/{id}/corriger ajoute à la file, POST /api/file/tout,
POST /api/file/{id}/retirer ; état dans /api/resume), réglage « corriger_auto », puis l'interface.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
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

from . import __version__, correction, maison, outils, regles, vfq
from .analyse import (TACHE_ANALYSE, TACHE_PARCOURS, PERIODE_PARCOURS_S, Moteur, ParcoursEnCours,
                      purger_travail)
from .auth import COMMUN, DUREE, Sessions, en_https
from .base import NOM_BASE, Base
from .bazarr import Bazarr
from .config import APPLI, Config, charger
from .parcours import ErreurParcours
from .plex import Plex
from .radarr import Radarr

ETAT: dict = {}
PUBLIQUES = ("/api/connexion", "/api/session")
journal = logging.getLogger("projectionniste")

# Heure de Paris de la copie de nuit de la base : maison.HEURES_COPIE ne connaît pas encore Projectionniste.
# À faire inscrire dans le socle (maison.py ne se retouche pas dans l'appli) ; en attendant, créneau libre à 02:30.
HEURE_COPIE = "02:30"
DOSSIER_COPIES = "copies"

# Estimation d'une correction : 45 minutes pour 13 Go. La sonde 0.0.1 mesurait 25 min sur le DS1520+ sans les
# contrôles ; la 0.2.0 relit en plus deux fois le film (framemd5) et la sortie (RPU) : estimation revue (Ultron, constat 15).
MINUTES_POUR_13_GO = 45
OCTETS_PAR_GO = 1024 ** 3

# ---------------------------------------------------------------- réglages d'usage (contrat 2)
# 0.5.0 : premier réglage d'usage. « corriger_auto » : chaque film qui devient « à corriger » à la fin de son analyse
# est ajouté à la file de corrections. Éteint par défaut ; aucune variable de stack (il se change dans Réglages) ;
# sauvegardé chaque nuit par l'Anneau comme tout réglage d'usage.
REGLAGES_DEFAUTS: dict = {"corriger_auto": False}
REGLAGES_VARIABLES: dict = {}
EXCLUS_SAUVEGARDE: tuple[str, ...] = ()
JOUR = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TACHE_CORRECTION = correction.TACHE_CORRECTION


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
    remises += base.appliquer_version_regles(regles.VERSION_REGLES)   # règles changées : les états concernés repartent
    if remises:
        journal.warning("%d analyse(s) interrompue(s) remise(s) en file", remises)
    for message in correction.reprendre(base, cfg.films_root):   # correction interrompue : terminée ou annulée
        journal.warning("reprise : %s", message)
    rattrapes = base.rattrapage_0_5_1()            # 0.5.1, une seule fois : faux contrôles rouges remis « à corriger »
    rattrapes += base.rattrapage_0_5_2()           # 0.5.2, une seule fois : son décalé de 2 à 5 ms, corrections arrêtées
    if rattrapes:
        journal.warning("%d film(s) refusé(s) à tort par le contrôle des empreintes remis « à corriger »", rattrapes)
    moteur = Moteur(base, cfg)
    plex = ETAT.get("plex") or Plex(cfg.plex_url, cfg.plex_jeton)       # les tests y mettent un faux Plex
    atelier = correction.Atelier(base, cfg, plex, moteur.verrou_lourd,
                                 auto=lambda: bool(ETAT["reglages"].get("corriger_auto")) if "reglages" in ETAT else False)
    moteur.en_pause = atelier.file_active                 # l'analyse attend pendant une correction et tant que la file avance
    moteur.apres_analyse = lambda film_id, etat: atelier.ajout_auto(film_id)    # 0.5.0 : file automatique (réglage)

    def apres_tour() -> None:                             # tâche de fond : hors du middleware qui oublie « À traiter »
        A_TRAITER.oublier()
        moteur.reveiller()
    atelier.apres = apres_tour
    radarr = ETAT.get("radarr") or Radarr(cfg.radarr_url, cfg.radarr_jeton)            # les tests y mettent un faux
    bazarr = ETAT.get("bazarr") or Bazarr(cfg.bazarr_url, cfg.bazarr_jeton)
    controleur = vfq.Controleur(base, cfg, radarr, bazarr, dormir=ETAT.get("dormir") or time.sleep)
    ETAT.update(plex=plex, atelier=atelier, radarr=radarr, bazarr=bazarr, controleur=controleur)
    ETAT.update(cfg=cfg, sessions=Sessions(APPLI, cfg.password, _lire_generation(cfg)),
                demarrage=datetime.now().astimezone(), debut=time.monotonic(), base=base, moteur=moteur,
                versions=await asyncio.to_thread(outils.versions))
    reglages = maison.Reglages(cfg.data / "reglages.json", REGLAGES_DEFAUTS, REGLAGES_VARIABLES)
    ETAT["reglages"] = reglages
    ETAT.setdefault("lire_anneau", None)           # les tests y mettent un faux Anneau (argument lire= de maison)
    maison.TACHES.declarer(TACHE_PARCOURS, PERIODE_PARCOURS_S)
    maison.TACHES.declarer(TACHE_ANALYSE, type="demande")
    maison.TACHES.declarer(TACHE_CORRECTION, type="demande")
    maison.TACHES.declarer(vfq.TACHE_CONTROLE, type="demande")
    maison.TACHES.declarer(vfq.TACHE_STOCK, vfq.PERIODE_STOCK_S)
    repris = controleur.reprendre()                # contrôles d'import restés en attente : de nouveau en file
    if repris:
        journal.warning("%d contrôle(s) de langue repris", repris)
    taches: list[asyncio.Task] = []
    if cfg.taches_de_fond:
        taches = [asyncio.create_task(moteur.boucle_parcours()), asyncio.create_task(moteur.boucle_analyse()),
                  asyncio.create_task(maison.planifier_copie(APPLI, [base.chemin], cfg.data / DOSSIER_COPIES, HEURE_COPIE)),
                  asyncio.create_task(controleur.boucle()), asyncio.create_task(controleur.boucle_stock())]
    ETAT["taches"] = taches
    atelier.brancher(asyncio.get_running_loop(), demarrer=cfg.taches_de_fond)   # file non vide au démarrage : reprise
    try:
        yield
    finally:
        await atelier.arreter()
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
    lit="La liste des fichiers .mkv (nom, taille, date), et pour chaque film Dolby Vision ses zones utiles L5 et ses bandes.",
    ecrit="Sur ton bouton seulement : le film corrigé à la place de l'original, l'original dans la corbeille #recycle, "
          "et un dossier de travail caché .projectionniste.",
    regle=lambda: bool("cfg" in ETAT and ETAT["cfg"].films_root), reglage="FILMS_ROOT",
    essai=_essai_films,
)


def _essai_plex() -> tuple[bool, str]:
    return ETAT["plex"].essai()


SERVICES.ajouter(
    "plex", "Plex", genre="exterieur",
    lit="Les lectures en cours (pour ne jamais remplacer un film qu'on regarde) et la liste des bibliothèques.",
    ecrit="Après une correction : l'actualisation du dossier du film.",
    regle=lambda: bool("plex" in ETAT and ETAT["plex"].regle), reglage="PROJECTIONNISTE_PLEX_URL, PROJECTIONNISTE_PLEX_JETON",
    essai=_essai_plex,
)


def _essai_radarr() -> tuple[bool, str]:
    radarr: Radarr = ETAT["radarr"]
    ok, texte = radarr.essai()
    r = radarr.reglages()
    ETAT["controleur"].reglages_radarr = r
    alertes = []
    if not r["corbeille"]:
        alertes.append("corbeille de Radarr désactivée : aucune sortie ne sera écartée")
    if r["ne_plus_suivre"]:
        alertes.append("« ne plus suivre les films supprimés » actif : pas de nouvelle recherche après un écart")
    return ok, texte + (" Attention : " + " ; ".join(alertes) + "." if alertes else " Corbeille réglée.")


SERVICES.ajouter(
    "radarr", "Radarr", genre="exterieur",
    lit="Le film importé (langue originale), son historique (sortie téléchargée, équipe), deux réglages (corbeille, "
        "suivi des films supprimés) et le format « MULTi présumé VFF ».",
    ecrit="Pour une sortie qui n'a que du québécois : liste noire, suppression du fichier (corbeille de Radarr), "
          "nouvelle recherche. Sur ton bouton : une équipe ajoutée aux exclusions du format MULTi.",
    regle=lambda: bool("radarr" in ETAT and ETAT["radarr"].regle),
    reglage="PROJECTIONNISTE_RADARR_URL, PROJECTIONNISTE_RADARR_JETON, PROJECTIONNISTE_RADARR_RACINE, "
            "PROJECTIONNISTE_RADARR_WEBHOOK_JETON",
    essai=_essai_radarr,
)


def _essai_bazarr() -> tuple[bool, str]:
    return ETAT["bazarr"].essai()


SERVICES.ajouter(
    "bazarr", "Bazarr", genre="exterieur",
    lit="Rien.",
    ecrit="Pour un film de VO française qui n'a que du québécois et pas de sous-titres français : une demande de "
          "sous-titres français complets.",
    regle=lambda: bool("bazarr" in ETAT and ETAT["bazarr"].regle),
    reglage="PROJECTIONNISTE_BAZARR_URL, PROJECTIONNISTE_BAZARR_JETON",
    essai=_essai_bazarr,
)
# Monté APRÈS la garde : le dernier middleware ajouté passe en premier (la garde ne voit pas ces deux routes).
maison.monter_services(app, SERVICES, lambda r: "sessions" in ETAT and ETAT["sessions"].connecte(r.cookies))


def _session_ok(r) -> bool:
    return "sessions" in ETAT and ETAT["sessions"].connecte(r.cookies)


def _tuiles_a_traiter() -> list[dict]:
    """Contrat 4 : les tuiles de l'écran « À traiter », avec le MÊME calcul que l'écran (GET /api/resume :
    compteurs par état, puis `langue` de _resume_langue). Les ids sont ceux des éléments de l'écran. Ne sont pas
    publiés : « VFQ écartés » et « VFQ dans le stock », qui informent sans rien attendre de Julien."""
    c = ETAT["base"].compteurs()
    langue = _resume_langue()
    return [
        {"id": "a-corriger", "nom": "À corriger", "nombre": c.get("a_corriger", 0)},
        {"id": "echec-correction", "nom": "Échecs de correction", "nombre": c.get("echec_correction", 0)},
        {"id": "a-verifier", "nom": "À vérifier", "nombre": c.get("a_verifier", 0)},
        {"id": "echec-analyse", "nom": "Échecs d'analyse", "nombre": c.get("echec", 0)},
        {"id": "langue-signale", "nom": "À regarder",
         "nombre": langue["controles"].get("signale", 0) + langue["controles"].get("echec", 0)},
        {"id": "langue-equipes", "nom": "Équipes à exclure", "nombre": langue["equipes"]},
    ]


# Contrat 4 (socle 0.12.0) : « À traiter » lu par l'Anneau, monté après la garde comme les fiches.
A_TRAITER = maison.monter_a_traiter(app, _tuiles_a_traiter, _session_ok, lien="#/a-traiter")


@app.middleware("http")
async def _oublier_a_traiter(request: Request, appel):
    """Tout geste d'écriture (corriger, réarmer, parcours, exclure une équipe, webhook de Radarr, réglages) peut
    changer l'« À traiter » : l'Anneau relit alors un calcul neuf au lieu de celui de la dernière minute."""
    reponse = await appel(request)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and reponse.status_code < 400:
        A_TRAITER.oublier()
    return reponse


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
            "a_corriger": c.get("a_corriger", 0), "a_verifier": c.get("a_verifier", 0),
            "vfq_ecartes": base.compteurs_controles().get("ecarte", 0) if base else 0,
            "vfq_stock": base.compteurs_langue().get("vfq", 0) if base else 0}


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

def _film(ligne, positions: dict | None = None) -> dict:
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
            "raisons": raisons, "duree_s": ligne["duree_s"], "analyse_le": ligne["analyse_le"],
            "signature": f"{ligne['taille']}-{ligne['mtime_ns']}", "vu_projecteur": ligne["vu_projecteur"],
            "file_position": (positions or {}).get(ligne["id"])}


@app.get("/api/films")
def lister_films(etat: str = "", q: str = "", limite: int = 200, decalage: int = 0):
    lignes, total = ETAT["base"].films(etat=etat, recherche=q, limite=limite, decalage=decalage)
    positions = ETAT["base"].file_positions()
    # « occupe » : une correction tourne ou la file n'est pas vide → le bouton du film dit « Ajouter à la file »
    return {"total": total, "films": [_film(r, positions) for r in lignes], "occupe": ETAT["atelier"].occupe()}


@app.get("/api/resume")
def resume():
    base: Base = ETAT["base"]
    moteur: Moteur = ETAT["moteur"]
    c = base.compteurs()
    cours = base.en_cours()
    octets = base.total_octets("a_corriger")
    go = octets / OCTETS_PAR_GO
    atelier: correction.Atelier = ETAT["atelier"]
    file = atelier.etat_file()                # lue AVANT l'état en cours : un film quitte la file après la réservation
    en_cours = atelier.en_cours
    return {
        "version": __version__,
        "lecture_seule": ETAT["cfg"].lecture_seule,
        "origine_lecture_seule": ETAT["cfg"].origine_lecture_seule,
        "compteurs": c,
        "total": sum(c.values()),
        "en_cours": {"titre": cours["titre"], "depuis": moteur.en_cours_depuis} if cours else None,
        # Estimation : films à corriger, place qu'ils pèsent, durée à 45 min pour 13 Go
        "estimation": {"a_corriger": c.get("a_corriger", 0), "go": round(go, 1),
                       "minutes": round(go * MINUTES_POUR_13_GO / 13)},
        "outils": ETAT["versions"],
        "corrections": {"vus_projecteur": base.nombre_vus_projecteur(), "objectif_vus": 10,
                        "bloquees": atelier.bloque(), "en_cours": en_cours,
                        "refus": atelier.refus_generaux() if not en_cours else [], "file": file},
        "dossier_lisible": _racine_lisible(ETAT["cfg"]),
        "langue": _resume_langue(),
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


# ================================================================ corrections (palier 2)

def _meme_origine(request: Request) -> None:
    """Le bouton ne part que de l'écran de l'appli (constat 13 d'Ultron) : JSON exigé, et Origin / Sec-Fetch-Site
    refusés s'ils montrent un autre site."""
    if not (request.headers.get("content-type") or "").startswith("application/json"):
        raise HTTPException(415, "JSON attendu.")
    # Sec-Fetch-Site est posé par le navigateur lui-même : fiable même derrière Tailscale Serve ou un relais qui
    # réécrit Host. Sans lui (vieux navigateur, programme), on compare Origin et Host.
    site = request.headers.get("sec-fetch-site")
    if site:
        if site not in ("same-origin", "none"):
            raise HTTPException(403, "Demande venue d'un autre site : refusée.")
        return
    origine = request.headers.get("origin")
    if origine:
        hote = origine.split("://", 1)[-1].split("/", 1)[0]
        if hote != request.headers.get("host"):
            raise HTTPException(403, "Demande venue d'un autre site : refusée.")


def _minutes(taille: int) -> int:
    return max(1, round(taille / OCTETS_PAR_GO * MINUTES_POUR_13_GO / 13))


@app.get("/api/films/{film_id}/correction")
def voir_correction(film_id: int):
    """Ce que montre la confirmation : refus éventuels, taille, durée estimée, place libre."""
    film = ETAT["base"].film(film_id)
    if film is None:
        raise HTTPException(404, "Film inconnu.")
    cfg = ETAT["cfg"]
    atelier: correction.Atelier = ETAT["atelier"]
    refus = atelier.refus(film)
    libre = correction.place_libre(cfg.films_root) if cfg.films_root and _racine_lisible(cfg) else None
    return {"refus": refus, "possible": not refus, "taille": film["taille"], "minutes": _minutes(film["taille"]),
            "libre": libre, "signature": f"{film['taille']}-{film['mtime_ns']}", "occupe": atelier.occupe(),
            "position": ETAT["base"].file_positions().get(film["id"])}


@app.post("/api/films/{film_id}/corriger")
async def lancer_correction(film_id: int, request: Request):
    _meme_origine(request)
    try:
        corps = await request.json()
    except ValueError:
        raise HTTPException(400, "JSON illisible.") from None
    if not isinstance(corps, dict):
        raise HTTPException(400, "Objet JSON attendu.")
    base: Base = ETAT["base"]
    atelier: correction.Atelier = ETAT["atelier"]
    film = base.film(film_id)
    if film is None:
        raise HTTPException(404, "Film inconnu.")
    if str(corps.get("signature", "")) != f"{film['taille']}-{film['mtime_ns']}":
        raise HTTPException(409, "Le film a changé depuis l'affichage : recharge la page.")
    refus = await asyncio.to_thread(atelier.refus, film)
    if refus:
        raise HTTPException(409, " ".join(refus))
    # 0.5.0 : la demande passe toujours par la file ; si rien ne tourne, le travailleur la prend tout de suite.
    occupe = atelier.occupe()
    position = atelier.ajouter(film, "main")
    if position is None:
        raise HTTPException(409, "Ce film est déjà dans la file.")
    return {"ok": True, "en_file": occupe, "position": position, "minutes": _minutes(film["taille"]),
            "message": f"En file, position {position}." if occupe else "Correction lancée."}


async def _corps_json(request: Request) -> dict:
    _meme_origine(request)
    try:
        corps = await request.json()
    except ValueError:
        raise HTTPException(400, "JSON illisible.") from None
    if not isinstance(corps, dict):
        raise HTTPException(400, "Objet JSON attendu.")
    return corps


@app.post("/api/file/tout")
async def tout_ajouter(request: Request):
    """« Tout ajouter à la file » : chaque film « à corriger » pas encore dans la file, dans l'ordre de la liste.
    Les échecs de correction n'y sont pas (ils ne sont pas « à corriger »)."""
    await _corps_json(request)
    atelier: correction.Atelier = ETAT["atelier"]
    refus = await asyncio.to_thread(atelier.refus_generaux)
    if refus:
        raise HTTPException(409, " ".join(refus))
    ajoutes = 0
    for film in ETAT["base"].a_corriger_hors_file():
        if ETAT["base"].file_ajouter(film, "main") is not None:
            ajoutes += 1
    atelier.signaler()
    return {"ok": True, "ajoutes": ajoutes, "file": ETAT["base"].file_taille()}


@app.post("/api/file/{film_id}/retirer")
async def retirer_de_la_file(film_id: int, request: Request):
    """Retire un film de la file (jamais celui en cours de correction : il n'y est plus)."""
    await _corps_json(request)
    if not ETAT["atelier"].retirer(film_id):
        raise HTTPException(404, "Ce film n'est pas dans la file.")
    return {"ok": True, "file": ETAT["base"].file_taille()}


@app.post("/api/films/{film_id}/vu")
def vu_au_projecteur(film_id: int, request: Request):
    _meme_origine(request)
    if not ETAT["base"].marquer_vu(film_id):
        raise HTTPException(409, "Seul un film corrigé peut être noté « vu au projecteur ».")
    return {"ok": True, "vus": ETAT["base"].nombre_vus_projecteur()}


@app.get("/api/corrections")
def journal_corrections():
    return {"corrections": [{k: r[k] for k in ("id", "titre", "debut", "fin", "etat", "etape", "message", "duree_s", "plex")}
                            for r in ETAT["base"].corrections()],
            "bloquees": ETAT["atelier"].bloque()}


@app.post("/api/corrections/rearmer")
def rearmer_corrections(request: Request):
    _meme_origine(request)
    ETAT["atelier"].rearmer()
    return {"ok": True}


# ================================================================ langue (0.3.0)

MAX_WEBHOOK_OCTETS = 1024 * 1024
LONGUEUR_MIN_WEBHOOK = 16


def _mot_de_passe_webhook(request: Request) -> str:
    """Radarr « Connect › Webhook » envoie identifiant et mot de passe en Basic ; le mot de passe est le jeton.
    Un programme peut aussi envoyer « Authorization: Bearer … ». Jamais de jeton dans l'adresse (journaux)."""
    brut = (request.headers.get("authorization") or "").strip()
    if brut.lower().startswith("basic "):
        try:
            decode = base64.b64decode(brut[6:].strip(), validate=True).decode("utf-8", "replace")
        except (binascii.Error, ValueError):
            return ""
        return decode.split(":", 1)[1] if ":" in decode else ""
    if brut.lower().startswith("bearer "):
        return brut[7:].strip()
    return ""


@app.post("/externe/radarr")
async def webhook_radarr(request: Request):
    """Webhook de Radarr (import, mise à niveau, test). Mot de passe vide dans la stack : porte fermée (404)."""
    attendu = ETAT["cfg"].webhook_jeton
    if len(attendu) < LONGUEUR_MIN_WEBHOOK:           # vide ou trop court : porte fermée (Ultron, 12/12/2026)
        raise HTTPException(404, "Not Found")
    if not maison.jeton_valide(_mot_de_passe_webhook(request), (attendu,)):
        raise HTTPException(401, "Identifiants du webhook invalides.")
    brut = await request.body()
    if len(brut) > MAX_WEBHOOK_OCTETS:
        raise HTTPException(413, "Évènement trop gros.")
    try:
        corps = json.loads(brut or b"{}")
    except ValueError:
        raise HTTPException(400, "JSON illisible.") from None
    if not isinstance(corps, dict):
        raise HTTPException(400, "Objet JSON attendu.")
    cid = ETAT["controleur"].recevoir(corps)
    if cid is None:
        return {"ok": True, "ignore": str(corps.get("eventType") or "")}
    return JSONResponse({"ok": True, "controle": cid}, status_code=202)


def _resume_langue() -> dict:
    base: Base = ETAT["base"]
    controleur: vfq.Controleur = ETAT["controleur"]
    return {"stock": base.compteurs_langue(), "controles": base.compteurs_controles(),
            "equipes": len(controleur.equipes_proposees()), "en_cours": controleur.en_cours,
            "webhook_ouvert": len(ETAT["cfg"].webhook_jeton) >= LONGUEUR_MIN_WEBHOOK, "radarr_regle": ETAT["radarr"].regle,
            "bazarr_regle": ETAT["bazarr"].regle}


def _controle(r) -> dict:
    return {k: r[k] for k in ("id", "recu_le", "fini_le", "titre", "sortie", "equipe", "langue", "action", "message")}


@app.get("/api/langue")
def langue():
    return {**_resume_langue(), "propositions": ETAT["controleur"].equipes_proposees(),
            "exclues": [{"equipe": r["equipe"], "le": r["le"]} for r in ETAT["base"].equipes_exclues()]}


@app.get("/api/langue/controles")
def langue_controles(action: str = "", limite: int = 200):
    if action and action not in ("en_attente", "garde", "ecarte", "signale", "sous_titres", "echec"):
        raise HTTPException(400, "Action inconnue.")
    return {"controles": [_controle(r) for r in ETAT["base"].controles(action, max(1, min(limite, 1000)))]}


@app.get("/api/langue/stock")
def langue_stock(etat: str = "vfq"):
    if etat not in ("vff", "vfq", "sans_fr", "echec"):
        raise HTTPException(400, "État de langue inconnu.")
    films = []
    for r in ETAT["base"].langues_stock(etat):
        try:
            raisons = json.loads(r["raisons"] or "[]")
        except ValueError:
            raisons = []
        films.append({"id": r["id"], "titre": r["titre"], "fichier": r["fichier"], "etat": r["etat"],
                      "raisons": raisons, "lu_le": r["lu_le"]})
    return {"films": films}


@app.post("/api/langue/equipes/exclure")
async def exclure_equipe(request: Request):
    _meme_origine(request)
    try:
        corps = await request.json()
    except ValueError:
        raise HTTPException(400, "JSON illisible.") from None
    if not isinstance(corps, dict):
        raise HTTPException(400, "Objet JSON attendu.")
    try:
        equipes = await asyncio.to_thread(ETAT["controleur"].exclure_equipe, str(corps.get("equipe", "")))
    except vfq.RefusControle as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:                          # noqa: BLE001 — Radarr injoignable…
        raise HTTPException(503, maison.message_erreur(exc)) from exc
    return {"ok": True, "exclues": equipes}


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
