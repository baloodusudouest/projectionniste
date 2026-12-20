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
0.7.0 (socle 0.17.1) : /api/etat, /api/changelog, /api/journal… (journal commun), GET /api/films/{id} (fiche du film),
POST /api/films/{id}/verdict, /relancer, /ignorer, /retelecharger ; /api/reglages rend aussi « noms ».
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
import sqlite3
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from . import __version__, correction, fiche, journal as historique, liens, maison, outils, regles, vfq
from .analyse import (TACHE_ANALYSE, TACHE_PARCOURS, PERIODE_PARCOURS_S, Moteur, ParcoursEnCours,
                      purger_travail)
from .auth import COMMUN, DUREE, Sessions, en_https
from .base import NOM_BASE, Base
from .bazarr import Bazarr
from .config import APPLI, Config, charger
from .parcours import ErreurParcours
from .plex import Plex
from .radarr import ErreurRadarr, Radarr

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
# 0.7.0 (charte § 3.9) : Projectionniste n'a AUCUN réglage d'usage secret (le seul réglage est « corriger_auto »). Les
# jetons de Plex, Radarr, Bazarr et du webhook vivent dans la stack (Config), jamais dans reglages.json ni dans une
# réponse de l'API. La liste est explicite, même vide : un futur réglage secret y entrerait, et le test
# test_secrets_jamais_dans_l_api le vérifie.
REGLAGES_SECRETS: tuple[str, ...] = ()
# Libellés du journal et de l'écran Réglages : une seule table (le serveur la rend dans GET /api/reglages, « noms »)
REGLAGES_LIBELLES: dict = {"corriger_auto": "Correction automatique"}
EXCLUS_SAUVEGARDE: tuple[str, ...] = tuple(k for k in REGLAGES_SECRETS if not maison.est_secret(k))
JOUR = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TACHE_CORRECTION = correction.TACHE_CORRECTION


def _fichier_generation(cfg: Config) -> Path:
    return cfg.data / "session_generation"


def _lire_generation(cfg: Config) -> int:
    try:
        return int(_fichier_generation(cfg).read_text().strip())
    except (OSError, ValueError):
        return 0


def _essai_ecriture(dossier: Path) -> str:
    """Écrit un fichier d'essai puis l'efface. « ok » ; « ecriture » : l'écriture est refusée (volume plein, en lecture
    seule, parti) ; « effacement » : l'écriture passe mais le fichier d'essai ne s'efface pas (le dossier reste utilisable)."""
    essai = dossier / ".essai-ecriture"
    try:
        essai.write_text("ok")
    except OSError:
        return "ecriture"
    try:
        essai.unlink()
    except OSError:
        return "effacement"
    return "ok"


def _inscriptible(dossier: Path) -> bool:
    resultat = _essai_ecriture(dossier)
    if resultat == "effacement":
        journal.warning("le dossier de données accepte l'écriture mais pas l'effacement du fichier d'essai")
    return resultat != "ecriture"


TACHE_DONNEES = "ecriture-du-dossier"
PERIODE_DONNEES_S = 3600
ID_TUILE_DONNEES = "donnees"


def verifier_donnees() -> bool:
    """Essaie d'écrire dans le dossier de données (fichier d'essai créé puis retiré) et garde le résultat dans ETAT.
    Au démarrage, puis toutes les heures (tâche « ecriture-du-dossier »). Un refus devient une tuile « À traiter », ET
    le tour échoue (OSError) : la tâche passe en erreur dans /health. Un fichier d'essai qui ne s'efface pas n'est pas
    un refus d'écriture (avertissement seulement)."""
    cfg = ETAT.get("cfg")
    if cfg is None:
        return False
    avant = ETAT.get("donnees_ecriture")
    ok = _inscriptible(cfg.data)
    ETAT["donnees_ecriture"] = ok
    if avant is not ok and "a_traiter" in ETAT:
        ETAT["a_traiter"].oublier()          # l'« À traiter » se recalcule à la prochaine lecture
    if not ok:
        journal.warning("le dossier de données refuse l'écriture")
        raise OSError("le dossier de données refuse l'écriture")
    return ok


async def surveiller_donnees(dormir=asyncio.sleep, tours: int | None = None) -> None:
    """Boucle d'une heure (tâche régulière du registre TACHES) ; `dormir` et `tours` servent aux tests."""
    fait = 0
    while tours is None or fait < tours:
        await dormir(PERIODE_DONNEES_S)
        try:
            async with maison.TACHES.tour_async(TACHE_DONNEES):
                await asyncio.to_thread(verifier_donnees)
        except Exception as exc:                                  # noqa: BLE001 — la boucle ne meurt pas
            journal.warning("essai d'écriture du dossier de données raté (%s)", maison.message_erreur(exc))
        fait += 1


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
    # 0.7.0 : le Journal s'ouvre AVANT la reprise des corrections interrompues : chaque cas de reprise y laisse une ligne
    # lisible. Si la base du journal ne s'ouvre pas, l'appli démarre quand même (journal absent, routes en 503).
    ETAT["journal"] = app.state.journal = None
    try:
        ETAT["journal"] = app.state.journal = historique.Journal(cfg.data / "journal.db")
        ETAT["journal"].annuleur("reglage", _defaire_reglage)
        ETAT["journal"].annuleur("verdict", _defaire_changement_film)
        ETAT["journal"].annuleur("ignorer", _defaire_changement_film)
    except (OSError, sqlite3.Error) as exc:
        journal.warning("journal indisponible (%s)", maison.message_erreur(exc))
    ETAT["base"] = base                                   # _noter et les annuleurs lisent ETAT
    for message in correction.reprendre(base, cfg.films_root, noter=_noter_reprise):   # correction interrompue : terminée ou annulée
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
    reglages = maison.Reglages(cfg.data / "reglages.json", REGLAGES_DEFAUTS, REGLAGES_VARIABLES, REGLAGES_SECRETS)
    for k in reglages.repris:      # le nom seulement : la valeur peut être personnelle
        journal.warning("réglage « %s » repris de la variable %s (dernière lecture de cette variable)", k, REGLAGES_VARIABLES[k])
    ETAT["reglages"] = reglages
    ETAT["a_traiter"] = A_TRAITER
    ETAT["annuaire"] = liens.Annuaire()                      # 0.7.0 : liens Radarr et Plex de la fiche (10 min)
    ETAT.setdefault("lire_anneau", None)           # les tests y mettent un faux Anneau (argument lire= de maison)
    maison.TACHES.declarer(TACHE_PARCOURS, PERIODE_PARCOURS_S)
    maison.TACHES.declarer(TACHE_ANALYSE, type="demande")
    maison.TACHES.declarer(TACHE_CORRECTION, type="demande")
    maison.TACHES.declarer(vfq.TACHE_CONTROLE, type="demande")
    maison.TACHES.declarer(vfq.TACHE_STOCK, vfq.PERIODE_STOCK_S)
    repris = controleur.reprendre()                # contrôles d'import restés en attente : de nouveau en file
    if repris:
        journal.warning("%d contrôle(s) de langue repris", repris)
    # 0.7.0 : le dossier de données s'essaie d'abord (au démarrage puis toutes les heures) ; un refus fait échouer le tour,
    # jamais le démarrage
    maison.TACHES.declarer(TACHE_DONNEES, PERIODE_DONNEES_S)
    try:
        with maison.TACHES.tour(TACHE_DONNEES):
            verifier_donnees()
    except OSError:
        pass                                  # déjà dit : ETAT["donnees_ecriture"] vaut False, la tâche est en erreur
    radarr.garde_ecriture = lambda: exiger_ecriture("Radarr")   # second refus de lecture seule, au plus près de l'écriture
    if ETAT["journal"] is not None:
        j = ETAT["journal"]
        atelier.noter = _noter_atelier
        atelier.marquer = lambda cid: j.migrer([], f"correction-{cid}")      # déjà écrite au Journal : jamais reprise en double
        controleur.noter = _noter_controleur
        _reprendre_anciennes_corrections(base, j)
    taches: list[asyncio.Task] = [asyncio.create_task(surveiller_donnees())]
    if ETAT["journal"] is not None:
        taches.append(asyncio.create_task(ETAT["journal"].planifier_purge()))
    if cfg.taches_de_fond:
        taches += [asyncio.create_task(moteur.boucle_parcours()), asyncio.create_task(moteur.boucle_analyse()),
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
        # 0.7.0 : toute écriture venue d'un autre site est refusée, quelle que soit la route (journal, parcours, réglages…)
        if request.method not in ("GET", "HEAD", "OPTIONS") and chemin != "/api/connexion":
            try:
                _origine_permise(request)
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    reponse = await appel(request)
    if chemin.startswith(("/api/", "/externe/")):
        reponse.headers["Cache-Control"] = "no-store"
    return reponse


class LectureSeule(Exception):
    """Écriture refusée : l'appli tourne en lecture seule (PROJECTIONNISTE_LECTURE_SEULE ou MAISON_LECTURE_SEULE)."""


def exiger_ecriture(quoi: str = "") -> None:
    """À appeler en tête de toute route qui écrit chez un service extérieur (ici : Radarr). Le refus arrive avant toute
    trace dans le journal."""
    if ETAT["cfg"].lecture_seule:
        raise LectureSeule(f"Mode lecture seule : rien n'est écrit{' dans ' + quoi if quoi else ''}.")


@app.exception_handler(LectureSeule)
async def _lecture_seule(_: Request, exc: LectureSeule):
    return JSONResponse({"detail": str(exc)}, status_code=409)


# ================================================================ journal commun (0.7.0, charte § 11)
# Une ligne par chose faite, en phrase du quotidien. Origines du journal commun : « ecran » (un geste de l'écran),
# « automatique » (une tâche de fond : la file, l'analyse), « externe » (le webhook de Radarr, l'Anneau).
# Chaque ligne qui parle d'un film porte son numéro dans `apres` : {"film": 12} (l'historique de la fiche les relit).

def _noter(quoi: str, phrase: str, origine: str = "ecran", film_id: int | None = None, service: str | None = None,
           avant: dict | None = None, apres: dict | None = None, annulable: bool = False, detail: str | None = None):
    """Écrit au journal ; rend le numéro de la ligne (None si le journal est absent ou en panne : une panne du journal
    n'empêche jamais le geste, il est déjà fait)."""
    j = ETAT.get("journal")
    if j is None:
        return None
    if film_id is not None:
        apres = {**(apres or {}), "film": int(film_id)}
        if annulable:
            avant = {**(avant or {}), "film": int(film_id)}
    try:
        return j.ecrire(quoi, phrase, origine, service, avant=avant, apres=apres, annulable=annulable, detail=detail)
    except Exception as exc:                                       # noqa: BLE001
        journal.warning("geste fait, mais non noté au journal (%s)", maison.message_erreur(exc))
        return None


def _noter_atelier(quoi: str, phrase: str, origine: str = "automatique", film_id: int | None = None, detail: str | None = None):
    return _noter(quoi, phrase, origine, film_id, detail=detail)


def _noter_controleur(quoi: str, phrase: str, origine: str = "externe"):
    return _noter(quoi, phrase, origine, service="radarr")


def _libelle_reglage(cle: str) -> str:
    return REGLAGES_LIBELLES.get(cle, "Un réglage")


def _noter_reglages(avant: dict, apres: dict, debut: str = "Réglage modifié") -> None:
    """Écrit au journal ce qui a changé : une ligne annulable pour les réglages ordinaires, une ligne qui ne garde AUCUNE
    valeur (et n'est pas annulable) pour les secrets (il n'y en a pas ici, mais la règle est commune)."""
    changes = [k for k in apres if apres[k] != avant.get(k)]
    ordinaires = [k for k in changes if k not in REGLAGES_SECRETS]
    secrets = [k for k in changes if k in REGLAGES_SECRETS]
    if ordinaires:
        noms = ", ".join(_libelle_reglage(k) for k in ordinaires)
        _noter("reglage", f"{debut} : {noms}", "ecran", avant={k: avant.get(k) for k in ordinaires},
               apres={k: apres[k] for k in ordinaires}, annulable=True)
    if secrets:
        noms = ", ".join(_libelle_reglage(k) for k in secrets)
        _noter("reglage-secret", f"{debut} : {noms}", "ecran")


def _defaire_reglage(avant, apres) -> None:
    """Annuleur du journal : remet l'ancienne valeur seulement si la valeur actuelle est encore celle d'après (vérifié et
    écrit sous le même verrou). Permis en lecture seule : les réglages sont internes à l'appli (charte § 8)."""
    try:
        ETAT["reglages"].changer_si(apres or {}, avant or {})
    except maison.ValeurChangee as exc:
        raise historique.PlusAnnulable("Ce réglage a changé depuis : rien n'a été remis.") from exc


def _defaire_changement_film(avant, apres) -> None:
    """Annuleur du verdict et d'« Ignorer » : remet l'état d'avant SEULEMENT si le film est encore tel que la ligne l'a
    laissé (même fichier, même état, même verdict, même « ignoré »). Vérification et écriture dans une seule transaction."""
    avant, apres = avant or {}, apres or {}
    film_id = apres.get("film")
    if not film_id or "film" not in avant:
        raise historique.PlusAnnulable("Cette ligne ne peut plus être annulée.")
    base: Base = ETAT["base"]
    if base.film(film_id) is None:
        raise historique.PlusAnnulable("Ce film n'est plus dans la liste : rien n'a été remis.")
    attendu = {k: apres[k] for k in ("etat", "verdict", "ignore", "signature") if k in apres}
    nouveau = {k: avant[k] for k in ("etat", "raisons", "verdict", "verdict_le", "ignore") if k in avant}
    if not base.changer_si(film_id, attendu, nouveau):
        raise historique.PlusAnnulable("Ce film a changé depuis : rien n'a été remis.")


def _noter_reprise(film_id: int, phrase: str, detail: str | None = None):
    return _noter("reprise", phrase, "automatique", film_id, detail=detail)


def _cles_migrees(j) -> set[str]:
    """Les clés de reprise déjà posées dans journal.db (table `migrations` du module commun)."""
    try:
        c = sqlite3.connect(f"file:{j.chemin}?mode=ro", uri=True, timeout=5)
        try:
            return {r[0] for r in c.execute("SELECT cle FROM migrations")}
        finally:
            c.close()
    except sqlite3.Error:
        return set()


def _reprendre_anciennes_corrections(base: Base, j) -> None:
    """Migration sans perte (S2) : toute correction de la table `corrections` qui n'est pas encore au Journal y entre,
    NON annulable et jamais purgée. Une clé stable par correction (`correction-<id>`, table `migrations` du journal) : pas de
    marque globale. Une correction faite par l'appli depuis la 0.7.0 pose sa clé dès son début (`Atelier.marquer`) : elle
    n'est jamais reprise en double. Une base de corrections restaurée en arrière, ou un journal refait, se rattrape donc
    seul au démarrage suivant. `journal.migrer` ne sait pas ranger {"film": id} : ces lignes n'ont pas de numéro de film
    (elles n'apparaissent pas dans l'historique d'une fiche). Toute erreur est notée, jamais bloquante."""
    try:
        deja = _cles_migrees(j)
        for r in reversed(base.corrections(limite=100000)):            # de la plus ancienne à la plus récente
            cle = f"correction-{r['id']}"
            if cle in deja:
                continue
            nom = fiche.libelle_titre(r["titre"])
            message = (r["message"] or "").strip()
            if r["etat"] == "fait":
                phrase = f"Corrigé : « {nom} »."
            elif r["etat"] == "echec":
                phrase = f"Échec : la correction de « {nom} » a été refusée" + (f". {message}" if message else ".")
            elif r["etat"] == "a_verifier":
                phrase = f"Correction de « {nom} » arrêtée, à vérifier" + (f" : {message}" if message else ".")
            else:
                phrase = f"Correction de « {nom} » commencée."
            dans_la_phrase = bool(message) and message in phrase                # pas deux fois le même texte
            detail = " ; ".join(x for x in (
                f"Durée : {int((r['duree_s'] or 0) // 60)} min" if r["duree_s"] else "",
                f"Étape : {r['etape']}" if r["etape"] else "", r["plex"] or "",
                "" if dans_la_phrase else message) if x)
            j.migrer([{"phrase": phrase, "le": r["fin"] or r["debut"], "origine": "ecran", "service": None,
                       "detail": detail or None}], cle)
    except Exception as exc:                                       # noqa: BLE001
        journal.warning("reprise des anciennes corrections au journal ratée (%s)", maison.message_erreur(exc))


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


def _originaux_a_remettre() -> list[dict]:
    """Les films dont l'original est à remettre à la main : un film reste dans la liste tant que son fichier n'est pas
    revenu à son chemin (la liste se vide d'elle-même quand c'est fait)."""
    base: Base | None = ETAT.get("base")
    if base is None:
        return []
    tous = base.originaux_a_remettre()
    restants = [x for x in tous if not os.path.lexists(x.get("chemin", ""))]
    if len(restants) != len(tous):
        try:
            base.garder_originaux_a_remettre(restants)
        except sqlite3.Error:
            pass
    return restants


def _tuiles_a_traiter() -> list[dict]:
    """Contrat 4 : les tuiles de l'écran « À traiter », avec le MÊME calcul que l'écran (GET /api/resume :
    `a_traiter`, c'est-à-dire les états sans les films ignorés, puis `langue` de _resume_langue, puis `donnees_ecriture`). Les ids sont ceux des éléments de l'écran. Ne sont pas
    publiés : « VFQ écartés » et « VFQ dans le stock », qui informent sans rien attendre de Julien."""
    c = ETAT["base"].compteurs_a_traiter()          # 0.7.0 : sans les films ignorés
    langue = _resume_langue()
    tuiles = [
        {"id": "a-corriger", "nom": "À corriger", "nombre": c.get("a_corriger", 0)},
        {"id": "echec-correction", "nom": "Échecs de correction", "nombre": c.get("echec_correction", 0)},
        {"id": "a-verifier", "nom": "À vérifier", "nombre": c.get("a_verifier", 0)},
        {"id": "echec-analyse", "nom": "Échecs d'analyse", "nombre": c.get("echec", 0)},
        {"id": "langue-signale", "nom": "À regarder",
         "nombre": langue["controles"].get("signale", 0) + langue["controles"].get("echec", 0)},
        {"id": "langue-equipes", "nom": "Équipes à exclure", "nombre": langue["equipes"]},
    ]
    restants = _originaux_a_remettre()
    if restants:                                    # 0.7.0 : une reprise n'a pas pu remettre l'original depuis la corbeille
        tuiles.append({"id": "original-a-remettre", "nom": "Original à remettre", "nombre": len(restants)})
    if not ETAT.get("donnees_ecriture", True):      # 0.7.0 : le dossier de données refuse l'écriture (jamais acceptable)
        tuiles.append({"id": ID_TUILE_DONNEES, "nom": "Dossier de données", "nombre": 1})
    return tuiles


@app.middleware("http")
async def _meme_origine_des_fiches(request: Request, appel):
    """0.7.1 (relecture d'Ultron sur Gazette 0.37.0) : « Vérifier » d'une fiche (POST /api/maison/services/{id}/verifier)
    passe par la route du socle, montée avant la garde : le contrôle de même origine est refait ici, plus à l'extérieur.
    L'Anneau appelle depuis son serveur, sans en-tête de navigateur : rien à refuser."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith(maison.CHEMIN_SERVICES + "/"):
        try:
            _origine_permise(request)
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return await appel(request)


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
    c = base.compteurs_a_traiter() if base else {}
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


# ================================================================ état du dossier de données et de l'écriture (0.7.0)

@app.get("/api/etat")
def etat():
    cfg: Config = ETAT["cfg"]
    return {"donnees_ecriture": bool(ETAT.get("donnees_ecriture")), "lecture_seule": cfg.lecture_seule,
            "origine_lecture_seule": cfg.origine_lecture_seule}


# ================================================================ journal des versions (0.7.0)

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"    # dans l'image : /app/CHANGELOG.md (Dockerfile)


@app.get("/api/changelog")
def changelog():
    """Les 10 dernières versions (Markdown brut, jamais d'HTML) : {"version", "versions": [{version, date, titre, texte}]}."""
    cfg: Config = ETAT["cfg"]
    return {"version": __version__, "versions": maison.lire_changelog(cfg.changelog or CHANGELOG, 10)}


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
    echec = None
    if ligne["etat"] == "echec":                    # 0.7.0 : l'échec en phrase lisible, le texte brut replié dans « detail »
        premiere = str(raisons[0]) if raisons else ""
        echec = {**fiche.phrase_echec(premiere), "cause": fiche.cause_echec(premiere)}
        raisons = [echec["phrase"]]
    raisons = fiche.moderniser_dates(raisons)            # « le 20/12/2026 à 14:05 » -> « le 20 déc. 2026 à 14:05 »
    return {"id": ligne["id"], "titre": ligne["titre"], "titre_affiche": fiche.libelle_titre(ligne["titre"]),
            "taille": ligne["taille"], "largeur": ligne["largeur"], "hauteur": ligne["hauteur"], "codec": ligne["codec"],
            "profil": profil_libelle, "images": ligne["images"], "plages": plages,
            "etat": ligne["etat"], "etat_libelle": regles.ETATS.get(ligne["etat"], ligne["etat"]),
            "raisons": raisons, "echec": echec, "duree_s": ligne["duree_s"], "analyse_le": ligne["analyse_le"],
            "signature": f"{ligne['taille']}-{ligne['mtime_ns']}", "vu_projecteur": ligne["vu_projecteur"],
            "verdict": ligne["verdict"], "ignore": bool(ligne["ignore"]),
            "file_position": (positions or {}).get(ligne["id"])}


@app.get("/api/films")
def lister_films(etat: str = "", q: str = "", limite: int = 200, decalage: int = 0, ignores: str = ""):
    """0.7.0 : plus de nom de fichier ni de chemin dans la liste (seulement dans la fiche) ; `titre_affiche`, `verdict`,
    `ignore` ; `ignores=non` écarte les films ignorés (l'écran À traiter), `ignores=oui` ne garde qu'eux."""
    if ignores not in ("", "oui", "non"):
        raise HTTPException(400, "« ignores » vaut « oui » ou « non ».")
    lignes, total = ETAT["base"].films(etat=etat, recherche=q, limite=limite, decalage=decalage, ignores=ignores)
    positions = ETAT["base"].file_positions()
    # « occupe » : une correction tourne ou la file n'est pas vide → le bouton du film dit « Ajouter à la file »
    return {"total": total, "films": [_film(r, positions) for r in lignes], "occupe": ETAT["atelier"].occupe()}


def _historique_du_film(film_id: int, n: int = 20) -> list[dict]:
    """Les lignes du journal qui parlent de ce film (20 au plus, la plus récente d'abord) : relues dans journal.db, où
    chaque ligne d'un film porte {"film": numéro} dans `apres`. Jamais d'erreur : journal absent ou illisible = liste vide."""
    j = ETAT.get("journal")
    if j is None:
        return []
    try:
        c = sqlite3.connect(f"file:{j.chemin}?mode=ro", uri=True, timeout=5)
        c.row_factory = sqlite3.Row
        try:
            lignes = c.execute("SELECT id, le, phrase, origine, annulable, annulee, detail FROM lignes "
                               "WHERE json_extract(apres, '$.film') = ? ORDER BY ts DESC, id DESC LIMIT ?",
                               (int(film_id), int(n))).fetchall()
        finally:
            c.close()
    except sqlite3.Error as exc:
        journal.warning("historique du film illisible (%s)", maison.message_erreur(exc))
        return []
    return [{"id": r["id"], "le": r["le"], "phrase": r["phrase"], "origine": r["origine"],
             "annulable": bool(r["annulable"]) and not r["annulee"], "annulee": bool(r["annulee"]), "detail": r["detail"]}
            for r in lignes]


def _dossier_relatif(cfg: Config, chemin: str) -> str:
    dossier = Path(chemin).parent
    try:
        if cfg.films_root:
            return dossier.relative_to(cfg.films_root).as_posix()
    except ValueError:
        pass
    return dossier.name


DELAI_LIEN_S = 3.0          # attente maximale d'un lien (Radarr ou Plex) dans la fiche


@app.get("/api/films/{film_id}")
async def fiche_du_film(film_id: int):
    """La fiche d'un film (0.7.0) : tout ce que l'écran montre en ouvrant un film. Les liens vers Radarr et Plex sont
    `null` quand le service n'est pas relié, ne répond pas ou ne connaît pas le film : jamais d'erreur de page."""
    base: Base = ETAT["base"]
    ligne = base.film(film_id)
    if ligne is None:
        raise HTTPException(404, "Film inconnu.")
    cfg: Config = ETAT["cfg"]
    d = _film(ligne, base.file_positions())
    titre = fiche.titre_affiche(ligne["titre"])
    annuaire: liens.Annuaire = ETAT["annuaire"]

    async def avec_delai(fonction, *args):
        """Au plus DELAI_LIEN_S par lien : passé ce délai le lien est `null` ; le calcul continue dans son fil et remplit la
        mémoire de l'annuaire, la fiche rouverte aura son lien."""
        try:
            return await asyncio.wait_for(asyncio.to_thread(fonction, *args), DELAI_LIEN_S)
        except Exception:                                    # noqa: BLE001 — un lien manquant n'est jamais une erreur de page
            return None

    async def lien_radarr():
        return await avec_delai(annuaire.lien_radarr, ETAT["radarr"], cfg.radarr_racine, cfg.films_root, ligne["chemin"])

    async def lien_plex():
        return await avec_delai(annuaire.lien_plex, ETAT["plex"], ligne["chemin"], titre["titre"])

    radarr_url, plex_url = await asyncio.gather(lien_radarr(), lien_plex())
    try:
        raisons_brutes = json.loads(ligne["raisons"] or "[]")
    except ValueError:
        raisons_brutes = []
    return {
        "id": ligne["id"], "titre": titre["titre"], "annee": titre["annee"], "imdb": titre["imdb"],
        "titre_affiche": d["titre_affiche"], "fichier": ligne["fichier"], "dossier": _dossier_relatif(cfg, ligne["chemin"]),
        "taille": ligne["taille"], "etat": ligne["etat"], "libelle": d["etat_libelle"], "raisons": d["raisons"],
        "echec": d["echec"],
        "consigne": fiche.consigne_a_verifier({**dict(ligne), "raisons": raisons_brutes}) if ligne["etat"] == "a_verifier" else None,
        "profil": d["profil"], "compat": ligne["compat"], "largeur": ligne["largeur"], "hauteur": ligne["hauteur"],
        "codec": ligne["codec"], "images": ligne["images"], "duree_s": ligne["duree_s"], "analyse_le": ligne["analyse_le"],
        "zones_l5": fiche.zones_l5_resume(ligne["plages_l5"]),
        "verdict": ligne["verdict"], "verdict_le": ligne["verdict_le"], "ignore": bool(ligne["ignore"]),
        "vu_projecteur": ligne["vu_projecteur"], "signature": d["signature"],
        "en_file": d["file_position"] is not None, "file_position": d["file_position"],
        "liens": {"radarr": radarr_url, "plex": plex_url},
        "historique": _historique_du_film(ligne["id"]),
        "gestes": fiche.gestes_du_film(ligne["etat"], raisons_brutes, ligne["verdict"], bool(ligne["ignore"])),
    }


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
        # 0.7.0 : ce qui attend une décision, SANS les films ignorés (c'est le calcul de l'écran « À traiter » et du
        # contrat 4) ; `compteurs` reste le stock entier (la ligne discrète de la Salle)
        "a_traiter": {**base.compteurs_a_traiter(), "ignores": base.nombre_ignores(),
                      "originaux_a_remettre": len(_originaux_a_remettre())},
        "donnees_ecriture": bool(ETAT.get("donnees_ecriture", True)),
        "total": sum(c.values()),
        "en_cours": {"titre": cours["titre"], "depuis": moteur.en_cours_depuis} if cours else None,
        # Estimation : films à corriger, place qu'ils pèsent, durée à 45 min pour 13 Go
        "estimation": {"a_corriger": c.get("a_corriger", 0), "go": round(go, 1),
                       "minutes": round(go * MINUTES_POUR_13_GO / 13)},
        "outils": ETAT["versions"],
        "corrections": {"vus_projecteur": base.nombre_vus_projecteur(), "objectif_vus": 10,
                        "vus_phrase": fiche.phrase_vus(base.nombre_vus_projecteur(), 10),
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
        compte = await ETAT["moteur"].parcours(relancer_echecs=True)
        _noter("parcours", f"Parcours relancé : {compte['nouveaux']} film(s) nouveau(x), {compte['modifies']} changé(s), "
                           f"{compte['retires']} retiré(s), {compte['relances']} échec(s) d'analyse relancé(s).", "ecran")
        return {"ok": True, **compte}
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
    _origine_permise(request)


def _origine_permise(request: Request) -> None:
    """Origin / Sec-Fetch-Site ne doivent pas montrer un autre site (sans exiger de JSON : le middleware l'applique à toute
    écriture sous /api/)."""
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
    _noter("file", f"« {fiche.libelle_titre(film['titre'])} » ajouté à la file de corrections.", "ecran", film["id"])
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
    if ajoutes:
        _noter("file", f"Tout ajouté à la file de corrections : {ajoutes} film(s).", "ecran")
    return {"ok": True, "ajoutes": ajoutes, "file": ETAT["base"].file_taille()}


@app.post("/api/file/{film_id}/retirer")
async def retirer_de_la_file(film_id: int, request: Request):
    """Retire un film de la file (jamais celui en cours de correction : il n'y est plus)."""
    await _corps_json(request)
    film = ETAT["base"].film(film_id)
    if not ETAT["atelier"].retirer(film_id):
        raise HTTPException(404, "Ce film n'est pas dans la file.")
    if film is not None:
        _noter("file", f"« {fiche.libelle_titre(film['titre'])} » retiré de la file de corrections.", "ecran", film["id"])
    return {"ok": True, "file": ETAT["base"].file_taille()}


@app.post("/api/films/{film_id}/vu")
def vu_au_projecteur(film_id: int, request: Request):
    _meme_origine(request)
    if not ETAT["base"].marquer_vu(film_id):
        raise HTTPException(409, "Seul un film corrigé peut être noté « vu au projecteur ».")
    film = ETAT["base"].film(film_id)
    _noter("vu", f"« {fiche.libelle_titre(film['titre'])} » noté « vu au projecteur ».", "ecran", film_id)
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
    _noter("rearmement", "Corrections réarmées.", "ecran")
    return {"ok": True}


# ================================================================ gestes sur un film (0.7.0)

def _film_ou_404(film_id: int):
    film = ETAT["base"].film(film_id)
    if film is None:
        raise HTTPException(404, "Film inconnu.")
    return film


def _signature(film) -> str:
    return f"{film['taille']}-{film['mtime_ns']}"


@app.post("/api/films/{film_id}/verdict")
async def donner_verdict(film_id: int, request: Request):
    """Verdict au projecteur sur un film « à vérifier » : {"verdict": "bon" | "bande"}. « bon » : le film passe « DV correct »
    et sort d'À traiter ; « bande » : il reste « à vérifier », signalé. Permis en lecture seule (rien n'est écrit hors de la
    base de l'appli). Annulable depuis le Journal, seulement si le film n'a pas changé depuis."""
    corps = await _corps_json(request)
    verdict = corps.get("verdict")
    if verdict not in ("bon", "bande"):
        raise HTTPException(400, "Verdict attendu : « bon » ou « bande ».")
    base: Base = ETAT["base"]
    film = _film_ou_404(film_id)
    signature_vue = corps.get("signature")          # facultative : celle que l'écran a affichée
    if signature_vue is not None and str(signature_vue) != _signature(film):
        raise HTTPException(409, "Le film a changé depuis l'affichage : recharge la page.")
    if film["etat"] != "a_verifier":
        raise HTTPException(409, "Seul un film « à vérifier » reçoit un verdict.")
    if film["verdict"] == verdict:
        return {"ok": True, "deja": True, "etat": film["etat"], "verdict": verdict}
    maintenant = datetime.now().astimezone()
    raisons_avant = json.loads(film["raisons"] or "[]")
    if verdict == "bon":
        # « bon » : le film sort d'À traiter pour de bon, un éventuel « ignoré » tombe (l'ancienne valeur est dans `avant`)
        nouveau = {"etat": "correct", "raisons": [fiche.phrase_verdict_bon(maintenant.date().isoformat())],
                   "verdict": "bon", "verdict_le": maintenant.isoformat(timespec="seconds"), "ignore": False}
        phrase = f"Verdict sur « {fiche.libelle_titre(film['titre'])} » : bon, aucune bande vue au projecteur."
    else:
        nouveau = {"etat": "a_verifier",
                   "raisons": [*fiche.sans_verdict(raisons_avant), fiche.phrase_bande(film["profil"], film["compat"])],
                   "verdict": "bande", "verdict_le": maintenant.isoformat(timespec="seconds")}
        phrase = f"Verdict sur « {fiche.libelle_titre(film['titre'])} » : bande visible au projecteur."
    attendu = {"etat": "a_verifier", "verdict": film["verdict"], "ignore": bool(film["ignore"]), "signature": _signature(film)}
    if not base.changer_si(film["id"], attendu, nouveau):
        raise HTTPException(409, "Le film a changé depuis l'affichage : recharge la page.")
    signature = _signature(film)
    _noter("verdict", phrase, "ecran", film["id"],
           avant={"etat": "a_verifier", "raisons": raisons_avant, "verdict": film["verdict"], "verdict_le": film["verdict_le"],
                  "ignore": bool(film["ignore"])},
           apres={"etat": nouveau["etat"], "verdict": verdict, "ignore": nouveau.get("ignore", bool(film["ignore"])),
                  "signature": signature}, annulable=True)
    return {"ok": True, "etat": nouveau["etat"], "verdict": verdict, "raisons": nouveau["raisons"]}


@app.post("/api/films/{film_id}/relancer")
async def relancer_analyse(film_id: int, request: Request):
    """Relance l'analyse d'un échec d'analyse : {"plus_de_temps": false | true}. Avec plus de temps, le délai de dovi_tool
    est multiplié par 3 (18 h au plus) pour cette analyse, puis remis à 1. 409 si le film n'est pas en échec d'analyse."""
    corps = await _corps_json(request)
    plus = corps.get("plus_de_temps", False)
    if not isinstance(plus, bool):
        raise HTTPException(400, "« plus_de_temps » vaut vrai ou faux.")
    film = _film_ou_404(film_id)
    if film["etat"] != "echec":
        raise HTTPException(409, "Seul un échec d'analyse peut être relancé.")
    if not ETAT["base"].relancer_analyse(film["id"], plus):
        raise HTTPException(409, "Le film a changé depuis l'affichage : recharge la page.")
    ETAT["moteur"].reveiller()
    _noter("relance", f"Analyse de « {fiche.libelle_titre(film['titre'])} » relancée"
                      f"{' avec plus de temps' if plus else ''}.", "ecran", film["id"])
    return {"ok": True, "etat": "en_attente", "plus_de_temps": plus}


@app.post("/api/films/{film_id}/ignorer")
async def ignorer_film(film_id: int, request: Request):
    """{"ignore": true | false} : un film ignoré ne compte plus dans les nombres d'À traiter (il reste dans la liste de la
    Salle, avec « Ignoré »). Pour un échec d'analyse ou un film « à vérifier ». Annulable depuis le Journal."""
    corps = await _corps_json(request)
    voulu = corps.get("ignore")
    if not isinstance(voulu, bool):
        raise HTTPException(400, "« ignore » vaut vrai ou faux.")
    film = _film_ou_404(film_id)
    if film["etat"] not in fiche.ETATS_IGNORABLES:
        raise HTTPException(409, "On n'ignore qu'un échec d'analyse ou un film « à vérifier ».")
    if bool(film["ignore"]) == voulu:
        return {"ok": True, "deja": True, "ignore": voulu}
    if not ETAT["base"].changer_si(film["id"], {"etat": film["etat"], "ignore": not voulu, "signature": _signature(film)},
                                   {"ignore": voulu}):
        raise HTTPException(409, "Le film a changé depuis l'affichage : recharge la page.")
    nom = fiche.libelle_titre(film["titre"])
    _noter("ignorer", f"« {nom} » ignoré : il ne compte plus dans À traiter." if voulu else f"« {nom} » n'est plus ignoré.",
           "ecran", film["id"], avant={"ignore": not voulu}, apres={"etat": film["etat"], "ignore": voulu,
                                                                   "signature": _signature(film)}, annulable=True)
    return {"ok": True, "ignore": voulu}


MESSAGE_RETELECHARGER = ("Recherche lancée dans Radarr. Radarr ne prend un autre fichier que s'il est meilleur que celui-ci ; "
                         "sinon, supprime ce fichier dans Radarr. L'analyse repart au prochain parcours du dossier (une fois "
                         "par jour) ou avec « Relancer le parcours ».")


@app.post("/api/films/{film_id}/retelecharger")
async def retelecharger(film_id: int, request: Request):
    """« Retélécharger (Radarr) » : lance dans Radarr une recherche de REMPLACEMENT (commande MoviesSearch). Rien n'est
    supprimé ; le film reste en échec, et l'analyse repart au prochain parcours du dossier (ou « Relancer le parcours »).
    Radarr ne prend un autre fichier que s'il est meilleur. 409 si le film n'est pas en échec d'analyse, en lecture seule
    (refusée deux fois : ici, puis par le client Radarr juste avant l'écriture) ou si Radarr n'est pas relié ; 404 si Radarr ne connaît pas ce film ; 503 s'il ne répond pas."""
    await _corps_json(request)
    film = _film_ou_404(film_id)
    exiger_ecriture("Radarr")
    if film["etat"] != "echec":
        raise HTTPException(409, "« Retélécharger » ne se propose que pour un échec d'analyse.")
    radarr: Radarr = ETAT["radarr"]
    if not radarr.regle:
        raise HTTPException(409, "Radarr n'est pas relié : la recherche de remplacement est impossible.")
    cfg: Config = ETAT["cfg"]
    try:
        trouve = await asyncio.to_thread(ETAT["annuaire"].film_radarr, radarr, cfg.radarr_racine, cfg.films_root,
                                         film["chemin"], True)
        if trouve is None:
            raise HTTPException(404, "Radarr ne connaît pas ce film : aucune recherche n'a été lancée.")
        await asyncio.to_thread(radarr.rechercher, int(trouve["id"]))
    except ErreurRadarr as exc:
        raise HTTPException(503, f"Radarr n'a pas pu lancer la recherche : {maison.masquer_secrets(str(exc))}") from exc
    _noter("recherche", f"Recherche de remplacement lancée dans Radarr pour « {fiche.libelle_titre(film['titre'])} ».",
           "ecran", film["id"], service="radarr")
    return {"ok": True, "message": MESSAGE_RETELECHARGER}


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
        films.append({"id": r["id"], "titre": r["titre"], "titre_affiche": fiche.libelle_titre(r["titre"]),
                      "etat": r["etat"], "raisons": raisons, "lu_le": r["lu_le"]})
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
    _noter("langue", f"Équipe « {str(corps.get('equipe', '')).strip()} » exclue du format « MULTi présumé VFF » de Radarr.",
           "ecran", service="radarr")
    return {"ok": True, "exclues": equipes}


# ================================================================ réglages (contrat 2)
# Réglages internes de l'appli : les changer ou les restaurer est permis même en lecture seule.

@app.get("/api/reglages")
def lire_reglages():
    # 0.7.0 : un réglage secret n'y serait que {"regle", "fin"} (il n'y en a pas, voir REGLAGES_SECRETS) ; `noms` : la table
    # des libellés, la même que celle du Journal
    return {"reglages": ETAT["reglages"].vue(), "noms": REGLAGES_LIBELLES}


@app.put("/api/reglages")
def changer_reglages(corps=Body(...)):
    if not isinstance(corps, dict):
        raise HTTPException(400, "Réglages attendus sous la forme {clé: valeur}.")
    reglages = ETAT["reglages"]
    try:
        avant, apres = reglages.changer_avec_avant(corps)
    except maison.ValeurRefusee as exc:
        return JSONResponse({"detail": f"Valeur refusée : {exc}.", "champ": exc.champ}, status_code=400)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"Valeur refusée : {exc}.") from exc
    _noter_reglages(avant, apres)
    return {"reglages": reglages.vue()}


# ================================================================ sauvegarde (contrat de sauvegarde 1)

@app.get("/externe/sauvegarde")
def externe_sauvegarde(request: Request):
    """Lue chaque nuit par l'Anneau, avec le jeton commun. Réglages publics et version seulement."""
    acceptes = maison.jetons()
    if not acceptes:
        raise HTTPException(404, "Not Found")                 # MAISON_JETON vide : porte fermée
    if not maison.jeton_valide(maison.jeton_propose(request.headers), acceptes):
        raise HTTPException(401, "Jeton commun manquant ou invalide.")
    return maison.sauvegarde(APPLI, __version__, ETAT["reglages"].publics(), exclus=EXCLUS_SAUVEGARDE)


def _demander_anneau(le: str = "") -> dict:
    """Demande à l'Anneau ; ses pannes deviennent des messages clairs (404 rien à restaurer, 503 injoignable)."""
    if le:
        try:
            if not JOUR.match(le):
                raise ValueError(le)
            date.fromisoformat(le)                                # « 2026-13-45 » a la bonne forme mais n'est pas une date
        except ValueError as exc:
            raise HTTPException(400, "Date attendue sous la forme AAAA-MM-JJ.") from exc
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
            "differences": maison.differences(ETAT["reglages"].publics(), sauve["reglages"], EXCLUS_SAUVEGARDE)}


@app.post("/api/restaurer")
def restaurer(corps: dict = Body(...)):
    le = str(corps.get("le", ""))
    if not le:
        raise HTTPException(400, "Choisis la date de la sauvegarde à restaurer.")
    sauve = _demander_anneau(le)
    reglages = ETAT["reglages"]
    avant: dict = {}                           # valeurs d'avant, prises sous le verrou à chaque changement
    appliques, ignores = [], []
    for d in maison.differences(reglages.publics(), sauve["reglages"], EXCLUS_SAUVEGARDE):
        try:
            d_avant, _ = reglages.changer_avec_avant({d["cle"]: d["sauve"]})
            avant.setdefault(d["cle"], d_avant[d["cle"]])
            appliques.append(d["cle"])
        except (TypeError, ValueError):
            ignores.append(d["cle"])          # valeur d'une ancienne version qui n'a plus le bon type
    journal.warning("réglages restaurés depuis la sauvegarde du %s : %s", le, ", ".join(appliques) or "aucun")
    if appliques:
        apres_tout = reglages.tout()
        _noter_reglages(avant, {k: apres_tout[k] for k in appliques},
                        f"Réglages restaurés depuis la sauvegarde du {historique.date_courte(le)}")
    return {"le": le, "appliques": appliques, "ignores": ignores, "reglages": reglages.vue()}


# ================================================================ journal commun (0.7.0)
# AVANT la route qui sert l'interface (adresse fourre-tout), APRÈS la garde et la lecture seule.
historique.monter(app, lambda r: "sessions" in ETAT and ETAT["sessions"].connecte(r.cookies), exiger_ecriture)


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
