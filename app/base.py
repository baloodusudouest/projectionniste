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

from .regles import ETATS, ETATS_FINIS, ORDRE_A_TRAITER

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
-- Journal des écritures du palier 2 : une ligne par correction (une intention d'abord, puis son issue).
-- etat : en_cours -> remplacement (l'original est lié dans #recycle, le .part prêt) -> fait | echec | a_verifier
CREATE TABLE IF NOT EXISTS corrections (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    film_id     INTEGER NOT NULL,
    titre       TEXT NOT NULL,
    chemin      TEXT NOT NULL,
    debut       TEXT NOT NULL,
    fin         TEXT,
    etat        TEXT NOT NULL,
    etape       TEXT,
    message     TEXT,
    ino_origine INTEGER,
    ino_sortie  INTEGER,
    part        TEXT,             -- fichier corrigé prêt (dossier de travail caché sous FILMS_ROOT)
    corbeille   TEXT,             -- lien de l'original dans #recycle
    duree_s     REAL,
    plex        TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    cle    TEXT PRIMARY KEY,
    valeur TEXT NOT NULL
);
"""

# Au changement de version des règles (avenant § B.8) : les états qui peuvent changer repartent en file.
# « non pris en charge » d'un codec autre que HEVC : ce sont les films sans DV mal classés par la 0.1.x.
REQUETE_REMISE_REGLES = ("UPDATE films SET etat = 'en_attente', raisons = '[]' WHERE etat IN ('a_corriger', 'a_verifier', 'echec') "
                         "OR (etat = 'non_pris_en_charge' AND COALESCE(codec, '') <> 'hevc')")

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
        colonnes = {r["name"] for r in self._c.execute("PRAGMA table_info(films)")}
        if "vu_projecteur" not in colonnes:            # 0.2.0 : « Vu au projecteur » après une correction
            self._c.execute("ALTER TABLE films ADD COLUMN vu_projecteur TEXT")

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

    def meta(self, cle: str) -> str | None:
        lignes = self._lire("SELECT valeur FROM meta WHERE cle = ?", (cle,))
        return lignes[0]["valeur"] if lignes else None

    def ecrire_meta(self, cle: str, valeur: str) -> None:
        with self.transaction() as c:
            c.execute("INSERT INTO meta (cle, valeur) VALUES (?, ?) ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur",
                      (cle, valeur))

    def appliquer_version_regles(self, version: int) -> int:
        """Au démarrage : si les règles ont changé depuis la dernière analyse, remet en file les films dont l'état peut
        changer et retient la nouvelle version. Rend le nombre de films remis en file (0 si rien n'a changé).
        Une base neuve (aucun film) prend la version sans rien remettre."""
        with self.transaction() as c:
            ligne = c.execute("SELECT valeur FROM meta WHERE cle = 'version_regles'").fetchone()
            ancienne = int(ligne["valeur"]) if ligne and str(ligne["valeur"]).isdigit() else 1
            n = 0
            if ancienne < version:
                n = c.execute(REQUETE_REMISE_REGLES).rowcount
            if ancienne != version or ligne is None:
                c.execute("INSERT INTO meta (cle, valeur) VALUES ('version_regles', ?) "
                          "ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur", (str(version),))
        return n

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

    # ---------------------------------------------------------------- corrections (palier 2)

    def film(self, film_id: int) -> sqlite3.Row | None:
        lignes = self._lire("SELECT * FROM films WHERE id = ?", (int(film_id),))
        return lignes[0] if lignes else None

    def ouvrir_correction(self, film: sqlite3.Row) -> int:
        with self.transaction() as c:
            return int(c.execute("INSERT INTO corrections (film_id, titre, chemin, debut, etat, etape) VALUES (?, ?, ?, ?, 'en_cours', ?)",
                                 (film["id"], film["titre"], film["chemin"], maintenant(), "départ")).lastrowid)

    def noter_correction(self, cid: int, **champs) -> None:
        autorises = {"etat", "etape", "message", "ino_origine", "ino_sortie", "part", "corbeille", "duree_s", "plex", "fin"}
        champs = {k: v for k, v in champs.items() if k in autorises}
        if not champs:
            return
        if champs.get("etat") in ("fait", "echec", "a_verifier") and "fin" not in champs:
            champs["fin"] = maintenant()
        with self.transaction() as c:
            c.execute(f"UPDATE corrections SET {', '.join(f'{k} = ?' for k in champs)} WHERE id = ?", [*champs.values(), cid])

    def corrections(self, limite: int = 50) -> list[sqlite3.Row]:
        return self._lire("SELECT * FROM corrections ORDER BY id DESC LIMIT ?", (int(limite),))

    def corrections_pendantes(self) -> list[sqlite3.Row]:
        """Corrections non terminées (appli arrêtée en plein travail) : à reprendre au démarrage."""
        return self._lire("SELECT * FROM corrections WHERE etat IN ('en_cours', 'remplacement') ORDER BY id")

    def marquer_film(self, film_id: int, etat: str, raisons: list[str], taille: int | None = None,
                     mtime_ns: int | None = None) -> None:
        """État d'un film après une correction ; nouvelle signature si le fichier a été remplacé (le parcours ne le
        reprend pas)."""
        with self.transaction() as c:
            if taille is not None and mtime_ns is not None:
                c.execute("UPDATE films SET etat = ?, raisons = ?, taille = ?, mtime_ns = ?, analyse_le = ? WHERE id = ?",
                          (etat, json.dumps(raisons, ensure_ascii=False), taille, mtime_ns, maintenant(), film_id))
            else:
                c.execute("UPDATE films SET etat = ?, raisons = ? WHERE id = ?",
                          (etat, json.dumps(raisons, ensure_ascii=False), film_id))

    def marquer_vu(self, film_id: int) -> bool:
        """« Vu au projecteur » sur un film corrigé (condition du palier 3 : 10 films vus)."""
        with self.transaction() as c:
            return c.execute("UPDATE films SET vu_projecteur = ? WHERE id = ? AND etat = 'corrige'",
                             (maintenant(), film_id)).rowcount == 1

    def nombre_vus_projecteur(self) -> int:
        return int(self._lire("SELECT COUNT(*) AS n FROM films WHERE etat = 'corrige' AND vu_projecteur IS NOT NULL")[0]["n"])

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
        # Ce qui demande une action d'abord (à corriger, échec de correction, à vérifier, échec), puis par titre
        rangs = " ".join(f"WHEN '{e}' THEN {i}" for i, e in enumerate(ORDRE_A_TRAITER))
        lignes = self._lire(
            f"SELECT * FROM films{clause} ORDER BY CASE etat {rangs} ELSE {len(ORDRE_A_TRAITER)} END, "
            "titre COLLATE NOCASE, chemin LIMIT ? OFFSET ?",
            [*params, max(1, min(int(limite), 2000)), max(0, int(decalage))])
        return lignes, total

    def nombre_analyses(self) -> int:
        marques = ",".join("?" * len(ETATS_FINIS))
        return int(self._lire(f"SELECT COUNT(*) AS n FROM films WHERE etat IN ({marques})", ETATS_FINIS)[0]["n"])
