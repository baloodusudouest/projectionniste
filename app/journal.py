"""Journal commun des applis maison (socle 0.17.0, charte § 11) — copié tel quel dans chaque appli
(tools/diffuser_maison.py --journal), signé comme maison.py. Bibliothèque standard seulement, plus maison.py (déjà
présent dans chaque appli) ; FastAPI n'est importé qu'au moment de monter les routes.

Ce que le journal garde : une ligne par chose faite, en phrase du quotidien (« Message d'accueil modifié »), jamais
un nom technique ; le texte technique va dans `detail` (replié à l'écran). Chaque ligne dit d'où elle vient :
  « ecran »        un geste fait à l'écran de l'appli ;
  « automatique »  une tâche de fond (la nuit, toutes les heures) ;
  « externe »      une autre appli, Home Assistant, l'Anneau.
Jamais de secret ni de valeur personnelle dans `avant` / `apres` : ils ne servent qu'à défaire.

Usage dans une appli (le nom « journal » est souvent pris par le logger : importer le module sous un autre nom) :
    from . import journal as historique
    journal = historique.Journal(donnees / "journal.db")       # base illisible : app.state.journal = None (routes 503)
    journal.annuleur("reglage", lambda avant, apres: remettre(avant, apres))      # une fois, au démarrage
    with journal.geste("Rangement de la nuit", "automatique"):                     # facultatif : un lot = un geste
        journal.ecrire("rangement", "Photo rangée", "automatique", "immich", avant=..., apres=..., annulable=True)
    app.state.journal = journal
    historique.monter(app, session_ok, exiger_ecriture)   # AVANT la route qui sert l'interface (adresse fourre-tout)

Annuler : `annuler(id)` (ou `annuler_geste(geste)`) appelle la fonction enregistrée pour `quoi` avec (avant, apres).
Cette fonction doit d'abord vérifier que la valeur actuelle est encore `apres` (« seulement si inchangé ») et lever
`PlusAnnulable("phrase")` sinon : rien n'est alors touché. Une ligne annulée est marquée, et une ligne « Annulé : … »
est ajoutée. Toute autre erreur d'une fonction d'annulation devient `AnnulationEchouee` (502, une phrase) ; dans un
geste, elle est rangée dans `refusees` et le reste continue. Lecture seule : le journal ne refuse rien lui-même, CHAQUE
annuleur décide (celui des réglages est permis, charte § 8) ; un annuleur qui touche un service appelle
`exiger_ecriture(...)` de l'appli, et son refus « LectureSeule » devient un refus 409 avec sa phrase.

Routes (session de l'appli) :
    GET  /api/journal?page=1&origine=ecran|automatique|externe
         -> {"lignes": [{id, le, phrase, origine, service, annulable, annulee, geste, detail}], "total", "page", "pages"}
            0.18.0, champs présents seulement quand ils sont vrais : "maintenir" (annuler cette ligne efface une donnée :
            l'écran demande l'appui maintenu) et "geste_maintenir" (une ligne encore annulable du geste le demande)
    POST /api/journal/{id}/annuler           -> {"ok": true, "id", "nouvelle"}            (404 inconnue, 409 refus)
                                                corps facultatif {"le", "phrase"} : la ligne vue à l'écran ; 409 si changée
    POST /api/journal/geste/{geste}/annuler  -> {"ok": true, "geste", "annulees", "refusees": [phrases]}

UN SEUL WORKER UVICORN (comme maison.py) : le verrou d'annulation vit en mémoire du processus.
"""

import contextlib
import contextvars
import json
import math
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import maison

MAX_ID = 2**62                # au-delà : aucune ligne (SQLite refuse les entiers plus grands)
MAX_PAGE = 100_000
VERSION_SOCLE = "0.18.1"      # version du socle d'où vient ce fichier ; écrite par tools/diffuser_maison.py
ORIGINES = ("ecran", "automatique", "externe")
PAR_PAGE = 50
JOURS_CONSERVES = 400         # une ligne plus vieille est purgée chaque nuit
LONGUEUR_PHRASE = 200
LONGUEUR_DETAIL = 2000
TACHE_PURGE = "purge-du-journal"
HEURE_PURGE = "03:10"         # heure de Paris, après les copies de nuit et la collecte de l'Anneau
_MOIS_COURTS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")

_GESTE_COURANT: contextvars.ContextVar = contextvars.ContextVar("journal_geste", default=None)

SCHEMA = """
CREATE TABLE IF NOT EXISTS lignes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL    NOT NULL,
    le        TEXT    NOT NULL,
    quoi      TEXT    NOT NULL,
    phrase    TEXT    NOT NULL,
    origine   TEXT    NOT NULL,
    service   TEXT,
    avant     TEXT,
    apres     TEXT,
    geste     TEXT,
    annulable INTEGER NOT NULL DEFAULT 0,
    annulee   INTEGER NOT NULL DEFAULT 0,
    detail    TEXT,
    maintenir INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS lignes_ts ON lignes (ts DESC, id DESC);
CREATE INDEX IF NOT EXISTS lignes_geste ON lignes (geste);
CREATE TABLE IF NOT EXISTS gestes (
    geste   TEXT PRIMARY KEY,
    phrase  TEXT NOT NULL,
    origine TEXT NOT NULL,
    ts      REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS migrations (cle TEXT PRIMARY KEY, le TEXT NOT NULL);
"""


class PlusAnnulable(Exception):
    """Cette ligne ne peut plus être annulée ; le message est une phrase à montrer telle quelle."""


class AnnulationEchouee(Exception):
    """L'annulation a échoué pour une autre raison (service injoignable…) ; le message est une phrase générique."""


class LigneInconnue(LookupError):
    """Aucune ligne (ou aucun geste) de ce numéro."""


def date_courte(iso: str) -> str:
    """« 2026-12-20 » ou une date ISO complète -> « 20 déc. 2026 » (format de la charte, construit à la main)."""
    d = datetime.fromisoformat(str(iso)[:10])
    return f"{d.day} {_MOIS_COURTS[d.month - 1]} {d.year}"


def _phrase_propre(texte, longueur: int = LONGUEUR_PHRASE) -> str:
    t = " ".join(maison.masquer_secrets(str(texte or "")).split())
    if not t:
        raise ValueError("une ligne du journal a besoin d'une phrase")
    return t if len(t) <= longueur else t[:longueur - 1] + "…"


def _detail_propre(texte) -> str | None:
    if texte is None:
        return None
    t = maison.masquer_secrets(str(texte)).strip()
    if not t:
        return None
    return t if len(t) <= LONGUEUR_DETAIL else t[:LONGUEUR_DETAIL - 1] + "…"


def _json(v) -> str | None:
    return None if v is None else json.dumps(v, ensure_ascii=False, sort_keys=True)


def _lire_json(texte):
    if texte is None:
        return None
    try:
        return json.loads(texte)
    except ValueError:
        return None


class Journal:
    """Historique SQLite d'une appli (`<données>/journal.db`). `horloge` rend un datetime avec fuseau (tests)."""

    def __init__(self, chemin: str | Path, horloge=None):
        self.chemin = Path(chemin)
        self.horloge = horloge or (lambda: datetime.now().astimezone())
        self._verrou = threading.Lock()              # une écriture à la fois
        self._verrou_annulation = threading.RLock()  # une annulation à la fois (la fonction agit hors de la base)
        self._annuleurs: dict = {}
        self.exiger_ecriture = None                  # posé par monter() : la garde de lecture seule de l'appli, pour les annuleurs
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        with self._connexion() as c:
            c.executescript(SCHEMA)
        # 0.18.0 : une base créée avant n'a pas la colonne (CREATE TABLE IF NOT EXISTS ne l'ajoute pas)
        with self._transaction() as c:
            if "maintenir" not in {r["name"] for r in c.execute("PRAGMA table_info(lignes)")}:
                c.execute("ALTER TABLE lignes ADD COLUMN maintenir INTEGER NOT NULL DEFAULT 0")

    # ------------------------------------------------------------ base
    @contextlib.contextmanager
    def _connexion(self):
        c = sqlite3.connect(self.chemin, timeout=30, isolation_level=None)   # transactions écrites à la main
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    @contextlib.contextmanager
    def _transaction(self):
        """BEGIN … COMMIT ; toute erreur annule (leçon § 25 : jamais de transaction laissée ouverte)."""
        with self._verrou, self._connexion() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")

    def _maintenant(self) -> datetime:
        return self.horloge()

    @staticmethod
    def _ligne(r: sqlite3.Row) -> dict:
        ligne = {"id": r["id"], "le": r["le"], "phrase": r["phrase"], "origine": r["origine"], "service": r["service"],
                "annulable": bool(r["annulable"]) and not r["annulee"], "annulee": bool(r["annulee"]),
                "geste": r["geste"], "detail": r["detail"]}
        if r["maintenir"] and ligne["annulable"]:
            ligne["maintenir"] = True
        return ligne

    # ------------------------------------------------------------ écrire
    def _inserer(self, c, quoi, phrase, origine, service, avant, apres, geste, annulable, detail, instant=None,
                 maintenir=False) -> int:
        if origine not in ORIGINES:
            raise ValueError(f"origine « ecran », « automatique » ou « externe » attendue (reçu : {origine!r})")
        instant = instant or self._maintenant()
        cur = c.execute(
            "INSERT INTO lignes (ts, le, quoi, phrase, origine, service, avant, apres, geste, annulable, detail, maintenir)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (instant.timestamp(), instant.isoformat(timespec="seconds"), str(quoi or "").strip() or "autre",
             _phrase_propre(phrase), origine, (str(service).strip() or None) if service else None,
             _json(avant), _json(apres), geste, 1 if annulable else 0, _detail_propre(detail), 1 if maintenir else 0))
        return int(cur.lastrowid)

    def ecrire(self, quoi: str, phrase: str, origine: str, service: str | None = None, avant: dict | None = None,
               apres: dict | None = None, geste: str | None = None, annulable: bool = False,
               detail: str | None = None, maintenir: bool = False) -> int:
        """Ajoute une ligne et rend son numéro. `phrase` : en mots du quotidien ; `detail` : texte technique (replié à
        l'écran). Sans `geste`, la ligne rejoint le geste en cours (`with journal.geste(...)`), s'il y en a un.
        `maintenir` (0.18.0) : annuler cette ligne EFFACE une donnée (une valeur qui n'existait pas avant) : à poser par
        l'appli à l'écriture ; l'écran demande alors l'appui maintenu."""
        geste = geste or _GESTE_COURANT.get()
        with self._transaction() as c:
            return self._inserer(c, quoi, phrase, origine, service, avant, apres, geste, annulable, detail,
                                 maintenir=maintenir)

    @contextlib.contextmanager
    def geste(self, phrase: str, origine: str):
        """Un geste commun à plusieurs lignes (un lot de nuit) : tout ce qui s'écrit dedans porte le même identifiant
        et s'annule d'un coup. Rend l'identifiant."""
        if origine not in ORIGINES:
            raise ValueError(f"origine « ecran », « automatique » ou « externe » attendue (reçu : {origine!r})")
        identifiant = uuid.uuid4().hex[:12]
        with self._transaction() as c:
            c.execute("INSERT INTO gestes (geste, phrase, origine, ts) VALUES (?,?,?,?)",
                      (identifiant, _phrase_propre(phrase), origine, self._maintenant().timestamp()))
        jeton = _GESTE_COURANT.set(identifiant)
        try:
            yield identifiant
        finally:
            _GESTE_COURANT.reset(jeton)

    # ------------------------------------------------------------ lire
    def lister(self, page: int = 1, par_page: int = PAR_PAGE, origine: str | None = None) -> dict:
        if origine not in (None, "") and origine not in ORIGINES:
            raise ValueError("origine « ecran », « automatique » ou « externe » attendue")
        par_page = max(1, min(int(par_page), 200))
        if not 1 <= int(page) <= MAX_PAGE:
            raise ValueError(f"numéro de page entre 1 et {MAX_PAGE} attendu")
        page = int(page)
        filtre, args = ("WHERE origine = ?", [origine]) if origine else ("", [])
        with self._connexion() as c:
            total = c.execute(f"SELECT COUNT(*) FROM lignes {filtre}", args).fetchone()[0]
            rows = c.execute(f"SELECT * FROM lignes {filtre} ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
                             args + [par_page, (page - 1) * par_page]).fetchall()
            lignes = [self._ligne(r) for r in rows]
            self._compter_gestes(c, lignes)
        return {"lignes": lignes, "total": total, "page": page, "pages": max(1, math.ceil(total / par_page))}

    @staticmethod
    def _compter_gestes(c, lignes: list[dict]) -> None:
        """F19 : ajoute à chaque ligne `geste_annulables`, le nombre de lignes de son geste (toutes pages comprises) qu'on
        peut encore annuler ; 0 sans geste. L'écran s'en sert pour « Annuler les N lignes » sans compter la page."""
        gestes = sorted({l["geste"] for l in lignes if l["geste"]})
        compte: dict[str, int] = {}
        if gestes:
            marques = ",".join("?" * len(gestes))
            for g, n in c.execute(f"SELECT geste, COUNT(*) FROM lignes WHERE annulable = 1 AND annulee = 0 "
                                  f"AND geste IN ({marques}) GROUP BY geste", gestes):
                compte[g] = n
        effacent: set = set()
        if gestes:
            effacent = {r[0] for r in c.execute(f"SELECT DISTINCT geste FROM lignes WHERE annulable = 1 AND annulee = 0 "
                                                f"AND maintenir = 1 AND geste IN ({marques})", gestes)}
        for l in lignes:
            l["geste_annulables"] = compte.get(l["geste"], 0) if l["geste"] else 0
            if l["geste"] in effacent:
                l["geste_maintenir"] = True

    def ligne(self, id: int) -> dict | None:   # noqa: A002
        with self._connexion() as c:
            r = c.execute("SELECT * FROM lignes WHERE id = ?", (int(id),)).fetchone() if 0 < int(id) < MAX_ID else None
            if not r:
                return None
            ligne = self._ligne(r)
            self._compter_gestes(c, [ligne])
        return ligne

    # ------------------------------------------------------------ annuler
    def annuleur(self, quoi: str, fonction) -> None:
        """Enregistre ce qui défait une sorte de ligne : `fonction(avant, apres)` (voir l'en-tête)."""
        self._annuleurs[str(quoi)] = fonction

    def _defaire(self, r: sqlite3.Row) -> None:
        """Appelle l'annuleur de la ligne ; PlusAnnulable si elle ne peut plus l'être."""
        if r["annulee"]:
            raise PlusAnnulable("Déjà annulé.")
        if not r["annulable"]:
            raise PlusAnnulable("Cette ligne ne peut pas être annulée.")
        fonction = self._annuleurs.get(r["quoi"])
        if fonction is None:
            raise PlusAnnulable("Cette ligne ne peut plus être annulée.")
        try:
            fonction(_lire_json(r["avant"]), _lire_json(r["apres"]))
        except (PlusAnnulable, LigneInconnue):
            raise
        except Exception as exc:                 # noqa: BLE001 — l'annuleur d'une appli peut lever n'importe quoi
            if exc.__class__.__name__ == "LectureSeule":     # l'erreur de lecture seule de l'appli : un refus, pas une panne
                raise PlusAnnulable(str(exc)) from exc
            maison.journal.warning("journal : annulation de « %s » ratée (%s)", r["quoi"], maison.message_erreur(exc))
            raise AnnulationEchouee("L'annulation a échoué : le service n'a pas répondu comme prévu. "
                                    "Rien n'est marqué, tu peux réessayer.") from exc

    def _marquer_annulee(self, c, r: sqlite3.Row, geste: str | None = None) -> int:
        c.execute("UPDATE lignes SET annulee = 1 WHERE id = ?", (r["id"],))
        return self._inserer(c, "annulation", f"Annulé : {r['phrase']}", "ecran", r["service"], None, None, geste,
                             False, None)

    def annuler(self, id: int, le: str | None = None, phrase: str | None = None) -> dict:   # noqa: A002
        """Défait une ligne. LigneInconnue (404) ; PlusAnnulable (409) avec la phrase à montrer ; LectureSeule si l'appli
        est en lecture seule (voir `monter`). Rend {"id", "nouvelle"} (le numéro de la ligne « Annulé : … »).
        0.17.6 : `le` et `phrase` (la date et la phrase de la ligne telles que l'écran les montrait) sont facultatifs
        pour rester compatible avec les applis pas encore rediffusées ; s'ils sont donnés et ne correspondent plus à la
        ligne de ce numéro (base restaurée en arrière, onglet resté ouvert), rien n'est touché : PlusAnnulable."""
        with self._verrou_annulation:
            with self._connexion() as c:
                r = c.execute("SELECT * FROM lignes WHERE id = ?", (int(id),)).fetchone() if 0 < int(id) < MAX_ID else None
            if r is None:
                raise LigneInconnue("Ligne inconnue.")
            if (le is not None and str(le) != r["le"]) or (phrase is not None and str(phrase) != r["phrase"]):
                raise PlusAnnulable("Cette ligne a changé, recharge le Journal.")
            self._defaire(r)
            with self._transaction() as c:
                nouvelle = self._marquer_annulee(c, r)
        return {"id": r["id"], "nouvelle": nouvelle}

    def annuler_geste(self, geste: str) -> dict:
        """Défait tout un geste, la ligne la plus récente d'abord. Ce qui ne peut pas l'être est laissé et nommé dans
        `refusees` : valeur changée depuis, erreur d'une fonction d'annulation, ligne non annulable. Ce qui a été défait
        est toujours marqué, même si la suite plante. Si rien n'a pu être défait : PlusAnnulable (409) ou, si une
        fonction d'annulation a échoué, AnnulationEchouee (502). Rend {"geste", "annulees": n, "refusees": [phrases]}."""
        with self._verrou_annulation:
            with self._connexion() as c:
                g = c.execute("SELECT * FROM gestes WHERE geste = ?", (str(geste)[:64],)).fetchone()
                lignes = c.execute("SELECT * FROM lignes WHERE geste = ? AND quoi <> 'annulation' "
                                   "ORDER BY ts DESC, id DESC", (str(geste)[:64],)).fetchall()
            if g is None and not lignes:
                raise LigneInconnue("Geste inconnu.")
            annulables = [r for r in lignes if r["annulable"]]
            a_defaire = [r for r in annulables if not r["annulee"]]
            if not a_defaire:
                raise PlusAnnulable("Déjà annulé." if annulables else "Ce geste ne peut pas être annulé.")
            faites, refusees, pannes = [], [], 0
            # 0.17.0 : les lignes qui ne sont pas annulables sont nommées aussi (jamais passées sous silence)
            refusees += [f"{r['phrase']} : ne peut pas être annulée" for r in lignes if not r["annulable"] and not r["annulee"]]
            try:
                for r in a_defaire:
                    try:
                        self._defaire(r)
                    except PlusAnnulable as exc:
                        refusees.append(f"{r['phrase']} : {exc}")
                        continue
                    except Exception as exc:                 # noqa: BLE001 — une ligne en panne ne bloque pas les autres
                        pannes += 1
                        refusees.append(f"{r['phrase']} : {maison.message_erreur(exc.__cause__ or exc)}")
                        continue
                    faites.append(r)
            finally:
                if faites:                                   # ce qui a été défait est marqué quoi qu'il arrive
                    phrase = g["phrase"] if g is not None else faites[0]["phrase"]
                    with self._transaction() as c:
                        for r in faites:
                            c.execute("UPDATE lignes SET annulee = 1 WHERE id = ?", (r["id"],))
                        self._inserer(c, "annulation", f"Annulé : {phrase}", "ecran", faites[0]["service"], None, None,
                                      None, False, f"{len(faites)} ligne(s) annulée(s)"
                                      + (f", {len(refusees)} laissée(s)" if refusees else ""))
            if not faites:
                if pannes:
                    raise AnnulationEchouee("L'annulation a échoué : le service n'a pas répondu comme prévu. "
                                            "Rien n'est marqué, tu peux réessayer.")
                raise PlusAnnulable(refusees[0] if len(refusees) == 1 else
                                    f"Rien n'a pu être annulé : les {len(refusees)} lignes ont changé depuis.")
        return {"geste": str(geste), "annulees": len(faites), "refusees": refusees}

    # ------------------------------------------------------------ entretenir
    def conserver(self, jours: int = JOURS_CONSERVES) -> int:
        """Purge les lignes plus vieilles que `jours` jours (et les gestes vides) ; rend le nombre de lignes retirées.
        Les lignes reprises par `migrer` ne sont jamais purgées."""
        limite = (self._maintenant() - timedelta(days=jours)).timestamp()
        with self._transaction() as c:
            # les lignes reprises d'un ancien historique (quoi = « ancien ») ne sont jamais purgées : c'est une mémoire
            n = c.execute("DELETE FROM lignes WHERE ts < ? AND quoi <> 'ancien'", (limite,)).rowcount
            c.execute("DELETE FROM gestes WHERE ts < ? AND geste NOT IN (SELECT geste FROM lignes WHERE geste IS NOT NULL)",
                      (limite,))
        return int(n)

    async def planifier_purge(self, heure_paris: str = HEURE_PURGE, jours: int = JOURS_CONSERVES, *, dormir=None,
                              tours: int | None = None) -> None:
        """Boucle de nuit : à l'heure de Paris, `conserver(jours)` dans un fil, sous la tâche régulière « purge-du-journal »
        (24 h) du registre de maison.py. Une purge ratée est notée et la boucle continue. `dormir` et `tours` : tests."""
        import asyncio
        dormir = dormir or asyncio.sleep
        maison.TACHES.declarer(TACHE_PURGE, 86400)
        fait = 0
        while tours is None or fait < tours:
            cible = maison.prochaine_copie(heure_paris)
            while (reste := (cible - datetime.now(timezone.utc)).total_seconds()) > 0:
                await dormir(min(reste, 3600))
            try:
                async with maison.TACHES.tour_async(TACHE_PURGE):
                    await asyncio.to_thread(self.conserver, jours)
            except Exception as exc:       # noqa: BLE001 — la boucle de nuit ne meurt pas d'une purge ratée
                maison.journal.warning("journal : purge ratée (%s)", maison.message_erreur(exc))
            fait += 1

    def migrer(self, lignes_anciennes, cle: str) -> int:
        """Reprend un ancien historique sans perte : chaque ligne devient une ligne NON annulable.
        Une ligne ancienne : {"phrase" (ou "texte"), "le" (ISO ou datetime, sinon maintenant), "origine" (sinon « ecran »),
        "service", "detail"} ; tout autre champ est gardé en clair dans `detail`, SAUF un champ dont le nom ressemble à un
        secret (maison.est_secret : webhook, api_key, jeton…), jamais recopié. `cle` (obligatoire) : la reprise ne se fait
        qu'une fois (un second appel avec la même clé rend 0). Les lignes reprises ne sont jamais purgées. Tout ou rien :
        une ligne illisible annule tout."""
        if not str(cle or "").strip():
            raise ValueError("une reprise d'ancien historique a besoin d'une clé (pour ne se faire qu'une fois)")
        lignes = list(lignes_anciennes or [])
        with self._transaction() as c:
            if c.execute("SELECT 1 FROM migrations WHERE cle = ?", (cle,)).fetchone():
                return 0
            c.execute("INSERT INTO migrations (cle, le) VALUES (?, ?)", (cle, self._maintenant().isoformat(timespec="seconds")))
            n = 0
            for ancienne in lignes:
                if not isinstance(ancienne, dict):
                    raise ValueError("ligne d'ancien historique illisible")
                connus = {"phrase", "texte", "le", "origine", "service", "detail"}
                extra = [f"{k} : {v}" for k, v in ancienne.items()
                         if k not in connus and v not in (None, "") and not maison.est_secret(str(k))]
                detail = " ; ".join(([str(ancienne["detail"])] if ancienne.get("detail") else []) + extra) or None
                le = ancienne.get("le")
                if isinstance(le, str) and le:
                    le = datetime.fromisoformat(le.replace("Z", "+00:00"))
                if isinstance(le, datetime) and le.tzinfo is None:
                    le = le.astimezone()
                origine = ancienne.get("origine") if ancienne.get("origine") in ORIGINES else "ecran"
                self._inserer(c, "ancien", ancienne.get("phrase") or ancienne.get("texte"), origine, ancienne.get("service"),
                              None, None, None, False, detail, le if isinstance(le, datetime) else None)
                n += 1
        return n

    # ------------------------------------------------------------ routes
    def monter(self, app, session_ok, exiger_ecriture) -> None:
        """Branche les routes du journal sur `app` (voir `monter`)."""
        monter(app, session_ok, exiger_ecriture, self)


def _route_fourre_tout(app) -> bool:
    return any("{" in getattr(r, "path", "") and ":path}" in getattr(r, "path", "") for r in getattr(app, "routes", []))


def monter(app, session_ok, exiger_ecriture, journal: Journal | None = None) -> None:
    """Routes du journal. `journal` : l'instance ; sans lui, celle de `app.state.journal` (créée au démarrage de
    l'appli, quand son dossier de données est connu ; `None` si la base ne s'ouvre pas : les routes répondent 503).
    À appeler après la garde de l'appli et AVANT sa route fourre-tout (`/{chemin:path}`) qui sert l'interface : sinon
    ces adresses seraient prises pour des pages ; une route fourre-tout déjà montée lève RuntimeError.
    `exiger_ecriture(quoi)` : la garde de lecture seule de l'appli, mise à la disposition des annuleurs
    (`journal.exiger_ecriture`) ; le journal lui-même n'interdit rien en lecture seule."""
    from fastapi import APIRouter, HTTPException, Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    if _route_fourre_tout(app):
        raise RuntimeError("monter le journal AVANT la route fourre-tout qui sert l'interface (adresse « {…:path} »)")
    if journal is not None:
        journal.exiger_ecriture = exiger_ecriture
    routeur = APIRouter()

    def courant() -> Journal:
        j = journal or getattr(app.state, "journal", None)
        if j is None:
            raise HTTPException(503, "Le journal n'est pas encore prêt.")
        if getattr(j, "exiger_ecriture", None) is None:
            j.exiger_ecriture = exiger_ecriture
        return j

    def verifier(request: Request) -> None:
        if not session_ok(request):
            raise HTTPException(401, "Connexion nécessaire.")

    @routeur.get("/api/journal")
    def lire(request: Request, page: int = 1, origine: str = ""):
        verifier(request)
        try:
            return courant().lister(page=page, origine=origine or None)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    def agir(request: Request, action):
        verifier(request)
        try:
            return action(courant())
        except LigneInconnue as exc:
            return JSONResponse({"detail": str(exc)}, status_code=404)
        except PlusAnnulable as exc:
            return JSONResponse({"detail": str(exc)}, status_code=409)
        except AnnulationEchouee as exc:
            return JSONResponse({"detail": str(exc)}, status_code=502)

    # la route « geste » d'abord : « geste » ne doit pas être pris pour un numéro de ligne
    @routeur.post("/api/journal/geste/{geste}/annuler")
    def annuler_geste(geste: str, request: Request):
        return agir(request, lambda j: {"ok": True, **j.annuler_geste(geste)})

    @routeur.post("/api/journal/{id}/annuler")
    async def annuler(id: int, request: Request):   # noqa: A002
        try:                                         # 0.17.6 : corps facultatif {"le", "phrase"} (l'ancien écran n'en envoie pas)
            corps = await request.json()
        except Exception:                            # noqa: BLE001 — corps vide ou illisible = appel ancien
            corps = None
        corps = corps if isinstance(corps, dict) else {}
        le = corps.get("le") if isinstance(corps.get("le"), str) else None
        phrase = corps.get("phrase") if isinstance(corps.get("phrase"), str) else None
        # 0.17.8 : l'annuleur de l'appli (verrous, écritures chez des services) tourne dans un fil, jamais dans la boucle
        return await run_in_threadpool(agir, request, lambda j: {"ok": True, **j.annuler(id, le, phrase)})

    app.include_router(routeur)
# empreinte: 1cbb27fc444eb3a3
