"""Contrôle de la langue (0.3.0) : à l'import d'un film par Radarr, écarter une sortie qui n'a que du québécois.

Dossier `claude/projectionniste-0.3.0-vfq-dossier.md` (porte validée le 12/12/2026) et arbitrages d'Ultron :
- import signalé par le webhook de Radarr → file (gardée en base, reprise au redémarrage) → un contrôle à la fois ;
- le fichier peut arriver après le webhook (partage QNAP → Synology) : nouvel essai pendant 10 min ;
- VFQ seul, film qui n'est pas de VO française → sortie marquée en échec chez Radarr (liste noire, nouvelle
  recherche par Radarr), fichier supprimé par Radarr (il part dans la corbeille de Radarr, exigée réglée) ;
- VFQ seul, film de VO française → jamais supprimé ; sous-titres français complets demandés à Bazarr s'il n'y en a
  pas (nouvel essai jusqu'à 1 h si Bazarr ne connaît pas encore le film) ;
- au plus 3 écarts par film, puis signalement seulement ; import sans sortie connue (import manuel) : signalé ;
- lecture seule : tout est signalé, rien n'est écrit chez Radarr ni chez Bazarr ;
- stock (films déjà là) : langue lue en tâche de fond, signalée seulement.
Le dossier des films n'est jamais écrit par ce module.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path

from . import maison
from .bazarr import Bazarr, ErreurBazarr
from .base import Base
from .config import Config
from .langue import SANS_FR, VFF, VFQ, classer, lire_pistes, sous_titres_francais
from .outils import ErreurOutil
from .radarr import ErreurRadarr, Radarr, ajouter_equipe, equipes_de_condition

journal = logging.getLogger("projectionniste")

TACHE_CONTROLE = "controle-langue"
TACHE_STOCK = "langue-stock"
NOM_FORMAT_MULTI = "MULTi présumé VFF"
ECARTS_MAX_PAR_FILM = 3
SEUIL_EQUIPE = 2
ATTENTE_FICHIER_S = 600          # le fichier doit être visible au plus tard 10 min après le webhook
PAS_FICHIER_S = 15
ESSAIS_BAZARR_S = (0, 300, 600, 900, 1800)   # cumul : 0, 5, 15, 30, 60 min
PAUSE_STOCK_S = 0.2
PERIODE_STOCK_S = 3600
LANGUE_ORIGINALE_FRANCAISE = {"french", "français", "francais"}
EVENEMENTS_IMPORT = {"Download"}             # Radarr : import d'un téléchargement (nouveau ou mise à niveau)
DOSSIER_COPIES_FORMAT = "radarr-formats"


class RefusControle(Exception):
    """Une action demandée à la main ne peut pas se faire (lecture seule, Radarr pas réglé…)."""


def _chemin_local(chemin_radarr: str, racine_radarr: str, films_root: Path | None) -> Path:
    """Chemin vu par Radarr (`/Films/…` sur le QNAP) → chemin vu par Projectionniste (`FILMS_ROOT/…`)."""
    if not films_root or not racine_radarr:
        raise ErreurOutil("Correspondance des chemins non réglée (FILMS_ROOT et PROJECTIONNISTE_RADARR_RACINE).")
    racine = racine_radarr.rstrip("/")
    if not (chemin_radarr == racine or chemin_radarr.startswith(racine + "/")):
        raise ErreurOutil("Le fichier annoncé par Radarr n'est pas sous son dossier des films.")
    relatif = chemin_radarr[len(racine):].lstrip("/")
    if not relatif or any(p in ("..", "") for p in relatif.split("/")):
        raise ErreurOutil("Chemin annoncé par Radarr refusé.")
    return Path(films_root) / relatif


def lire_evenement(corps: dict) -> dict | None:
    """Ce qu'on garde du webhook de Radarr (rien d'autre n'est stocké). None : évènement à ignorer (Test, Grab…)."""
    if str(corps.get("eventType") or "") not in EVENEMENTS_IMPORT:
        return None
    film = corps.get("movie") or {}
    fichier = corps.get("movieFile") or {}
    sortie = corps.get("release") or {}
    if not film.get("id") or not fichier.get("path"):
        return None
    return {
        "radarr_id": int(film["id"]),
        "titre": f"{film.get('title') or 'Film'}" + (f" ({film['year']})" if film.get("year") else ""),
        "chemin": str(fichier["path"]),
        "fichier_id": int(fichier["id"]) if fichier.get("id") else None,
        "equipe": str(fichier.get("releaseGroup") or sortie.get("releaseGroup") or ""),
        "sortie": str(fichier.get("sceneName") or sortie.get("releaseTitle") or ""),
        "download_id": str(corps.get("downloadId") or ""),
        "mise_a_niveau": bool(corps.get("isUpgrade")),
    }


class Controleur:
    """File des contrôles d'import et lecture de langue du stock."""

    def __init__(self, base: Base, cfg: Config, radarr: Radarr, bazarr: Bazarr, dormir=time.sleep):
        self.base = base
        self.cfg = cfg
        self.radarr = radarr
        self.bazarr = bazarr
        self._dormir = dormir
        self._file: asyncio.Queue[int] | None = None
        self._reveil_stock = asyncio.Event()
        self.en_cours: int | None = None
        self.reglages_radarr: dict | None = None
        # 0.7.0 : journal commun. noter(quoi, phrase, origine) ; origine « externe » (le webhook de Radarr). Jamais bloquant.
        self.noter = lambda quoi, phrase, origine="externe": None

    # ---------------------------------------------------------------- réception

    def _assurer_file(self) -> asyncio.Queue:
        if self._file is None:
            self._file = asyncio.Queue()
        return self._file

    def recevoir(self, corps: dict) -> int | None:
        """Webhook reçu : un contrôle ouvert en base et mis en file. None si l'évènement est ignoré."""
        evt = lire_evenement(corps)
        if evt is None:
            return None
        cid = self.base.ouvrir_controle(evt["radarr_id"], evt["titre"], evt["sortie"], evt["equipe"], evt)
        self._assurer_file().put_nowait(cid)
        return cid

    def reprendre(self) -> int:
        """Au démarrage : les contrôles restés en attente repartent en file."""
        n = 0
        for ligne in self.base.controles_en_attente():
            self._assurer_file().put_nowait(int(ligne["id"]))
            n += 1
        return n

    async def boucle(self) -> None:
        file = self._assurer_file()
        while True:
            cid = await file.get()
            try:
                async with maison.TACHES.tour_async(TACHE_CONTROLE):
                    await asyncio.to_thread(self.traiter, cid)
            except Exception as exc:                  # noqa: BLE001 — déjà noté en base ; la file continue
                journal.warning("contrôle de langue en erreur (%s)", maison.message_erreur(exc))

    # ---------------------------------------------------------------- traitement d'un import

    def _attendre_fichier(self, chemin: Path) -> bool:
        fin = time.monotonic() + ATTENTE_FICHIER_S
        while True:
            try:
                if chemin.is_file() and os.access(chemin, os.R_OK):
                    return True
            except OSError:
                pass
            if time.monotonic() >= fin:
                return False
            self._dormir(PAS_FICHIER_S)

    def traiter(self, cid: int) -> str:
        """Traite un contrôle ; rend l'action notée. Toute erreur finit en « echec » avec un message court."""
        ligne = self.base.controle(cid)
        if ligne is None or ligne["action"] != "en_attente":
            return ligne["action"] if ligne else "inconnu"
        self.en_cours = cid
        try:
            evt = json.loads(ligne["evenement"])
            action, message, langue = self._traiter(evt)
        except (ErreurOutil, ErreurRadarr, ErreurBazarr) as exc:
            action, message, langue = "echec", maison.masquer_secrets(str(exc))[:maison.LONGUEUR_MESSAGE], None
        except Exception as exc:                      # noqa: BLE001 — jamais d'exception qui arrête la file
            action, message, langue = "echec", maison.message_erreur(exc), None
        finally:
            self.en_cours = None
        self.base.noter_controle(cid, action=action, message=message, langue=langue)
        self._journaliser(ligne["titre"], action)
        if action == "ecarte":
            journal.warning("langue : sortie écartée (VFQ seul), contrôle %d", cid)
        return action

    def _journaliser(self, titre: str, action: str) -> None:
        """Au journal commun : seulement ce qui a écrit chez Radarr ou Bazarr (sortie écartée, sous-titres demandés)."""
        phrase = {"ecarte": f"Sortie de « {titre} » écartée : seulement du québécois (liste noire, fichier dans la corbeille "
                            "de Radarr, nouvelle recherche).",
                  "sous_titres": f"Sous-titres français demandés à Bazarr pour « {titre} »."}.get(action)
        if phrase is None:
            return
        try:
            self.noter("langue", phrase, "externe")
        except Exception as exc:                      # noqa: BLE001 — le journal ne casse jamais un contrôle
            journal.warning("journal : ligne de langue non écrite (%s)", maison.message_erreur(exc))

    def _traiter(self, evt: dict) -> tuple[str, str, str | None]:
        chemin = _chemin_local(evt["chemin"], self.cfg.radarr_racine, self.cfg.films_root)
        if not self._attendre_fichier(chemin):
            return "signale", "Le fichier n'est pas visible depuis le NAS 10 min après l'import : à vérifier.", None
        lecture = lire_pistes(chemin)
        etat, raisons = classer(lecture.audio)
        if etat == VFF:
            return "garde", raisons[0], etat
        if etat == SANS_FR:
            return "signale", "Aucune piste audio française : rien n'est fait.", etat
        # VFQ seul
        film = self.radarr.film(evt["radarr_id"])
        langue_originale = str((film.get("originalLanguage") or {}).get("name") or "").strip().lower()
        if langue_originale in LANGUE_ORIGINALE_FRANCAISE:
            return self._vo_francaise(evt, lecture, chemin)
        return self._ecarter(evt)

    def _vo_francaise(self, evt: dict, lecture, chemin: Path) -> tuple[str, str, str]:
        if sous_titres_francais(lecture, chemin):
            return "garde", "Québécois, mais c'est la version originale du film ; sous-titres français déjà là.", VFQ
        if self.cfg.lecture_seule:
            return "signale", "Version originale québécoise sans sous-titres français : demande à Bazarr non faite (lecture seule).", VFQ
        if not self.bazarr.regle:
            return "signale", "Version originale québécoise sans sous-titres français : Bazarr n'est pas réglé.", VFQ
        derniere = None
        for attente in ESSAIS_BAZARR_S:
            if attente:
                self._dormir(attente)
            try:
                self.bazarr.demander_sous_titres(evt["radarr_id"], "fr")
                return "sous_titres", "Version originale québécoise : sous-titres français complets demandés à Bazarr.", VFQ
            except ErreurBazarr as exc:
                derniere = exc
                if not exc.inconnu:
                    break
        return "echec", f"Sous-titres non demandés : {derniere}", VFQ

    def _ecarter(self, evt: dict) -> tuple[str, str, str]:
        rid = evt["radarr_id"]
        if self.cfg.lecture_seule:
            return "signale", "Seulement du québécois : à écarter, mais rien n'est fait (lecture seule).", VFQ
        if self.base.ecarts_du_film(rid) >= ECARTS_MAX_PAR_FILM:
            return "signale", f"Seulement du québécois, mais déjà {ECARTS_MAX_PAR_FILM} sorties écartées pour ce film : à voir à la main.", VFQ
        reglages = self.radarr.reglages()
        self.reglages_radarr = reglages
        if not reglages["corbeille"]:
            return "signale", "Seulement du québécois, mais la corbeille de Radarr est désactivée : rien n'est supprimé.", VFQ
        if not evt.get("fichier_id"):
            return "signale", "Seulement du québécois, mais Radarr n'a pas donné le fichier importé : à voir à la main.", VFQ
        grab = self.radarr.sortie_telechargee(rid, evt.get("download_id") or "")
        if grab is None:
            return "signale", "Seulement du québécois, mais la sortie téléchargée est introuvable (import manuel ?) : à voir à la main.", VFQ
        self.radarr.marquer_echec(int(grab["id"]))
        try:
            self.radarr.supprimer_fichier(int(evt["fichier_id"]))
        except ErreurRadarr as exc:
            return "echec", f"Sortie mise en liste noire, mais fichier non supprimé : {exc}", VFQ
        if not reglages["recherche_apres_echec"]:
            self.radarr.rechercher(rid)
        suite = " L'ancien fichier VFF remplacé par cet import est dans la corbeille de Radarr." if evt.get("mise_a_niveau") else ""
        return "ecarte", "Seulement du québécois : sortie en liste noire, fichier dans la corbeille de Radarr, nouvelle recherche." + suite, VFQ

    # ---------------------------------------------------------------- équipes

    def equipes_proposees(self) -> list[dict]:
        return [{"equipe": r["equipe"], "sorties": r["n"], "dernier": r["dernier"]} for r in self.base.equipes_fautives(SEUIL_EQUIPE)]

    def _format_multi(self) -> dict:
        for f in self.radarr._appel("GET", "/customformat") or []:
            if f.get("name") == NOM_FORMAT_MULTI:
                return f
        raise RefusControle(f"Le format « {NOM_FORMAT_MULTI} » est introuvable dans Radarr.")

    def exclure_equipe(self, equipe: str) -> list[str]:
        """Bouton « Exclure » : ajoute l'équipe à la condition du format MULTi (copie du format gardée avant)."""
        equipe = (equipe or "").strip()
        if not equipe or len(equipe) > 80:
            raise RefusControle("Nom d'équipe invalide.")
        if self.cfg.lecture_seule:
            raise RefusControle("Lecture seule : Radarr n'est pas modifié.")
        if not self.radarr.regle:
            raise RefusControle("Radarr n'est pas réglé.")
        if equipe.lower() not in {e["equipe"].lower() for e in self.equipes_proposees()}:
            raise RefusControle("Cette équipe n'est pas proposée (moins de 2 sorties québécoises écartées).")
        fmt = self._format_multi()
        self._copier_format(fmt)
        neuf = ajouter_equipe(fmt, equipe, self.radarr.modele_condition("ReleaseGroupSpecification"))
        self.radarr.ecrire_format(neuf)
        relu = self.radarr.format(int(fmt["id"]))
        equipes = equipes_de_condition(relu)
        if equipe.lower() not in {e.lower() for e in equipes}:
            raise RefusControle("Radarr n'a pas gardé l'équipe dans le format : rien n'est noté.")
        autres = [s.get("name") for s in fmt.get("specifications") or []]
        if not all(n in [s.get("name") for s in relu.get("specifications") or []] for n in autres):
            raise RefusControle("Radarr a perdu une condition du format : la copie d'avant est gardée dans les données.")
        self.base.exclure_equipe(equipe)
        return equipes

    def _copier_format(self, fmt: dict) -> None:
        dossier = self.cfg.data / DOSSIER_COPIES_FORMAT
        dossier.mkdir(parents=True, exist_ok=True)
        nom = f"format-{fmt.get('id')}-{datetime.now().strftime('%Y-%m-%d-%H%M%S')}.json"
        (dossier / nom).write_text(json.dumps(fmt, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------------------------------------------------------- stock

    def reveiller_stock(self) -> None:
        self._reveil_stock.set()

    def lire_stock_un_lot(self, limite: int = 50) -> int:
        """Lit la langue de quelques films du stock (en-têtes seulement). Rend le nombre lu."""
        n = 0
        for r in self.base.langues_a_lire(limite):
            chemin = Path(r["chemin"])
            try:
                lecture = lire_pistes(chemin)
                etat, raisons = classer(lecture.audio)
            except ErreurOutil as exc:
                etat, raisons = "echec", [maison.masquer_secrets(str(exc))[:maison.LONGUEUR_MESSAGE]]
            except Exception as exc:                  # noqa: BLE001 — un film illisible n'arrête pas la lecture
                etat, raisons = "echec", [maison.message_erreur(exc)]
            self.base.enregistrer_langue(r["chemin"], r["taille"], r["mtime_ns"], etat, raisons)
            n += 1
            if PAUSE_STOCK_S:
                self._dormir(PAUSE_STOCK_S)
        return n

    async def boucle_stock(self) -> None:
        while True:
            self._reveil_stock.clear()
            try:
                while True:
                    async with maison.TACHES.tour_async(TACHE_STOCK):
                        n = await asyncio.to_thread(self.lire_stock_un_lot)
                    if not n:
                        break
            except Exception as exc:                  # noqa: BLE001 — base illisible… : on réessaie plus tard
                journal.warning("lecture de langue du stock interrompue (%s)", maison.message_erreur(exc))
            try:
                await asyncio.wait_for(self._reveil_stock.wait(), PERIODE_STOCK_S)
            except asyncio.TimeoutError:
                pass
