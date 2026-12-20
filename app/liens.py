"""Liens de la fiche d'un film (0.7.0) : « Ouvrir dans Radarr » et « Ouvrir dans Plex », et le film de Radarr qui
correspond à un fichier (« Retélécharger »).

- Radarr : la liste des films (`GET /api/v3/movie`) est gardée 10 min ; un film est retrouvé par son chemin
  (PROJECTIONNISTE_RADARR_RACINE ↔ FILMS_ROOT, comme le contrôle de la langue : `vfq._chemin_local`), par son dossier ou
  par son fichier. Adresse : `<adresse de Radarr>/movie/<titleSlug>`.
- Plex : bibliothèque du dossier, recherche par titre, comparaison du chemin des fichiers (voir `Plex.trouver_element`).
  Adresse : `<adresse de Plex>/web/index.html#!/server/<machineIdentifier>/details?key=…`.
Un service qui ne répond pas, pas réglé ou qui ne connaît pas le film donne `None` (jamais une erreur de page) ; l'échec
est gardé une minute pour qu'une fiche rouverte n'attende pas deux fois le délai du réseau.
"""
from __future__ import annotations

import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from .outils import ErreurOutil
from .plex import ErreurPlex, Plex
from .radarr import ErreurRadarr, Radarr
from .vfq import _chemin_local

DUREE_S = 600          # liste de Radarr et recherches dans Plex : 10 min
DUREE_ECHEC_S = 600    # un échec réseau : 10 min (une fiche rouverte n'attend pas deux fois le délai du réseau)
_TMDB = re.compile(r"\{tmdb-(\d+)\}", re.I)


def _cle(chemin) -> str:
    return unicodedata.normalize("NFC", os.path.normpath(str(chemin)))


class Annuaire:
    """Mémoire courte des liens (un par processus). `horloge` : tests."""

    def __init__(self, horloge=time.monotonic):
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._radarr: tuple[float, float, dict | None] | None = None      # (instant, durée, index ou None)
        self._cible: dict[int, tuple[float, float, dict | None]] = {}      # recherche d'un seul film (identifiant TMDb)
        self._plex: dict[str, tuple[float, float, str | None]] = {}
        self._machine: str | None = None

    def oublier(self) -> None:
        with self._verrou:
            self._radarr = None
            self._cible.clear()
            self._plex.clear()

    # ---------------------------------------------------------------- Radarr

    def _index_radarr(self, radarr: Radarr, racine_radarr: str, films_root: Path | None, tmdb_id: int | None = None) -> dict:
        index: dict[str, dict] = {}
        for f in radarr.films(tmdb_id):
            entree = {"id": f.get("id"), "titleSlug": f.get("titleSlug")}
            if not entree["id"]:
                continue
            for brut in (f.get("path"), (f.get("movieFile") or {}).get("path")):
                if not brut:
                    continue
                try:
                    index[_cle(_chemin_local(str(brut), racine_radarr, films_root))] = entree
                except ErreurOutil:
                    continue                      # film hors du dossier suivi par l'appli
        return index

    def index_radarr(self, radarr: Radarr, racine_radarr: str, films_root: Path | None, forcer: bool = False) -> dict | None:
        """L'index chemin local -> {id, titleSlug}. `forcer` : relit Radarr tout de suite et laisse remonter l'erreur
        (« Retélécharger » : un film importé depuis moins de 10 min doit être trouvé, une panne doit être dite)."""
        if not radarr.regle:
            return None
        now = self._horloge()
        with self._verrou:
            if not forcer and self._radarr and now - self._radarr[0] < self._radarr[1]:
                return self._radarr[2]
        try:
            index = self._index_radarr(radarr, racine_radarr, films_root)
        except ErreurRadarr:
            if forcer:
                raise
            with self._verrou:
                self._radarr = (now, DUREE_ECHEC_S, None)
            return None
        with self._verrou:
            self._radarr = (self._horloge(), DUREE_S, index)
        return index

    @staticmethod
    def _trouver(index: dict, chemin) -> dict | None:
        return index.get(_cle(chemin)) or index.get(_cle(Path(str(chemin)).parent))

    def _film_cible(self, radarr: Radarr, racine_radarr: str, films_root: Path | None, chemin, forcer: bool) -> dict | None:
        """Le dossier porte « {tmdb-123} » (nommage de Radarr) : on demande ce seul film à Radarr (`?tmdbId=`), sans lire
        toute la liste. Rien trouvé ou Radarr muet : None, et l'appelant retombe sur la liste entière."""
        m = _TMDB.search(Path(str(chemin)).parent.name)
        if not m or not radarr.regle:
            return None
        tmdb = int(m.group(1))
        now = self._horloge()
        with self._verrou:
            vu = self._cible.get(tmdb)
            if not forcer and vu and now - vu[0] < vu[1]:
                return self._trouver(vu[2], chemin) if vu[2] else None
        try:
            index = self._index_radarr(radarr, racine_radarr, films_root, tmdb)
            duree = DUREE_S
        except ErreurRadarr:
            index, duree = None, DUREE_ECHEC_S
        with self._verrou:
            if len(self._cible) > 2000:
                self._cible.clear()
            self._cible[tmdb] = (self._horloge(), duree, index)
        return self._trouver(index, chemin) if index else None

    def film_radarr(self, radarr: Radarr, racine_radarr: str, films_root: Path | None, chemin, forcer: bool = False) -> dict | None:
        trouve = self._film_cible(radarr, racine_radarr, films_root, chemin, forcer)
        if trouve is not None:
            return trouve
        index = self.index_radarr(radarr, racine_radarr, films_root, forcer)
        return self._trouver(index, chemin) if index else None

    def lien_radarr(self, radarr: Radarr, racine_radarr: str, films_root: Path | None, chemin) -> str | None:
        film = self.film_radarr(radarr, racine_radarr, films_root, chemin)
        if not film or not film.get("titleSlug"):
            return None
        return f"{radarr.url}/movie/{film['titleSlug']}"

    # ---------------------------------------------------------------- Plex

    def lien_plex(self, plex: Plex, chemin, titre: str) -> str | None:
        if not plex.regle:
            return None
        cle = _cle(chemin)
        now = self._horloge()
        with self._verrou:
            vu = self._plex.get(cle)
            if vu and now - vu[0] < vu[1]:
                return vu[2]
            machine = self._machine
        adresse, duree = None, DUREE_S
        try:
            element = plex.trouver_element(chemin, titre)
            if element is not None:
                if machine is None:
                    machine = plex.identifiant_serveur()
                    with self._verrou:
                        self._machine = machine
                adresse = plex.adresse_element(machine, element)
        except ErreurPlex:
            duree = DUREE_ECHEC_S
        with self._verrou:
            if len(self._plex) > 2000:
                self._plex.clear()
            self._plex[cle] = (self._horloge(), duree, adresse)
        return adresse
