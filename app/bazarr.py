"""Bazarr, vu de Projectionniste (0.3.0) : demander des sous-titres français complets pour un film de Radarr.

API de Bazarr (`bazarr/api/movies/movies_subtitles.py`) : `PATCH /api/movies/subtitles?radarrid=…&language=fr&forced=False&hi=False`,
réponse 204 ; 404 si Bazarr ne connaît pas encore le film (il se synchronise avec Radarr de temps en temps).
La clé part en en-tête `X-API-KEY`, jamais dans l'adresse.
"""
from __future__ import annotations

import urllib.parse
import urllib.request

DELAI_S = 120.0                 # Bazarr cherche chez ses fournisseurs avant de répondre


class ErreurBazarr(Exception):
    """Bazarr ne répond pas ou répond mal : message court, sans clé. `inconnu` : le film n'est pas encore chez lui."""

    def __init__(self, message: str, inconnu: bool = False):
        super().__init__(message)
        self.inconnu = inconnu


class Bazarr:
    def __init__(self, url: str, jeton: str, ouvrir=None):
        self.url = (url or "").rstrip("/")
        self.jeton = jeton or ""
        self._ouvrir = ouvrir or urllib.request.urlopen

    @property
    def regle(self) -> bool:
        return bool(self.url and self.jeton)

    def _appel(self, methode: str, chemin: str, params: dict | None = None) -> int:
        if not self.regle:
            raise ErreurBazarr("Bazarr n'est pas réglé (PROJECTIONNISTE_BAZARR_URL et PROJECTIONNISTE_BAZARR_JETON).")
        adresse = self.url + "/api" + chemin + (("?" + urllib.parse.urlencode(params)) if params else "")
        req = urllib.request.Request(adresse, method=methode, data=b"" if methode != "GET" else None,
                                     headers={"X-API-KEY": self.jeton, "Accept": "application/json",
                                              "User-Agent": "projectionniste"})
        try:
            with self._ouvrir(req, timeout=DELAI_S) as r:      # noqa: S310 — adresse de la stack
                r.read(1024 * 1024)
                statut = getattr(r, "status", 200)
        except Exception as exc:                               # noqa: BLE001 — réseau, HTTP… : un seul message
            code = getattr(exc, "code", None)
            if code == 404:
                raise ErreurBazarr("Bazarr ne connaît pas encore ce film.", inconnu=True) from None
            raise ErreurBazarr(f"Bazarr a répondu {code}." if code else f"Bazarr ne répond pas ({exc.__class__.__name__}).") from None
        if not 200 <= statut < 300:
            raise ErreurBazarr(f"Bazarr a répondu {statut}.")
        return statut

    def essai(self) -> tuple[bool, str]:
        self._appel("GET", "/system/ping")
        return True, "Répond."

    def demander_sous_titres(self, radarr_id: int, langue: str = "fr") -> None:
        """Sous-titres complets (ni forcés, ni malentendants) dans la langue demandée."""
        self._appel("PATCH", "/movies/subtitles", {"radarrid": int(radarr_id), "language": langue,
                                                   "forced": "False", "hi": "False"})
