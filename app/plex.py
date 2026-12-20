"""Plex, vu de Projectionniste (palier 2) : un film est-il en cours de lecture, et actualisation partielle du dossier
d'un film corrigé. Rien d'autre n'est écrit chez Plex.

Le jeton (X-Plex-Token) part toujours en en-tête, jamais dans l'adresse : il ne peut pas finir dans un journal
(constat 14 d'Ultron, 12/12/2026). Les réponses sont demandées en JSON.
"""
from __future__ import annotations

import json
import os
import unicodedata
import urllib.parse
import urllib.request

DELAI_S = 10.0


class ErreurPlex(Exception):
    """Plex ne répond pas ou répond mal : message court, sans jeton."""


def _nfc(chemin: str) -> str:
    return unicodedata.normalize("NFC", os.path.normpath(chemin))


class Plex:
    def __init__(self, url: str, jeton: str, ouvrir=None):
        self.url = (url or "").rstrip("/")
        self.jeton = jeton or ""
        self._ouvrir = ouvrir or urllib.request.urlopen

    @property
    def regle(self) -> bool:
        return bool(self.url and self.jeton)

    def _get(self, chemin: str, params: dict | None = None) -> dict:
        if not self.regle:
            raise ErreurPlex("Plex n'est pas réglé (PROJECTIONNISTE_PLEX_URL et PROJECTIONNISTE_PLEX_JETON).")
        adresse = self.url + chemin + (("?" + urllib.parse.urlencode(params)) if params else "")
        req = urllib.request.Request(adresse, headers={"X-Plex-Token": self.jeton, "Accept": "application/json",
                                                       "User-Agent": "projectionniste"})
        try:
            with self._ouvrir(req, timeout=DELAI_S) as r:      # noqa: S310 — adresse de la stack
                corps = r.read(4 * 1024 * 1024)
                statut = getattr(r, "status", 200)
        except Exception as exc:                               # noqa: BLE001 — réseau, HTTP 401… : un seul message
            raise ErreurPlex(f"Plex ne répond pas ({exc.__class__.__name__}).") from None
        if not 200 <= statut < 300:
            raise ErreurPlex(f"Plex a répondu {statut}.")
        if not corps.strip():
            return {}
        try:
            donnees = json.loads(corps)
        except ValueError:
            raise ErreurPlex("Plex a rendu une réponse illisible.") from None
        return donnees if isinstance(donnees, dict) else {}

    # ---------------------------------------------------------------- lecture

    def fichiers_en_lecture(self) -> set[str]:
        """Chemins des fichiers en cours de lecture (toutes les sessions), normalisés NFC."""
        mc = self._get("/status/sessions").get("MediaContainer") or {}
        fichiers = set()
        for meta in mc.get("Metadata") or []:
            for media in meta.get("Media") or []:
                for part in media.get("Part") or []:
                    if part.get("file"):
                        fichiers.add(_nfc(str(part["file"])))
        return fichiers

    def en_lecture(self, chemin: str | os.PathLike) -> bool:
        return _nfc(str(chemin)) in self.fichiers_en_lecture()

    def essai(self) -> tuple[bool, str]:
        """Essai léger de la fiche Connexion : la liste des bibliothèques répond."""
        n = len((self._get("/library/sections").get("MediaContainer") or {}).get("Directory") or [])
        return True, f"Répond, {n} bibliothèque{'s' if n > 1 else ''}."

    # ---------------------------------------------------------------- actualisation

    def section_du_dossier(self, dossier: str | os.PathLike) -> str | None:
        """Clé de la bibliothèque dont un emplacement contient le dossier (le plus long emplacement l'emporte)."""
        cible = _nfc(str(dossier))
        meilleure, longueur = None, -1
        for d in (self._get("/library/sections").get("MediaContainer") or {}).get("Directory") or []:
            for lieu in d.get("Location") or []:
                racine = _nfc(str(lieu.get("path") or ""))
                if racine and (cible == racine or cible.startswith(racine.rstrip("/") + "/")) and len(racine) > longueur:
                    meilleure, longueur = str(d.get("key")), len(racine)
        return meilleure

    def actualiser(self, dossier: str | os.PathLike) -> str:
        """Actualisation partielle du dossier du film. Rend la clé de la bibliothèque actualisée."""
        cle = self.section_du_dossier(dossier)
        if cle is None:
            raise ErreurPlex("Aucune bibliothèque de Plex ne contient le dossier du film.")
        self._get(f"/library/sections/{urllib.parse.quote(cle)}/refresh", {"path": str(dossier)})
        return cle

    # ---------------------------------------------------------------- lien vers l'élément (0.7.0, fiche du film)

    def identifiant_serveur(self) -> str:
        """machineIdentifier du serveur, pour l'adresse « Ouvrir dans Plex »."""
        ident = str((self._get("/").get("MediaContainer") or {}).get("machineIdentifier") or "")
        if not ident:
            raise ErreurPlex("Plex n'a pas donné son identifiant.")
        return ident

    def trouver_element(self, chemin: str | os.PathLike, titre: str) -> str | None:
        """Clé (ratingKey) de l'élément Plex dont un fichier est exactement `chemin` : bibliothèque du dossier, puis
        recherche par titre, puis comparaison du chemin des `Part` (NFC). None si rien ne correspond : on ne devine pas."""
        cle = self.section_du_dossier(os.path.dirname(str(chemin)))
        if cle is None:
            return None
        cible = _nfc(str(chemin))
        donnees = self._get(f"/library/sections/{urllib.parse.quote(cle)}/all", {"title": titre, "type": 1})
        for meta in (donnees.get("MediaContainer") or {}).get("Metadata") or []:
            for media in meta.get("Media") or []:
                for part in media.get("Part") or []:
                    if part.get("file") and _nfc(str(part["file"])) == cible and meta.get("ratingKey"):
                        return str(meta["ratingKey"])
        return None

    def adresse_element(self, machine: str, cle: str) -> str:
        """Adresse de l'élément dans l'interface web de Plex (celle de la stack, la même que celle des appels)."""
        return (f"{self.url}/web/index.html#!/server/{urllib.parse.quote(machine)}/details"
                f"?key=%2Flibrary%2Fmetadata%2F{urllib.parse.quote(str(cle), safe='')}")
