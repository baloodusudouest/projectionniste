"""Radarr, vu de Projectionniste (0.3.0) : lire un film et son historique, écarter une sortie (liste noire),
supprimer son fichier, relancer une recherche, lire deux réglages, et lire ou réécrire le format « MULTi présumé VFF ».

La clé (X-Api-Key) part toujours en en-tête, jamais dans l'adresse. Réponses en JSON.
Rien n'est écrit chez Radarr en lecture seule : c'est l'appelant (vfq.py) qui décide, ce module exécute.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

DELAI_S = 20.0
LIMITE_REPONSE = 16 * 1024 * 1024          # une réponse ordinaire
LIMITE_LISTE_FILMS = 256 * 1024 * 1024     # 0.7.0 : la liste complète des films d'une grosse bibliothèque dépasse 16 Mo
NOM_CONDITION_EQUIPES = "Équipes exclues (Projectionniste)"


class ErreurRadarr(Exception):
    """Radarr ne répond pas ou répond mal : message court, sans clé."""


class Radarr:
    def __init__(self, url: str, jeton: str, ouvrir=None):
        self.url = (url or "").rstrip("/")
        self.jeton = jeton or ""
        self._ouvrir = ouvrir or urllib.request.urlopen
        # 0.7.0 : garde posée par l'appli (lecture seule) ; appelée juste avant TOUTE écriture chez Radarr (POST, PUT,
        # DELETE), en plus du refus de la route : elle lève une exception qui arrête l'écriture
        self.garde_ecriture = lambda: None

    @property
    def regle(self) -> bool:
        return bool(self.url and self.jeton)

    def _appel(self, methode: str, chemin: str, params: dict | None = None, corps=None, limite: int = LIMITE_REPONSE):
        if not self.regle:
            raise ErreurRadarr("Radarr n'est pas réglé (PROJECTIONNISTE_RADARR_URL et PROJECTIONNISTE_RADARR_JETON).")
        if methode.upper() != "GET":
            self.garde_ecriture()
        adresse = self.url + "/api/v3" + chemin + (("?" + urllib.parse.urlencode(params)) if params else "")
        donnees = json.dumps(corps).encode() if corps is not None else None
        entetes = {"X-Api-Key": self.jeton, "Accept": "application/json", "User-Agent": "projectionniste"}
        if donnees is not None:
            entetes["Content-Type"] = "application/json"
        req = urllib.request.Request(adresse, data=donnees, method=methode, headers=entetes)
        try:
            with self._ouvrir(req, timeout=DELAI_S) as r:      # noqa: S310 — adresse de la stack
                brut = r.read(limite + 1)
                statut = getattr(r, "status", 200)
        except Exception as exc:                               # noqa: BLE001 — réseau, HTTP 401/404… : un seul message
            code = getattr(exc, "code", None)
            raise ErreurRadarr(f"Radarr a répondu {code}." if code else f"Radarr ne répond pas ({exc.__class__.__name__}).") from None
        if not 200 <= statut < 300:
            raise ErreurRadarr(f"Radarr a répondu {statut}.")
        if len(brut) > limite:                       # une réponse coupée donnerait du JSON illisible, ou pire une liste partielle
            raise ErreurRadarr("La réponse de Radarr est trop grosse pour être lue entière.")
        if not brut.strip():
            return None
        try:
            return json.loads(brut)
        except ValueError:
            raise ErreurRadarr("Radarr a rendu une réponse illisible.") from None

    # ---------------------------------------------------------------- lecture

    def essai(self) -> tuple[bool, str]:
        statut = self._appel("GET", "/system/status") or {}
        return True, f"Répond, version {statut.get('version', '?')}."

    def film(self, film_id: int) -> dict:
        return self._appel("GET", f"/movie/{int(film_id)}") or {}

    def films(self, tmdb_id: int | None = None) -> list[dict]:
        """Les films de Radarr (0.7.0 : retrouver un film par son chemin pour la fiche et « Retélécharger »). Avec
        `tmdb_id`, Radarr ne rend que ce film (`GET /movie?tmdbId=`) : pas besoin de lire toute la liste."""
        if tmdb_id:
            liste = self._appel("GET", "/movie", {"tmdbId": int(tmdb_id)})
        else:
            liste = self._appel("GET", "/movie", limite=LIMITE_LISTE_FILMS)
        return [f for f in liste if isinstance(f, dict)] if isinstance(liste, list) else []

    def reglages(self) -> dict:
        """Corbeille de Radarr, « cesser de suivre les films supprimés », nouvelle recherche après un échec."""
        mm = self._appel("GET", "/config/mediamanagement") or {}
        dl = self._appel("GET", "/config/downloadclient") or {}
        return {"corbeille": str(mm.get("recycleBin") or ""), "ne_plus_suivre": bool(mm.get("autoUnmonitorPreviouslyDownloadedMovies")),
                "recherche_apres_echec": bool(dl.get("autoRedownloadFailed"))}

    def sortie_telechargee(self, film_id: int, download_id: str) -> dict | None:
        """L'évènement « grabbed » de cette sortie (même downloadId) : c'est lui qu'on marque en échec."""
        if not download_id:
            return None
        historique = self._appel("GET", "/history/movie", {"movieId": int(film_id), "eventType": 1}) or []
        for h in historique:
            if str(h.get("downloadId") or "").upper() == download_id.upper() and h.get("eventType") in ("grabbed", 1):
                return h
        return None

    # ---------------------------------------------------------------- écriture

    def marquer_echec(self, historique_id: int) -> None:
        """Liste noire de la sortie ; Radarr relance la recherche s'il est réglé pour (« Redownload failed »)."""
        self._appel("POST", f"/history/failed/{int(historique_id)}")

    def supprimer_fichier(self, fichier_id: int) -> None:
        """Le fichier part dans la corbeille de Radarr (vérifiée réglée avant l'appel)."""
        self._appel("DELETE", f"/moviefile/{int(fichier_id)}")

    def rechercher(self, film_id: int) -> None:
        self._appel("POST", "/command", corps={"name": "MoviesSearch", "movieIds": [int(film_id)]})

    # ---------------------------------------------------------------- format « MULTi présumé VFF »

    def format(self, format_id: int) -> dict:
        return self._appel("GET", f"/customformat/{int(format_id)}") or {}

    def modele_condition(self, implementation: str) -> dict:
        for s in self._appel("GET", "/customformat/schema") or []:
            if s.get("implementation") == implementation:
                return s
        raise ErreurRadarr(f"Radarr ne connaît pas la condition {implementation}.")

    def ecrire_format(self, fmt: dict) -> dict:
        return self._appel("PUT", f"/customformat/{int(fmt['id'])}", corps=fmt) or {}


# ================================================================ format : équipes exclues (fonctions pures)

def equipes_de_condition(fmt: dict) -> list[str]:
    """Équipes déjà exclues par la condition de Projectionniste (vide si elle n'existe pas)."""
    for s in fmt.get("specifications") or []:
        if s.get("name") == NOM_CONDITION_EQUIPES:
            valeur = next((f.get("value") for f in s.get("fields") or [] if f.get("name") == "value"), "") or ""
            m = re.fullmatch(r"\^\((.*)\)\$", str(valeur))
            return [re.sub(r"\\(.)", r"\1", e) for e in m.group(1).split("|")] if m and m.group(1) else []
    return []


def expression_equipes(equipes: list[str]) -> str:
    return "^(" + "|".join(re.escape(e) for e in sorted(set(equipes), key=str.lower)) + ")$"


def ajouter_equipe(fmt: dict, equipe: str, modele: dict) -> dict:
    """Le format avec l'équipe ajoutée à la condition « équipe exclue » (créée au premier ajout : obligatoire, inversée).
    Les autres conditions sont gardées telles quelles. Rend une copie, l'original n'est pas touché."""
    neuf = json.loads(json.dumps(fmt))
    equipes = equipes_de_condition(neuf)
    if equipe.lower() in {e.lower() for e in equipes}:
        return neuf
    expression = expression_equipes([*equipes, equipe])
    for s in neuf.get("specifications") or []:
        if s.get("name") == NOM_CONDITION_EQUIPES:
            for f in s.get("fields") or []:
                if f.get("name") == "value":
                    f["value"] = expression
            return neuf
    condition = json.loads(json.dumps(modele))
    condition.pop("id", None)
    condition.update(name=NOM_CONDITION_EQUIPES, negate=True, required=True)
    for f in condition.get("fields") or []:
        if f.get("name") == "value":
            f["value"] = expression
    neuf.setdefault("specifications", []).append(condition)
    return neuf
