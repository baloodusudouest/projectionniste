"""Analyse d'un film (pré-filtre ffprobe, zones utiles L5 par dovi_tool, bandes mesurées par ffmpeg) et moteur de fond.

Le film n'est jamais ouvert en écriture : ffprobe et dovi_tool le lisent, et leurs fichiers temporaires vont dans
<données>/travail/<film>, effacé après chaque film (et purgé au démarrage). Un film à la fois, priorité basse.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import threading
import time
from pathlib import Path

from . import maison
from .base import Base, maintenant
from .config import Config
from .outils import (ErreurOutil, FichierIllisible, PasDeRpu, delai_selon_taille, extraire_l5, mesurer_bandes,
                     sonder_video)
from .parcours import ErreurParcours, parcourir
from .regles import decider, decider_avec_mesure, lire_presets

journal = logging.getLogger("projectionniste")

TACHE_PARCOURS = "parcours-quotidien"
TACHE_ANALYSE = "analyse"
PERIODE_PARCOURS_S = 86400
DOSSIER_TRAVAIL = "travail"


def purger_travail(data: Path) -> None:
    """Au démarrage : efface les restes d'une analyse interrompue."""
    racine = data / DOSSIER_TRAVAIL
    if racine.is_dir():
        shutil.rmtree(racine, ignore_errors=True)


def analyser(film: Path, data: Path, delai_x: int = 1) -> dict:
    """Analyse un film, du plus léger au plus lourd. Rend le résultat à enregistrer :
    {etat, raisons, largeur, hauteur, codec, profil, compat, images, plages_l5, duree_s}.
    Un outil qui échoue donne « echec » avec un message masqué (maison.message_erreur), jamais une exception.
    0.7.0 : `delai_x` (1 ou 3, geste « Relancer avec plus de temps ») multiplie le délai de la lecture complète (dovi_tool)."""
    debut = time.monotonic()
    res: dict = {"etat": "echec", "raisons": [], "largeur": None, "hauteur": None, "codec": None, "profil": None,
                 "compat": None, "images": None, "plages_l5": None}
    travail = None
    try:
        # 1. Pré-filtre sans lecture complète. Avenant § B.2 : la présence de DV est lue AVANT le codec.
        sonde = sonder_video(film)
        res.update(codec=sonde["codec"], largeur=sonde["largeur"], hauteur=sonde["hauteur"])
        dv = sonde["dv"]
        if dv == "inconnu":
            # ffprobe n'a pas pu lire le fichier, mkvmerge si : seul un HEVC peut porter une RPU qu'on sait lire
            if sonde["codec"] != "hevc":
                res.update(etat="sans_dv", raisons=[f"Codec {sonde['codec'] or 'inconnu'}, lu par mkvmerge (ffprobe a échoué) : "
                                                    "pas de Dolby Vision lisible."])
            else:
                travail = _dossier_travail(data)
                try:
                    extraire_l5(film, travail, delai=_delai_lecture(film, delai_x))
                except PasDeRpu:
                    res.update(etat="sans_dv", raisons=["HEVC lu par mkvmerge (ffprobe a échoué) : aucune RPU Dolby Vision."])
                else:
                    res.update(etat="a_verifier", raisons=["ffprobe n'a pas pu lire le fichier (mkvmerge si) : le profil Dolby Vision "
                                                           "est inconnu, à vérifier à la main."])
        elif dv is None:
            res.update(etat="sans_dv", raisons=["Pas de configuration Dolby Vision dans le fichier."])
        elif sonde["codec"] != "hevc":
            res.update(profil=dv["profil"], compat=dv["compat"], etat="non_pris_en_charge",
                       raisons=[f"Dolby Vision dans le codec {sonde['codec'] or 'inconnu'} : seul HEVC est pris en charge."])
        else:
            res.update(profil=dv["profil"], compat=dv["compat"])
            if dv["el"] or dv["profil"] != 8:
                # 2. profils 5, 7, 10 ou couche d'amélioration : hors périmètre (tout autre profil que 8 aussi)
                motif = ("avec couche d'amélioration" if dv["el"]
                         else f"profil {dv['profil']}" if dv["profil"] is not None else "profil inconnu")
                res.update(etat="non_pris_en_charge", raisons=[f"Dolby Vision {motif} : seul le profil 8.1 est pris en charge."])
            elif dv["compat"] != 1:
                libelle = f"8.{dv['compat']}" if dv["compat"] is not None else "8 (compatibilité inconnue)"
                res.update(etat="a_verifier", raisons=[f"Dolby Vision profil {libelle} : seul le 8.1 est analysé, à vérifier à la main."])
            else:
                # 3. profil 8.1 : lecture complète de la RPU, dans le dossier de travail
                travail = _dossier_travail(data)
                try:
                    export, images = extraire_l5(film, travail, delai=_delai_lecture(film, delai_x))
                except PasDeRpu:
                    res.update(etat="sans_dv", raisons=["Le fichier annonce du Dolby Vision mais ne contient aucune métadonnée "
                                                        "Dolby Vision (RPU) : traité comme sans DV."])
                else:
                    res.update(images=images, plages_l5=export)
                    # 4. décision des règles, puis mesure des bandes si elle peut la changer (avenant § B.7)
                    etat, raisons = decider(sonde["largeur"], sonde["hauteur"], lire_presets(export))
                    if etat in ("a_corriger", "a_verifier"):
                        mesures = mesurer_bandes(film, sonde["largeur"], sonde["hauteur"], sonde.get("duree_s"), sonde.get("ips"),
                                                 export)
                        etat, raisons = decider_avec_mesure(etat, raisons, sonde["largeur"], sonde["hauteur"], export, mesures)
                    res.update(etat=etat, raisons=raisons)
    except FichierIllisible as exc:
        res.update(etat="echec", raisons=[maison.masquer_secrets(str(exc).strip().splitlines()[0])[:maison.LONGUEUR_MESSAGE]])
    except ErreurOutil as exc:
        res.update(etat="echec", raisons=[maison.message_erreur(exc)])
    except Exception as exc:                        # noqa: BLE001 — un film en échec ne doit jamais arrêter la file
        journal.warning("analyse en échec (%s)", type(exc).__name__)
        res.update(etat="echec", raisons=[maison.message_erreur(exc)])
    finally:
        if travail is not None:
            shutil.rmtree(travail, ignore_errors=True)
    res["duree_s"] = round(time.monotonic() - debut, 2)
    return res


def _delai_lecture(film: Path, delai_x: int) -> float | None:
    """None (le délai de la taille, calculé par extraire_l5) sauf pour « plus de temps » : délai × 3, 18 h au plus."""
    if delai_x <= 1:
        return None
    return delai_selon_taille(film.stat().st_size, delai_x)


def _dossier_travail(data: Path) -> Path:
    (data / DOSSIER_TRAVAIL).mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="film-", dir=data / DOSSIER_TRAVAIL))


class ParcoursEnCours(Exception):
    """Un parcours est déjà en train de tourner."""


class Moteur:
    """Les deux tâches de fond : le parcours (au démarrage, puis une fois par jour, ou à la demande) et l'analyse
    (un film à la fois, dans un fil, priorité basse)."""

    def __init__(self, base: Base, cfg: Config):
        self.base = base
        self.cfg = cfg
        self._reveil = asyncio.Event()
        self._verrou_parcours = threading.Lock()
        self.dernier_parcours: dict | None = None
        self.en_cours_depuis: str | None = None
        self.verrou_lourd = threading.Lock()      # partagé avec l'atelier de correction : un seul travail lourd à la fois
        self.en_pause = lambda: False             # vrai pendant une correction : l'analyse attend (réveillée après)
        self.apres_analyse = lambda film_id, etat: None   # 0.5.0 : film devenu « à corriger » → file automatique

    def reveiller(self) -> None:
        self._reveil.set()

    # ---------------------------------------------------------------- parcours

    def _parcours_bloquant(self, relancer_echecs: bool) -> dict:
        if not self._verrou_parcours.acquire(blocking=False):
            raise ParcoursEnCours("Un parcours est déjà en cours.")
        try:
            compte = parcourir(self.base, self.cfg.films_root, relancer_echecs=relancer_echecs)
            self.dernier_parcours = {"le": maintenant(), **compte}
            return compte
        finally:
            self._verrou_parcours.release()

    async def parcours(self, relancer_echecs: bool = False) -> dict:
        """Un parcours (dans un fil) ; réveille l'analyse s'il y a du travail. Compté dans la tâche quotidienne."""
        async with maison.TACHES.tour_async(TACHE_PARCOURS):
            compte = await asyncio.to_thread(self._parcours_bloquant, relancer_echecs)
        self.reveiller()
        return compte

    async def boucle_parcours(self) -> None:
        while True:
            try:
                await self.parcours()
            except ParcoursEnCours:
                pass
            except ErreurParcours as exc:
                journal.warning("parcours impossible : %s", exc)
            except Exception as exc:                  # noqa: BLE001 — la boucle quotidienne ne meurt pas d'un tour raté
                journal.warning("parcours en échec (%s)", maison.message_erreur(exc))
            await asyncio.sleep(PERIODE_PARCOURS_S)

    # ---------------------------------------------------------------- analyse

    def _analyser_suivant(self) -> bool:
        """Prend le prochain film en attente, l'analyse, enregistre. Faux s'il n'y en avait pas, ou pendant une
        correction (l'atelier réveille l'analyse quand il a fini)."""
        if self.en_pause():
            return False
        with self.verrou_lourd:
            ligne = self.base.prendre_suivant()
            if ligne is None:
                self.en_cours_depuis = None
                return False
            self.en_cours_depuis = maintenant()
            try:
                resultat = analyser(Path(ligne["chemin"]), self.cfg.data, int(ligne["delai_x"] or 1))
                garde = self.base.enregistrer_resultat(ligne["id"], ligne["taille"], ligne["mtime_ns"], resultat)
            finally:
                self.en_cours_depuis = None
        if garde and resultat.get("etat") == "a_corriger":
            try:
                self.apres_analyse(ligne["id"], resultat["etat"])
            except Exception as exc:                  # noqa: BLE001 — la file automatique ne casse jamais l'analyse
                journal.warning("ajout automatique à la file en échec (%s)", maison.message_erreur(exc))
        return True

    async def boucle_analyse(self) -> None:
        while True:
            self._reveil.clear()
            try:
                while True:
                    async with maison.TACHES.tour_async(TACHE_ANALYSE):     # un tour par film : « ok » dès le premier
                        fait = await asyncio.to_thread(self._analyser_suivant)
                    if not fait:
                        break
            except Exception as exc:                  # noqa: BLE001 — base illisible, disque plein… : on réessaie plus tard
                journal.warning("analyse interrompue (%s)", maison.message_erreur(exc))
                await asyncio.sleep(60)
                continue
            await self._reveil.wait()
