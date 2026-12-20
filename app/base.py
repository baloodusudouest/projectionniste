"""Base SQLite de Projectionniste : un film par ligne (signature, mesures, état, raisons).

Une seule connexion, partagée entre les fils (verrou) : le parcours, l'analyse et l'API y écrivent à tour de rôle.
Toute transaction ouverte à la main s'annule en cas d'erreur (leçon § 25 du socle).
Rien ici ne touche au dossier des films.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import fiche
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
-- 0.3.0 : langue des pistes du stock (signalement seulement, jamais de suppression). Signature = celle du film.
CREATE TABLE IF NOT EXISTS langues (
    chemin   TEXT PRIMARY KEY,
    taille   INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    etat     TEXT NOT NULL,           -- vff | vfq | sans_fr | echec
    raisons  TEXT NOT NULL DEFAULT '[]',
    lu_le    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS langues_etat ON langues (etat);
-- 0.3.0 : un contrôle par import signalé par Radarr (webhook). action : en_attente | garde | ecarte | signale |
-- sous_titres | echec. L'évènement brut (sans clé) est gardé pour reprendre après un redémarrage.
CREATE TABLE IF NOT EXISTS controles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    recu_le     TEXT NOT NULL,
    fini_le     TEXT,
    radarr_id   INTEGER,
    titre       TEXT NOT NULL,
    sortie      TEXT,
    equipe      TEXT,
    langue      TEXT,
    action      TEXT NOT NULL DEFAULT 'en_attente',
    message     TEXT,
    evenement   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS controles_film ON controles (radarr_id);
CREATE TABLE IF NOT EXISTS equipes_exclues (
    equipe TEXT PRIMARY KEY COLLATE NOCASE,
    le     TEXT NOT NULL
);
-- 0.5.0 : file de corrections. Un film n'y est qu'une fois ; passé un par un, dans l'ordre. origine : main | auto.
-- signature (taille-mtime) prise à l'ajout : un film qui a changé depuis est retiré, jamais corrigé.
CREATE TABLE IF NOT EXISTS file_corrections (
    film_id   INTEGER PRIMARY KEY,
    ordre     INTEGER NOT NULL,
    ajoute_le TEXT NOT NULL,
    origine   TEXT NOT NULL,
    signature TEXT NOT NULL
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

PREFIXE_SORTIE = "Sorti de la file de corrections :"
ORIGINES_FILE = ("main", "auto")

CHAMPS_RESULTAT = ("largeur", "hauteur", "codec", "profil", "compat", "images", "plages_l5", "etat", "raisons", "duree_s")


def maintenant() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


RAISONS_RATTRAPAGE_0_5_1 = ("Contrôle rouge : les images ou le son diffèrent de l'original.",)
_DECALE_0_5_1 = re.compile(r"^Contrôle rouge : les images ou le son diffèrent de l'original \(piste \d+ "
                           r"\((?:son|sous-titres)\) : paquet \d+ décalé de (\d+(?:\.\d+)?) ms\)\.$")


def _decale_tolere_0_5_2(raison: str) -> bool:
    m = _DECALE_0_5_1.match(raison)
    return bool(m) and float(m.group(1)) <= 5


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
        # 0.7.0, migrations douces (une base 0.6.0 s'ouvre sans perte) : verdict au projecteur, film ignoré, délai × n
        for nom, definition in (("verdict", "TEXT"), ("verdict_le", "TEXT"), ("ignore", "INTEGER NOT NULL DEFAULT 0"),
                                ("delai_x", "INTEGER NOT NULL DEFAULT 1")):
            if nom not in colonnes:
                self._c.execute(f"ALTER TABLE films ADD COLUMN {nom} {definition}")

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

    # ---------------------------------------------------------------- original à remettre à la main (0.7.0)

    def originaux_a_remettre(self) -> list[dict]:
        """Corrections interrompues dont l'original n'a pas pu être remis depuis la corbeille : [{correction, film_id,
        titre, chemin}]. Gardées dans `meta` ; l'appli les compte tant que le fichier n'est pas revenu à son chemin."""
        try:
            liste = json.loads(self.meta("originaux_a_remettre") or "[]")
        except ValueError:
            return []
        return [x for x in liste if isinstance(x, dict) and "correction" in x]

    def noter_original_a_remettre(self, correction: int, film_id: int, titre: str, chemin: str) -> None:
        liste = [x for x in self.originaux_a_remettre() if x["correction"] != correction]
        liste.append({"correction": correction, "film_id": film_id, "titre": titre, "chemin": chemin})
        self.ecrire_meta("originaux_a_remettre", json.dumps(liste, ensure_ascii=False))

    def garder_originaux_a_remettre(self, gardes: list[dict]) -> None:
        self.ecrire_meta("originaux_a_remettre", json.dumps(gardes, ensure_ascii=False))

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

    def _rattraper(self, cle: str, version: str, garder) -> int:
        """Une seule fois (clé `cle` dans meta) : les films en « échec de correction » dont la première raison passe
        `garder` redeviennent « à corriger » (rien n'avait été remplacé). Rend le nombre de films remis.
        Un « échec de correction » n'a sinon aucun chemin de retour."""
        with self.transaction() as c:
            if c.execute("SELECT 1 FROM meta WHERE cle = ?", (cle,)).fetchone():
                return 0
            n = 0
            for f in c.execute("SELECT id, raisons FROM films WHERE etat = 'echec_correction'").fetchall():
                try:
                    raisons = json.loads(f["raisons"] or "[]")
                except ValueError:
                    raisons = []
                premiere = str(raisons[0]) if raisons else ""
                if garder(premiere):
                    c.execute("UPDATE films SET etat = 'a_corriger', raisons = ? WHERE id = ?",
                              (json.dumps([f"Remis « à corriger » par la {version} : le refus précédent venait d'un "
                                           "défaut du contrôle ou d'un arrêt de l'appli, rien n'avait été remplacé."],
                                          ensure_ascii=False), f["id"]))
                    n += 1
            c.execute("INSERT INTO meta (cle, valeur) VALUES (?, ?)", (cle, str(n)))
        return n

    def rattrapage_0_5_1(self) -> int:
        """0.5.1 : faux contrôle des empreintes (0.2.0 à 0.5.0) et corrections arrêtées."""
        return self._rattraper("rattrapage_0_5_1", "0.5.1", lambda r: r in RAISONS_RATTRAPAGE_0_5_1
                               or r.startswith("Appli arrêtée pendant la correction"))

    def rattrapage_0_5_2(self) -> int:
        """0.5.2 : son ou sous-titres refusés pour un horodatage décalé de 2 à 5 ms (tolérance de la 0.5.1 : 1 ms) et
        corrections arrêtées."""
        return self._rattraper("rattrapage_0_5_2", "0.5.2", lambda r: r.startswith(
            "Appli arrêtée pendant la correction") or _decale_tolere_0_5_2(r))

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
                              "images = NULL, plages_l5 = NULL, duree_s = NULL, analyse_le = NULL, verdict = NULL, verdict_le = NULL, "
                              "ignore = 0, delai_x = 1 WHERE chemin = ?",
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
        raisons = list(resultat.get("raisons") or [])
        if valeurs["plages_l5"] is not None and not isinstance(valeurs["plages_l5"], str):
            valeurs["plages_l5"] = json.dumps(valeurs["plages_l5"], ensure_ascii=False)
        with self.transaction() as c:
            ligne = c.execute("SELECT verdict, verdict_le FROM films WHERE id = ? AND taille = ? AND mtime_ns = ? "
                              "AND etat = 'en_cours'", (film_id, taille, mtime_ns)).fetchone()
            if ligne is None:
                return False
            # 0.7.0 : un verdict au projecteur vaut tant que le FICHIER ne change pas (même signature), y compris quand
            # les règles remettent le film en file : « bon » reste « bon », « bande » reste signalée. Si la nouvelle
            # analyse conclut autre chose (à corriger, échec…), le verdict ne dit plus rien : il tombe.
            verdict, verdict_le = ligne["verdict"], ligne["verdict_le"]
            if verdict == "bon" and valeurs["etat"] in ("a_verifier", "correct") and verdict_le:
                valeurs["etat"], raisons = "correct", [fiche.phrase_verdict_bon(str(verdict_le)[:10])]
            elif verdict == "bande" and valeurs["etat"] == "a_verifier":
                raisons = [*fiche.sans_verdict(raisons), fiche.phrase_bande(valeurs["profil"], valeurs["compat"])]
            else:
                verdict = verdict_le = None
            valeurs["raisons"] = json.dumps(raisons, ensure_ascii=False)
            n = c.execute(
                "UPDATE films SET largeur = :largeur, hauteur = :hauteur, codec = :codec, profil = :profil, compat = :compat, "
                "images = :images, plages_l5 = :plages_l5, etat = :etat, raisons = :raisons, duree_s = :duree_s, "
                "analyse_le = :le, verdict = :verdict, verdict_le = :verdict_le, delai_x = 1, "
                "ignore = CASE WHEN :etat IN ('echec', 'a_verifier') THEN ignore ELSE 0 END "
                "WHERE id = :id AND taille = :taille AND mtime_ns = :mtime_ns AND etat = 'en_cours'",
                {**valeurs, "le": maintenant(), "id": film_id, "taille": taille, "mtime_ns": mtime_ns,
                 "verdict": verdict, "verdict_le": verdict_le}).rowcount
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

    def noter_sortie_file(self, film_id: int, texte: str) -> None:
        """Un film « à corriger » sorti de la file sans correction (place insuffisante, film changé…) : la raison est
        mise en tête de ses raisons (une seule ligne de ce genre à la fois), il reste « à corriger »."""
        with self.transaction() as c:
            ligne = c.execute("SELECT raisons FROM films WHERE id = ? AND etat = 'a_corriger'", (int(film_id),)).fetchone()
            if ligne is None:
                return
            try:
                raisons = [r for r in json.loads(ligne["raisons"] or "[]") if not str(r).startswith(PREFIXE_SORTIE)]
            except ValueError:
                raisons = []
            c.execute("UPDATE films SET raisons = ? WHERE id = ?",
                      (json.dumps([f"{PREFIXE_SORTIE} {texte}", *raisons], ensure_ascii=False), int(film_id)))

    def nombre_vus_projecteur(self) -> int:
        return int(self._lire("SELECT COUNT(*) AS n FROM films WHERE etat = 'corrige' AND vu_projecteur IS NOT NULL")[0]["n"])

    # ---------------------------------------------------------------- file de corrections (0.5.0)

    def file_ajouter(self, film: sqlite3.Row, origine: str, en_tete: bool = False) -> int | None:
        """Ajoute un film à la file (à la fin, ou en tête pour un film qui doit attendre son tour à nouveau).
        Rend sa position (1 = le prochain), ou None s'il y est déjà avec la même signature. Une entrée restée avec
        une ancienne signature (film changé puis retrouvé) est remplacée par l'ajout neuf, à la fin."""
        if origine not in ORIGINES_FILE:
            raise ValueError("origine inconnue")
        signature = f"{film['taille']}-{film['mtime_ns']}"
        with self.transaction() as c:
            deja = c.execute("SELECT signature FROM file_corrections WHERE film_id = ?", (film["id"],)).fetchone()
            if deja is not None:
                if deja["signature"] == signature:
                    return None
                c.execute("DELETE FROM file_corrections WHERE film_id = ?", (film["id"],))
            bornes = c.execute("SELECT MIN(ordre) AS mini, MAX(ordre) AS maxi FROM file_corrections").fetchone()
            if en_tete:
                ordre = (bornes["mini"] if bornes["mini"] is not None else 1) - 1
            else:
                ordre = (bornes["maxi"] if bornes["maxi"] is not None else 0) + 1
            c.execute("INSERT INTO file_corrections (film_id, ordre, ajoute_le, origine, signature) VALUES (?, ?, ?, ?, ?)",
                      (film["id"], ordre, maintenant(), origine, signature))
            return int(c.execute("SELECT COUNT(*) AS n FROM file_corrections WHERE ordre <= ?", (ordre,)).fetchone()["n"])

    def file_retirer(self, film_id: int) -> bool:
        with self.transaction() as c:
            return c.execute("DELETE FROM file_corrections WHERE film_id = ?", (int(film_id),)).rowcount == 1

    def file_tete(self) -> sqlite3.Row | None:
        """Le prochain de la file (même si son film a disparu de la liste : le travailleur le retire alors)."""
        lignes = self._lire("SELECT * FROM file_corrections ORDER BY ordre LIMIT 1")
        return lignes[0] if lignes else None

    def file_entree(self, film_id: int) -> sqlite3.Row | None:
        lignes = self._lire("SELECT * FROM file_corrections WHERE film_id = ?", (int(film_id),))
        return lignes[0] if lignes else None

    def file(self) -> list[sqlite3.Row]:
        """La file dans l'ordre, avec le titre et l'état de chaque film."""
        return self._lire("SELECT q.film_id, q.ordre, q.ajoute_le, q.origine, q.signature, f.titre, f.etat, f.taille "
                          "FROM file_corrections q LEFT JOIN films f ON f.id = q.film_id ORDER BY q.ordre")

    def file_taille(self) -> int:
        return int(self._lire("SELECT COUNT(*) AS n FROM file_corrections")[0]["n"])

    def file_positions(self) -> dict[int, int]:
        """film_id -> position (1 = le prochain)."""
        return {r["film_id"]: i for i, r in enumerate(self._lire("SELECT film_id FROM file_corrections ORDER BY ordre"), 1)}

    def a_corriger_hors_file(self) -> list[sqlite3.Row]:
        """Films « à corriger » pas encore dans la file, dans l'ordre de la liste (titre)."""
        return self._lire("SELECT * FROM films WHERE etat = 'a_corriger' AND id NOT IN (SELECT film_id FROM file_corrections) "
                          "ORDER BY titre COLLATE NOCASE, chemin")

    # ---------------------------------------------------------------- verdict, relance, ignorer (0.7.0)

    def changer_si(self, film_id: int, attendu: dict, nouveau: dict) -> bool:
        """Change un film SEULEMENT s'il est encore comme `attendu` (vérification et écriture dans la même transaction :
        rien ne peut s'intercaler). `attendu` : clés « etat », « verdict » (None = aucun), « ignore », « signature »
        (taille-mtime). `nouveau` : « etat », « raisons » (liste), « verdict », « verdict_le », « ignore ».
        Sert au verdict, à « Ignorer » et à leur annulation depuis le Journal. Rend vrai si le film a changé."""
        ou, params = ["id = ?"], [int(film_id)]
        for cle, valeur in attendu.items():
            if cle == "etat":
                ou.append("etat = ?")
                params.append(valeur)
            elif cle == "verdict":
                if valeur is None:
                    ou.append("verdict IS NULL")
                else:
                    ou.append("verdict = ?")
                    params.append(valeur)
            elif cle == "ignore":
                ou.append("ignore = ?")
                params.append(1 if valeur else 0)
            elif cle == "signature":
                ou.append("taille || '-' || mtime_ns = ?")
                params.append(valeur)
            else:
                raise ValueError(f"condition inconnue : {cle}")
        champs, valeurs = [], []
        for cle, valeur in nouveau.items():
            if cle == "raisons":
                champs.append("raisons = ?")
                valeurs.append(json.dumps(valeur, ensure_ascii=False))
            elif cle in ("etat", "verdict", "verdict_le"):
                champs.append(f"{cle} = ?")
                valeurs.append(valeur)
            elif cle == "ignore":
                champs.append("ignore = ?")
                valeurs.append(1 if valeur else 0)
            else:
                raise ValueError(f"champ inconnu : {cle}")
        if not champs:
            return False
        with self.transaction() as c:
            return c.execute(f"UPDATE films SET {', '.join(champs)} WHERE {' AND '.join(ou)}", [*valeurs, *params]).rowcount == 1

    def relancer_analyse(self, film_id: int, plus_de_temps: bool) -> bool:
        """Un échec d'analyse repart « en attente » (délai × 3 pour cette analyse si `plus_de_temps`, remis à 1 après).
        Faux si le film n'est pas en échec."""
        with self.transaction() as c:
            return c.execute("UPDATE films SET etat = 'en_attente', raisons = '[]', delai_x = ? WHERE id = ? AND etat = 'echec'",
                             (3 if plus_de_temps else 1, int(film_id))).rowcount == 1

    def compteurs_a_traiter(self) -> dict[str, int]:
        """Les nombres d'« À traiter » : comme `compteurs`, sans les films ignorés (0.7.0)."""
        c = {e: 0 for e in ORDRE_A_TRAITER}
        marques = ",".join("?" * len(ORDRE_A_TRAITER))
        for r in self._lire(f"SELECT etat, COUNT(*) AS n FROM films WHERE ignore = 0 AND etat IN ({marques}) GROUP BY etat",
                            ORDRE_A_TRAITER):
            c[r["etat"]] = r["n"]
        return c

    def nombre_ignores(self) -> int:
        return int(self._lire("SELECT COUNT(*) AS n FROM films WHERE ignore = 1")[0]["n"])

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

    def films(self, etat: str = "", recherche: str = "", limite: int = 200, decalage: int = 0,
              ignores: str = "") -> tuple[list[sqlite3.Row], int]:
        """Films filtrés par état (code, ou liste séparée par des virgules) et par texte (titre ou nom de fichier).
        0.7.0 : `ignores` = « non » (sans les films ignorés : l'écran À traiter) ou « oui » (seulement eux)."""
        ou, params = [], []
        if ignores == "non":
            ou.append("ignore = 0")
        elif ignores == "oui":
            ou.append("ignore = 1")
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

    # ---------------------------------------------------------------- langue du stock (0.3.0)

    def langues_a_lire(self, limite: int = 50) -> list[sqlite3.Row]:
        """Films du parcours dont la langue n'a jamais été lue, ou dont le fichier a changé depuis."""
        return self._lire("SELECT f.chemin, f.taille, f.mtime_ns FROM films f LEFT JOIN langues l ON l.chemin = f.chemin "
                          "WHERE l.chemin IS NULL OR l.taille <> f.taille OR l.mtime_ns <> f.mtime_ns "
                          "ORDER BY f.chemin LIMIT ?", (int(limite),))

    def enregistrer_langue(self, chemin: str, taille: int, mtime_ns: int, etat: str, raisons: list[str]) -> None:
        with self.transaction() as c:
            c.execute("INSERT INTO langues (chemin, taille, mtime_ns, etat, raisons, lu_le) VALUES (?, ?, ?, ?, ?, ?) "
                      "ON CONFLICT(chemin) DO UPDATE SET taille = excluded.taille, mtime_ns = excluded.mtime_ns, "
                      "etat = excluded.etat, raisons = excluded.raisons, lu_le = excluded.lu_le",
                      (chemin, taille, mtime_ns, etat, json.dumps(raisons, ensure_ascii=False), maintenant()))

    def compteurs_langue(self) -> dict[str, int]:
        """Langue du stock, seulement pour les films encore présents (jointure avec le parcours)."""
        c = {"vff": 0, "vfq": 0, "sans_fr": 0, "echec": 0, "a_lire": 0}
        for r in self._lire("SELECT l.etat, COUNT(*) AS n FROM langues l JOIN films f ON f.chemin = l.chemin "
                            "AND f.taille = l.taille AND f.mtime_ns = l.mtime_ns GROUP BY l.etat"):
            c[r["etat"]] = r["n"]
        c["a_lire"] = int(self._lire("SELECT COUNT(*) AS n FROM films f LEFT JOIN langues l ON l.chemin = f.chemin "
                                     "WHERE l.chemin IS NULL OR l.taille <> f.taille OR l.mtime_ns <> f.mtime_ns")[0]["n"])
        return c

    def langues_stock(self, etat: str, limite: int = 500) -> list[sqlite3.Row]:
        return self._lire("SELECT f.id, f.titre, f.fichier, l.etat, l.raisons, l.lu_le FROM langues l JOIN films f "
                          "ON f.chemin = l.chemin AND f.taille = l.taille AND f.mtime_ns = l.mtime_ns WHERE l.etat = ? "
                          "ORDER BY f.titre COLLATE NOCASE LIMIT ?", (etat, int(limite)))

    # ---------------------------------------------------------------- contrôles des imports (0.3.0)

    def ouvrir_controle(self, radarr_id: int | None, titre: str, sortie: str, equipe: str, evenement: dict) -> int:
        with self.transaction() as c:
            return int(c.execute("INSERT INTO controles (recu_le, radarr_id, titre, sortie, equipe, evenement) "
                                 "VALUES (?, ?, ?, ?, ?, ?)",
                                 (maintenant(), radarr_id, titre, sortie, equipe,
                                  json.dumps(evenement, ensure_ascii=False))).lastrowid)

    def noter_controle(self, cid: int, **champs) -> None:
        autorises = {"action", "message", "langue", "equipe"}
        champs = {k: v for k, v in champs.items() if k in autorises}
        if not champs:
            return
        if champs.get("action", "en_attente") != "en_attente":
            champs["fini_le"] = maintenant()
        with self.transaction() as c:
            c.execute(f"UPDATE controles SET {', '.join(f'{k} = ?' for k in champs)} WHERE id = ?", [*champs.values(), cid])

    def controle(self, cid: int) -> sqlite3.Row | None:
        lignes = self._lire("SELECT * FROM controles WHERE id = ?", (int(cid),))
        return lignes[0] if lignes else None

    def controles(self, action: str = "", limite: int = 200) -> list[sqlite3.Row]:
        if action:
            return self._lire("SELECT * FROM controles WHERE action = ? ORDER BY id DESC LIMIT ?", (action, int(limite)))
        return self._lire("SELECT * FROM controles ORDER BY id DESC LIMIT ?", (int(limite),))

    def controles_en_attente(self) -> list[sqlite3.Row]:
        return self._lire("SELECT * FROM controles WHERE action = 'en_attente' ORDER BY id")

    def compteurs_controles(self) -> dict[str, int]:
        c = {"en_attente": 0, "garde": 0, "ecarte": 0, "signale": 0, "sous_titres": 0, "echec": 0}
        for r in self._lire("SELECT action, COUNT(*) AS n FROM controles GROUP BY action"):
            c[r["action"]] = r["n"]
        return c

    def ecarts_du_film(self, radarr_id: int) -> int:
        return int(self._lire("SELECT COUNT(*) AS n FROM controles WHERE radarr_id = ? AND action = 'ecarte'",
                              (int(radarr_id),))[0]["n"])

    def equipes_fautives(self, minimum: int = 2) -> list[sqlite3.Row]:
        """Équipes de sortie écartées au moins `minimum` fois pour VFQ seul, pas encore exclues."""
        return self._lire("SELECT c.equipe AS equipe, COUNT(*) AS n, MAX(c.recu_le) AS dernier FROM controles c "
                          "WHERE c.action = 'ecarte' AND COALESCE(c.equipe, '') <> '' "
                          "AND c.equipe NOT IN (SELECT equipe FROM equipes_exclues) "
                          "GROUP BY c.equipe COLLATE NOCASE HAVING COUNT(*) >= ? ORDER BY n DESC, equipe", (int(minimum),))

    def exclure_equipe(self, equipe: str) -> None:
        with self.transaction() as c:
            c.execute("INSERT INTO equipes_exclues (equipe, le) VALUES (?, ?) ON CONFLICT(equipe) DO NOTHING",
                      (equipe, maintenant()))

    def equipes_exclues(self) -> list[sqlite3.Row]:
        return self._lire("SELECT * FROM equipes_exclues ORDER BY equipe")
