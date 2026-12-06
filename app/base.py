"""Base SQLite de Projectionniste : un film par ligne (signature, mesures, état, raisons).

Une seule connexion, partagée entre les fils (verrou) : le parcours, l'analyse et l'API y écrivent à tour de rôle.
Toute transaction ouverte à la main s'annule en cas d'erreur (leçon § 25 du socle).
Rien ici ne touche au dossier des films.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .regles import ETATS, ETATS_FINIS

NOM_BASE = "projectionniste.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS films (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    chemin    TEXT NOT NULL UNIQUE,   -- chemin complet (signature : chemin + taille + mtime)
    titre     TEXT NOT NULL,          -- déduit du nom du dossier
    fichier   TEXT NOT NULL,          -- nom du fichier (sans dossier)
    taille    INTEGER NOT NULL,
    mtime_ns  INTEGER NOT NULL,
    largeur   INTEGER,
    hauteur   INTEGER,
    codec     TEXT,
    profil    INTEGER,
    compat    INTEGER,
    images    INTEGER,
    plages_l5 TEXT,                   -- export L5 brut de dovi_tool (JSON), pour toute règle future sans relire le film
    etat      TEXT NOT NULL DEFAULT 'en_attente',
    raisons   TEXT NOT NULL DEFAULT '[]',
    duree_s   REAL,
    analyse_le TEXT,
    vu_le     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS films_etat ON films (etat);
"""

CHAMPS_RESULTAT = ("largeur", "hauteur", "codec", "profil", "compat", "images", "plages_l5", "etat", "raisons", "duree_s")


def maintenant() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Base:
    def __init__(self, chemin: Path):
        self.chemin = Path(chemin)
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self._verrou = threading.RLock()
        self._c = sqlite3.connect(self.chemin, check_same_thread=False, isolation_level=None, timeout=30)
        self._c.row_factory = sqlite3.Row
        self._c.execute("PRAGMA journal_mode=WAL")
        self._c.executescript(SCHEMA)

    def fermer(self) -> None:
        with self._verrou:
            self._c.close()

    @contextmanager
    def transaction(self):
        """BEGIN ; le corps ; COMMIT — ou ROLLBACK si le corps échoue, puis l'erreur repart."""
        with self._verrou:
            self._c.execute("BEGIN IMMEDIATE")
            try:
                yield self._c
            except BaseException:
                self._c.execute("ROLLBACK")
                raise
            self._c.execute("COMMIT")

    def _lire(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self._verrou:
            return self._c.execute(sql, params).fetchall()

    # ---------------------------------------------------------------- démarrage

    def remettre_en_file(self) -> int:
        """Au démarrage : une analyse « en cours » (appli arrêtée en pleine lecture) retourne en file."""
        with self.transaction() as c:
            return c.execute("UPDATE films SET etat = 'en_attente' WHERE etat = 'en_cours'").rowcount

    # ---------------------------------------------------------------- parcours

    def synchroniser(self, vus: dict[str, tuple[int, int, str]], relancer_echecs: bool = False, retirer: bool = True) -> dict:
        """Met la liste en accord avec le dossier. `vus` : chemin -> (taille, mtime_ns, titre).
        Un fichier de même signature n'est pas relu ; un fichier nouveau ou modifié repart « en attente » ;
        un fichier disparu est retiré (sauf si `retirer` est faux : parcours incomplet, on n'efface rien).
        Les échecs ne sont relancés que sur demande (bouton)."""
        compte = {"vus": len(vus), "nouveaux": 0, "modifies": 0, "retires": 0, "relances": 0}
        horodatage = maintenant()
        with self.transaction() as c:
            connus = {r["chemin"]: r for r in c.execute("SELECT chemin, taille, mtime_ns, etat FROM films")}
            for chemin in (connus.keys() - vus.keys()) if retirer else ():
                c.execute("DELETE FROM films WHERE chemin = ?", (chemin,))
                compte["retires"] += 1
            for chemin, (taille, mtime_ns, titre) in vus.items():
                ancien = connus.get(chemin)
                if ancien is None:
                    c.execute("INSERT INTO films (chemin, titre, fichier, taille, mtime_ns, vu_le) VALUES (?, ?, ?, ?, ?, ?)",
                              (chemin, titre, Path(chemin).name, taille, mtime_ns, horodatage))
                    compte["nouveaux"] += 1
                elif ancien["taille"] != taille or ancien["mtime_ns"] != mtime_ns:
                    c.execute("UPDATE films SET titre = ?, taille = ?, mtime_ns = ?, vu_le = ?, etat = 'en_attente', "
                              "raisons = '[]', largeur = NULL, hauteur = NULL, codec = NULL, profil = NULL, compat = NULL, "
                              "images = NULL, plages_l5 = NULL, duree_s = NULL, analyse_le = NULL WHERE chemin = ?",
                              (titre, taille, mtime_ns, horodatage, chemin))
                    compte["modifies"] += 1
                else:
                    c.execute("UPDATE films SET vu_le = ? WHERE chemin = ?", (horodatage, chemin))
                    if relancer_echecs and ancien["etat"] == "echec":
                        c.execute("UPDATE films SET etat = 'en_attente', raisons = '[]' WHERE chemin = ?", (chemin,))
                        compte["relances"] += 1
        return compte

    # ---------------------------------------------------------------- analyse

    def prendre_suivant(self) -> sqlite3.Row | None:
        """Le prochain film en attente (ordre alphabétique des chemins) ; il passe « en cours »."""
        with self.transaction() as c:
            ligne = c.execute("SELECT * FROM films WHERE etat = 'en_attente' ORDER BY chemin LIMIT 1").fetchone()
            if ligne is not None:
                c.execute("UPDATE films SET etat = 'en_cours' WHERE id = ?", (ligne["id"],))
            return ligne

    def enregistrer_resultat(self, film_id: int, taille: int, mtime_ns: int, resultat: dict) -> bool:
        """Écrit le résultat d'une analyse — seulement si le fichier est toujours celui qu'on a lu (même signature) :
        sinon le parcours l'a déjà remis en file, et ce résultat périmé est jeté."""
        valeurs = {k: resultat.get(k) for k in CHAMPS_RESULTAT}
        valeurs["raisons"] = json.dumps(resultat.get("raisons") or [], ensure_ascii=False)
        if valeurs["plages_l5"] is not None and not isinstance(valeurs["plages_l5"], str):
            valeurs["plages_l5"] = json.dumps(valeurs["plages_l5"], ensure_ascii=False)
        with self.transaction() as c:
            n = c.execute(
                "UPDATE films SET largeur = :largeur, hauteur = :hauteur, codec = :codec, profil = :profil, compat = :compat, "
                "images = :images, plages_l5 = :plages_l5, etat = :etat, raisons = :raisons, duree_s = :duree_s, "
                "analyse_le = :le WHERE id = :id AND taille = :taille AND mtime_ns = :mtime_ns AND etat = 'en_cours'",
                {**valeurs, "le": maintenant(), "id": film_id, "taille": taille, "mtime_ns": mtime_ns}).rowcount
        return n == 1

    # ---------------------------------------------------------------- lecture (API)

    def compteurs(self) -> dict[str, int]:
        c = {etat: 0 for etat in ETATS}
        for r in self._lire("SELECT etat, COUNT(*) AS n FROM films GROUP BY etat"):
            c[r["etat"]] = r["n"]
        return c

    def compteurs_total(self) -> int:
        return int(self._lire("SELECT COUNT(*) AS n FROM films")[0]["n"])

    def en_cours(self) -> sqlite3.Row | None:
        lignes = self._lire("SELECT * FROM films WHERE etat = 'en_cours' ORDER BY id LIMIT 1")
        return lignes[0] if lignes else None

    def total_octets(self, etat: str) -> int:
        return int(self._lire("SELECT COALESCE(SUM(taille), 0) AS t FROM films WHERE etat = ?", (etat,))[0]["t"])

    def films(self, etat: str = "", recherche: str = "", limite: int = 200, decalage: int = 0) -> tuple[list[sqlite3.Row], int]:
        """Films filtrés par état (code, ou liste séparée par des virgules) et par texte (titre ou nom de fichier)."""
        ou, params = [], []
        etats = [e for e in etat.split(",") if e in ETATS] if etat else []
        if etats:
            ou.append(f"etat IN ({','.join('?' * len(etats))})")
            params += etats
        recherche = recherche.strip()
        if recherche:
            motif = "%" + recherche.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            ou.append("(titre LIKE ? ESCAPE '\\' OR fichier LIKE ? ESCAPE '\\')")
            params += [motif, motif]
        clause = (" WHERE " + " AND ".join(ou)) if ou else ""
        total = self._lire(f"SELECT COUNT(*) AS n FROM films{clause}", params)[0]["n"]
        lignes = self._lire(
            f"SELECT * FROM films{clause} ORDER BY titre COLLATE NOCASE, chemin LIMIT ? OFFSET ?",
            [*params, max(1, min(int(limite), 2000)), max(0, int(decalage))])
        return lignes, total

    def nombre_analyses(self) -> int:
        marques = ",".join("?" * len(ETATS_FINIS))
        return int(self._lire(f"SELECT COUNT(*) AS n FROM films WHERE etat IN ({marques})", ETATS_FINIS)[0]["n"])
