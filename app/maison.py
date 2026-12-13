"""Module commun des applis maison — contrat 4 (13/12/2026 ; contrat 1 : variables communes, contrat 2 : réglages et
sauvegarde, contrat 3 : fiches « Connexion » communes, /api/maison/services, contrat 4 : nombres « À traiter » lus
par l'Anneau, /api/maison/a-traiter), socle 0.12.0 (voir VERSION_SOCLE ;
0.11.0 : guide facultatif d'une fiche — réglages lus, « Allumer normalement », « En cas de problème », installation).

Fichier de référence : baloodusudouest/socle, app/maison.py. Il est copié TEL QUEL dans chaque appli
(tools/diffuser_maison.py) ; ne jamais le modifier ailleurs que dans le socle. La dernière ligne porte une
empreinte : le test de chaque appli la recalcule et refuse une copie retouchée.

Variables communes de la stack (aucune valeur dans le code) :
  MAISON_PASSWORD        mot de passe commun des applis ; repli : l'ancienne variable de l'appli
  MAISON_JETON           jeton des échanges entre applis maison (Home Assistant et le PC gardent les leurs)
  MAISON_JETON_ANCIEN    accepté en plus pendant un changement de jeton ; vide le reste du temps
  MAISON_LECTURE_SEULE   « oui » : aucune appli n'écrit chez un service extérieur ; la variable propre à une appli,
                         si elle est posée (« oui » ou « non »), l'emporte pour cette appli
  MAISON_ANNEAU_URL      adresse de l'Anneau dans la stack (défaut http://anneau:8094), pour l'annuaire et les sauvegardes
  ANNEAU_CLE             clé de lecture de l'Anneau (contrats 3 et 4) : n'ouvre QUE /api/maison/services, son
                         « Vérifier » et /api/maison/a-traiter ; vide = l'Anneau ne lit ni les fiches ni les nombres.
                         Se change seule, sans toucher MAISON_JETON.

Sauvegarde des réglages (contrat de sauvegarde 1) : chaque appli garde ses réglages d'usage (classe Reglages, ou sa
propre table) et les rend par GET /externe/sauvegarde (jeton commun) avec sauvegarde(...) ; l'Anneau les collecte
chaque nuit ; « Restaurer » relit une sauvegarde chez l'Anneau (lire_sauvegarde) et applique les différences.
Jamais de secret dans une sauvegarde : est_secret() écarte tout nom qui y ressemble, et chaque appli peut en exclure
d'autres explicitement.

Santé des tâches de fond (0.9.0) : chaque appli déclare ses boucles dans TACHES (registre unique du module) et
entoure chaque tour de « with TACHES.tour(nom): » (ou « async with TACHES.tour_async(nom): ») ; /health fusionne
sante(request, ...) : version_socle, taches (état de chaque tâche, messages d'erreur seulement avec le jeton commun
ou une session), copie_base (dernière copie cohérente des bases SQLite, faite chaque nuit par planifier_copie).
UN SEUL WORKER UVICORN : le registre et la dernière copie vivent en mémoire du processus (avec plusieurs workers,
chacun aurait le sien et /health dirait n'importe quoi). Le registre repart à vide au démarrage ; la dernière copie
est relue dans <dossier>/copie.json.

Fiches « Connexion » (contrat 3, 0.10.0) : chaque appli déclare ses services extérieurs dans un registre Services
(ajouter(...) : ce qui est lu, ce qui est écrit, la variable qui le relie, un essai LÉGER sans écriture ni coût) et
appelle monter_services(app, registre, session_ok) : GET /api/maison/services (dernier essai et son âge, aucun essai
lancé) et POST /api/maison/services/{id}/verifier (un essai, au plus un toutes les 30 s par service). Accès : la session
de l'appli, ou ANNEAU_CLE. Le détail affiché est nettoyé (aucune adresse, aucune clé, 160 caractères au plus).
L'interface commune est frontend/src/lib/services/ (FicheService.svelte, Services.svelte), recopiée et signée comme
ce fichier (tools/diffuser_maison.py).

« À traiter » (contrat 4, 0.12.0) : chaque appli qui a un écran « À traiter » appelle
monter_a_traiter(app, calcul, session_ok, lien="#/a-traiter") ; calcul() rend ses tuiles
[{"id", "nom", "nombre"}] (le même calcul que son écran, des NOMBRES et des libellés génériques, jamais un nom de
personne). GET /api/maison/a-traiter (session ou ANNEAU_CLE) rend {contrat, lien, tuiles: [{id, nom, nombre, lien}],
total, le} ; le calcul est gardé 60 s et arrêté au bout de 8 s (l'ancien résultat revient alors, ou une erreur
nettoyée). Le lien d'une tuile est « <lien>?tuile=<id> » : l'écran de l'appli s'ouvre sur la tuile dont l'élément
porte id="<id>" (composant commun frontend/src/lib/services/AllerALaTuile.svelte).

Bibliothèque standard seulement : aucune dépendance ajoutée aux applis (monter_services importe Starlette au moment
de l'appel, là où l'appli est une appli FastAPI).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import contextlib
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

CONTRAT = 3                   # contrat des fiches « Connexion » (lu par l'Anneau : ne pas changer pour le contrat 4)
CONTRAT_A_TRAITER = 1         # 0.12.0 : forme de /api/maison/a-traiter (contrat 4)
VERSION_SOCLE = "0.12.0"      # version du socle d'où vient ce fichier (publiée dans /health : version_socle)
VRAI = {"oui", "1", "true", "yes", "vrai"}
FAUX = {"non", "0", "false", "no", "faux"}


def _env(nom: str) -> str:
    return os.environ.get(nom, "").strip() if nom else ""


# ---------------------------------------------------------------- mot de passe commun

def mot_de_passe(*anciens: str) -> str:
    """MAISON_PASSWORD, sinon la première ancienne variable remplie (ex. « CARNET_PASSWORD »)."""
    for nom in ("MAISON_PASSWORD", *anciens):
        if _env(nom):
            return _env(nom)
    return ""


# ---------------------------------------------------------------- lecture seule

def lecture_seule(propre: str = "") -> bool:
    """La variable propre à l'appli l'emporte si elle dit oui ou non ; sinon MAISON_LECTURE_SEULE."""
    v = _env(propre).lower()
    if v in VRAI:
        return True
    if v in FAUX:
        return False
    return _env("MAISON_LECTURE_SEULE").lower() in VRAI


def origine_lecture_seule(propre: str = "") -> str:
    """Pour l'écran Réglages : « appli », « maison » ou « » (écriture permise)."""
    v = _env(propre).lower()
    if v in VRAI:
        return "appli"
    if v in FAUX:
        return ""
    return "maison" if _env("MAISON_LECTURE_SEULE").lower() in VRAI else ""


# ---------------------------------------------------------------- jeton commun

def jetons(*anciens: str) -> tuple[str, ...]:
    """Jetons acceptés : MAISON_JETON, MAISON_JETON_ANCIEN, puis les anciennes variables de l'appli (transition).
    Vide : porte fermée."""
    vus: list[str] = []
    for nom in ("MAISON_JETON", "MAISON_JETON_ANCIEN", *anciens):
        v = _env(nom)
        if v and v not in vus:
            vus.append(v)
    return tuple(vus)


def jeton_a_envoyer(*anciens: str) -> str:
    """Le jeton qu'une appli joint à ses demandes. Pendant la transition, l'ancienne variable de la paire passe
    d'abord (l'appli d'en face ne connaît peut-être pas encore MAISON_JETON) ; une fois les anciennes retirées
    de la stack, c'est MAISON_JETON."""
    for nom in (*anciens, "MAISON_JETON"):
        if _env(nom):
            return _env(nom)
    return ""


def jeton_propose(entetes) -> str:
    """Lit « Authorization: Bearer … » (ou X-Maison-Jeton) dans des en-têtes de requête."""
    brut = (entetes.get("authorization") or entetes.get("Authorization") or "").strip()
    if brut.lower().startswith("bearer "):
        return brut[7:].strip()
    return (entetes.get("x-maison-jeton") or entetes.get("X-Maison-Jeton") or "").strip()


def jeton_valide(propose: str, acceptes) -> bool:
    """Comparaison en temps constant avec chaque jeton accepté ; aucun jeton accepté = refus."""
    if not propose or not acceptes:
        return False
    bon = False
    for j in acceptes:
        bon |= hmac.compare_digest(propose.encode(), j.encode())
    return bon


# ---------------------------------------------------------------- annuaire (adresses des autres services)

def cle(nom: str) -> str:
    """Même règle que l'Anneau : minuscules, sans accents ni espaces (« Douze points » → « douzepoints »)."""
    import unicodedata
    plat = unicodedata.normalize("NFD", nom or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in plat if c.isalnum())


def est_prive(hote: str) -> bool:
    """Vrai si la page a été ouverte par le réseau privé (Tailscale : *.ts.net ou 100.64.0.0/10)."""
    h = (hote or "").split(":")[0].lower()
    if h.endswith(".ts.net"):
        return True
    morceaux = h.split(".")
    return len(morceaux) == 4 and morceaux[0] == "100" and morceaux[1].isdigit() and 64 <= int(morceaux[1]) <= 127


_ANNUAIRE: "Annuaire | None" = None
AGE_GENERATION = 60                 # secondes : la génération commune est relue au plus toutes les minutes
_FOURNISSEUR_GENERATION = None      # l'Anneau donne la sienne directement (definir_generation_commune)


def definir_generation_commune(fournisseur) -> None:
    """0.8.0 : pour l'Anneau, qui tient la génération lui-même au lieu de la lire dans son annuaire."""
    global _FOURNISSEUR_GENERATION
    _FOURNISSEUR_GENERATION = fournisseur


def generation_commune() -> int | None:
    """0.8.0 : génération actuelle du cookie commun « maison_session » ; None si inconnue (l'Anneau ne répond
    pas, ou pas de jeton commun) : le cookie est alors accepté comme avant, pour ne rien casser."""
    if _FOURNISSEUR_GENERATION is not None:
        return _FOURNISSEUR_GENERATION()
    annuaire = _ANNUAIRE
    if annuaire is None:
        if not jeton_a_envoyer():
            return None
        annuaire = Annuaire()
    return annuaire.generation_sans_attendre()


class Annuaire:
    """Adresses des services, lues dans l'Anneau (GET /externe/services, jeton commun), gardées dix minutes.
    L'Anneau ne répond pas : dernières adresses connues, puis l'adresse de repli donnée par l'appli."""

    def __init__(self, url: str | None = None, jeton: str | None = None, duree: int = 600, lire=None):
        self.url = (url if url is not None else (_env("MAISON_ANNEAU_URL") or "http://anneau:8094")).rstrip("/")
        self.jeton = jeton if jeton is not None else jeton_a_envoyer()
        self.duree = duree
        self._lire = lire or self._lire_http
        self._services: dict[str, dict] = {}
        self._quand: float | None = None
        self._verrou = threading.Lock()
        self.erreur = ""
        self.generation_commune: int | None = None     # 0.8.0 : génération du cookie commun, publiée par l'Anneau
        global _ANNUAIRE
        _ANNUAIRE = self

    def _lire_http(self) -> dict:
        demande = urllib.request.Request(self.url + "/externe/services",
                                         headers={"Authorization": f"Bearer {self.jeton}"})
        with urllib.request.urlopen(demande, timeout=5) as r:      # noqa: S310 (adresse de la stack)
            return json.loads(r.read().decode())          # {"services": [...], "generation_commune": n}

    def services(self, age_max: float | None = None) -> dict[str, dict]:
        limite = self.duree if age_max is None else age_max
        with self._verrou:
            if self.jeton and (self._quand is None or time.monotonic() - self._quand > limite):
                try:
                    lu = self._lire()
                    if isinstance(lu, dict):
                        g = lu.get("generation_commune")
                        self.generation_commune = g if isinstance(g, int) and not isinstance(g, bool) else None
                        lu = lu.get("services") or []
                    self._services = {cle(s["nom"]): s for s in lu}
                    self.erreur = ""
                    self._quand = time.monotonic()
                except Exception as exc:                          # noqa: BLE001 — l'annuaire ne doit rien casser
                    self.erreur = f"Anneau injoignable ({exc.__class__.__name__})"
                    # nouvel essai 30 s plus tard (avant : 10 min sans adresses après un redémarrage de la stack)
                    self._quand = time.monotonic() - max(0.0, limite - 30)
            return dict(self._services)

    def generation_sans_attendre(self) -> int | None:
        """0.8.0 : dernière génération connue, sans jamais faire attendre une requête : si elle est trop vieille,
        elle est relue en arrière-plan (au plus une minute de retard après « Se déconnecter » dans l'Anneau).
        None tant qu'on ne la connaît pas (l'Anneau ne répond pas)."""
        age_max = min(self.duree, AGE_GENERATION)
        if self.jeton and (self._quand is None or time.monotonic() - self._quand > age_max) \
                and not self._verrou.locked():
            threading.Thread(target=self.services, args=(age_max,), daemon=True, name="annuaire").start()
        return self.generation_commune

    def adresse(self, nom: str, prive: bool = False, repli: str = "") -> str:
        """Adresse du service « nom » pour le navigateur : privée si la page vient du réseau privé et que
        l'Anneau en connaît une ; sinon la locale ; sinon le repli."""
        s = self.services().get(cle(nom))
        if not s:
            return repli
        return ((s.get("privee") if prive else "") or s.get("locale") or repli).rstrip("/")


# ---------------------------------------------------------------- réglages d'usage (contrat 2)

CONTRAT_SAUVEGARDE = 1
# 0.8.2 (audit, M3) : par mots du nom et non plus par morceau (« code_postal » et « mot_cle » ne sont plus écartés
# à tort ; « mdp », « pwd », « pass » le sont désormais).
_MOTS_SECRETS = {"password", "passwd", "pass", "pwd", "mdp", "motdepasse", "secret", "jeton", "token", "cle", "key",
                 "apikey", "code", "hash", "webhook", "identifiant", "login", "user", "username", "email", "courriel",
                 "dsn", "auth", "authorization", "cookie", "session", "private", "prive"}
_DANS_LE_NOM = ("password", "motdepasse", "apikey", "webhook", "secret", "token", "jeton")   # même collés (« monTokenX »)
_INOFFENSIFS = {("code", "postal"), ("code", "pays"), ("code", "couleur"), ("code", "langue"), ("mot", "cle"),
                ("cle", "tri")}
_URL_AVEC_IDENTIFIANTS = re.compile(r"://[^/\s:@]+:[^/\s@]+@")


def _mots(nom: str) -> list[str]:
    import unicodedata
    plat = unicodedata.normalize("NFD", nom or "").encode("ascii", "ignore").decode()
    plat = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", plat).lower()
    return [m for m in re.split(r"[^a-z0-9]+", plat) if m]


def est_secret(nom: str) -> bool:
    """Même esprit que la règle d'Atlas : tout nom qui ressemble à un secret est écarté des sauvegardes."""
    mots = _mots(nom)
    paires = set(zip(mots, mots[1:]))
    for i, m in enumerate(mots):
        if m in _MOTS_SECRETS and not any(p in _INOFFENSIFS for p in paires if m in p):
            return True
    colle = "".join(mots)
    return any(m in colle for m in _DANS_LE_NOM)


def valeur_secrete(v) -> bool:
    """0.8.2 : une valeur qui porte des identifiants (adresse « https://nom:motdepasse@hote ») ne sort jamais."""
    return isinstance(v, str) and bool(_URL_AVEC_IDENTIFIANTS.search(v))


def _convertir(brut: str, modele):
    """Valeur d'une variable (texte) vers le type de la valeur par défaut."""
    if isinstance(modele, bool):
        return brut.strip().lower() in VRAI
    if isinstance(modele, int):
        return int(brut.strip())
    if isinstance(modele, float):
        return float(brut.strip().replace(",", "."))
    if isinstance(modele, list):
        sep = "|" if "|" in brut else ","
        return [x.strip() for x in brut.split(sep) if x.strip()]
    return brut.strip()


def _meme_type(valeur, modele):
    """Accepte une valeur reçue de l'écran ou d'une sauvegarde si elle a le type de la valeur par défaut."""
    if isinstance(modele, bool):
        if isinstance(valeur, bool):
            return valeur
        raise ValueError("oui ou non attendu")
    if isinstance(modele, int) and not isinstance(modele, bool):
        if isinstance(valeur, bool):
            raise ValueError("nombre entier attendu")
        if isinstance(valeur, float) and (not math.isfinite(valeur) or valeur != int(valeur)):
            raise ValueError("nombre entier attendu")
        try:
            return int(valeur)
        except OverflowError as exc:
            raise ValueError("nombre entier attendu") from exc
    if isinstance(modele, float):
        v = float(valeur)
        if not math.isfinite(v):           # nan ou inf cassaient l'écran et la sauvegarde pour de bon
            raise ValueError("nombre fini attendu")
        return v
    if isinstance(modele, list):
        if isinstance(valeur, str):
            return _convertir(valeur, modele)
        if isinstance(valeur, list):
            return [str(x).strip() for x in valeur if str(x).strip()]
        raise ValueError("liste attendue")
    if isinstance(valeur, (dict, list)):
        raise ValueError("texte attendu")
    return "" if valeur is None else str(valeur)


class Reglages:
    """Réglages d'usage d'une appli, gardés dans un fichier JSON de son dossier de données.

    defauts   : {clé: valeur par défaut} — le type de la valeur par défaut fixe le type du réglage ;
    variables : {clé: NOM_DE_VARIABLE} — au premier démarrage, une clé absente du fichier prend la valeur de sa
                variable si elle est posée (reprise depuis la stack), sinon la valeur par défaut. Ensuite la variable
                n'est plus lue : le réglage se change dans l'écran Réglages.
    """

    def __init__(self, chemin: str | Path, defauts: dict, variables: dict | None = None):
        self.chemin = Path(chemin)
        self.defauts = dict(defauts)
        self._verrou = threading.Lock()
        self.repris: list[str] = []          # clés reprises d'une variable à ce démarrage (pour le journal)
        donnees: dict = {}
        try:
            donnees = json.loads(self.chemin.read_text(encoding="utf-8"))
            if not isinstance(donnees, dict):
                donnees = {}
        except ValueError:
            # fichier abîmé : mis de côté (.corrompu) au lieu d'être écrasé sans copie
            with contextlib.suppress(OSError):
                os.replace(self.chemin, self.chemin.with_suffix(".corrompu"))
            donnees = {}
        except OSError:
            donnees = {}
        change = False
        for k, defaut in self.defauts.items():
            if k in donnees:
                try:
                    donnees[k] = _meme_type(donnees[k], defaut)
                except (TypeError, ValueError):
                    donnees[k] = defaut
                    change = True
                continue
            brut = _env((variables or {}).get(k, ""))
            valeur = defaut
            if brut:
                try:
                    valeur = _convertir(brut, defaut)
                    self.repris.append(k)
                except (TypeError, ValueError):
                    valeur = defaut
            donnees[k] = valeur
            change = True
        self._donnees = {k: donnees[k] for k in self.defauts}
        if change:
            self._ecrire()

    def _ecrire(self) -> None:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.chemin.with_suffix(self.chemin.suffix + ".tmp")
        tmp.write_text(json.dumps(self._donnees, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.chemin)

    def tout(self) -> dict:
        with self._verrou:
            return json.loads(json.dumps(self._donnees))

    def get(self, k: str):
        with self._verrou:
            return json.loads(json.dumps(self._donnees[k]))

    def changer(self, valeurs: dict) -> dict:
        """Change les clés connues (les autres sont ignorées) ; ValueError si une valeur n'a pas le bon type."""
        propres = {}
        for k, v in (valeurs or {}).items():
            if k in self.defauts:
                propres[k] = _meme_type(v, self.defauts[k])
        with self._verrou:
            self._donnees.update(propres)
            self._ecrire()
            return json.loads(json.dumps(self._donnees))


# ---------------------------------------------------------------- sauvegarde et restauration (contrat de sauvegarde 1)

def _json_simple(v) -> bool:
    try:
        json.dumps(v)
        return True
    except (TypeError, ValueError):
        return False


def reglages_publics(reglages: dict, exclus=()) -> dict:
    """Les réglages qui peuvent sortir de l'appli : ni nom de secret, ni clé exclue par l'appli."""
    ex = {cle(e) for e in exclus}
    return {k: v for k, v in (reglages or {}).items()
            if not est_secret(k) and cle(k) not in ex and _json_simple(v) and not valeur_secrete(v)}


def reglages_ecartes(reglages: dict, exclus=()) -> list[str]:
    """0.8.2 (M3) : les noms des réglages écartés comme secrets (jamais leur valeur), pour le dire à l'écran.
    Les réglages exclus exprès par l'appli (« exclus ») n'y figurent pas : ils ne sont pas à sauvegarder."""
    publics = reglages_publics(reglages, exclus)
    return sorted(k for k in (reglages or {}) if k not in publics and k not in set(exclus))


def sauvegarde(appli: str, version: str, reglages: dict, exclus=()) -> dict:
    """Réponse de GET /externe/sauvegarde : réglages et version seulement, jamais de variable ni de secret."""
    return {"contrat": CONTRAT_SAUVEGARDE, "appli": appli, "version": version,
            "le": datetime.now().astimezone().isoformat(timespec="seconds"),
            "reglages": reglages_publics(reglages, exclus), "ecartes": reglages_ecartes(reglages, exclus)}


def differences(actuels: dict, sauves: dict, exclus=()) -> list[dict]:
    """Réglages d'une sauvegarde qui diffèrent de l'actuel, pour les clés que l'appli connaît encore."""
    s = reglages_publics(sauves, exclus)
    return [{"cle": k, "actuel": actuels.get(k), "sauve": v}
            for k, v in sorted(s.items()) if k in actuels and actuels.get(k) != v]


def lire_sauvegarde(appli: str, le: str = "", url: str | None = None, jeton: str | None = None, lire=None) -> dict:
    """Demande à l'Anneau (jeton commun) : sans « le », {"dates": ["AAAA-MM-JJ", …]} (la plus récente d'abord) ;
    avec « le », {"le", "version", "reglages"} de cette appli ce jour-là. Lève une exception si l'Anneau ne répond
    pas ou n'a rien : l'appli l'affiche telle quelle."""
    base = (url if url is not None else (_env("MAISON_ANNEAU_URL") or "http://anneau:8094")).rstrip("/")
    adresse = f"{base}/externe/sauvegardes/{urllib.parse.quote(appli)}"
    if le:
        adresse += "?le=" + urllib.parse.quote(le)
    jet = jeton if jeton is not None else jeton_a_envoyer()
    if lire is not None:
        return lire(adresse, jet)
    demande = urllib.request.Request(adresse, headers={"Authorization": f"Bearer {jet}"})
    with urllib.request.urlopen(demande, timeout=10) as r:          # noqa: S310 (adresse de la stack)
        return json.loads(r.read().decode())


# ---------------------------------------------------------------- santé des tâches de fond (0.9.0)
# Registre en mémoire : un seul worker uvicorn (voir l'en-tête du module).

journal = logging.getLogger("maison")
MARGE_S = 600                 # 10 min de marge avant de dire « en retard » ou de quitter « jamais »
TOUR_MAX_S = 7200             # un tour qui dure plus que sa période (2 h au plus) est « bloqué »
LONGUEUR_MESSAGE = 160

# Ce qui ressemble à un secret dans un message d'erreur : remplacé par « … » avant d'être gardé.
_SECRETS_DANS_TEXTE = (
    # adresse avec identifiants : https://nom:motdepasse@hote/… (ou https://jeton@hote/…)
    (re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s/@'\"<>]+@[^\s'\"<>]*", re.I), "…"),
    # « Bearer xxx », « Basic xxx » (en-tête Authorization recopié dans une erreur)
    (re.compile(r"\b(bearer|basic)\s+[^\s'\",;]+", re.I), r"\1 …"),
    # « token=xxx », « api_key: xxx », « password=xxx »… (le nom reste, la valeur part)
    (re.compile(r"\b([a-z0-9_\-]*(?:token|jeton|password|passwd|pwd|mdp|secret|api[_\-]?key|apikey|key|cle|auth|"
                r"signature|sig|session|cookie)[a-z0-9_\-]*)(\s*[=:]\s*)(?!…)[^\s&;,'\"<>]+", re.I), r"\1\2…"),
)


def masquer_secrets(texte: str) -> str:
    """Remplace par « … » toute sous-chaîne qui ressemble à un secret (adresse avec identifiants, « token=… »,
    « Bearer … »). Prudent exprès : mieux vaut un message trop masqué qu'un secret dans /health."""
    t = str(texte or "")
    for motif, remplacement in _SECRETS_DANS_TEXTE:
        t = motif.sub(remplacement, t)
    return t


def message_erreur(exc: BaseException) -> str:
    """Type de l'exception + première ligne, secrets masqués, 160 caractères au plus."""
    lignes = str(exc).strip().splitlines()
    texte = exc.__class__.__name__ + (": " + lignes[0].strip() if lignes and lignes[0].strip() else "")
    texte = masquer_secrets(texte)
    return texte if len(texte) <= LONGUEUR_MESSAGE else texte[:LONGUEUR_MESSAGE - 1] + "…"


def _iso(t: float | None) -> str | None:
    return None if t is None else datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")


class Taches:
    """Registre des tâches de fond d'une appli (contrat /health 0.9.0).

    declarer(nom, periode_s, type)  « reguliere » (boucle qui revient toutes les periode_s secondes) ou « demande »
                                    (import, fabrication lancés à la main : jamais d'orange dans l'Anneau) ;
    with tour(nom): …               marque le début, puis la réussite ou l'erreur (l'exception repart telle quelle) ;
    async with tour_async(nom): …   même chose dans une coroutine ; une annulation (arrêt de l'appli) n'est pas
                                    une erreur ;
    etat(avec_messages)             liste au format du contrat.

    États d'une tâche régulière : « bloquee » si un tour dure depuis plus de min(période, 2 h) ; « ok » si la
    dernière réussite a moins de 2 × période + 10 min ; « jamais » si aucun tour fini depuis le démarrage et
    démarrage il y a moins de période + 10 min ; sinon « en_retard » (erreur, boucle morte…).
    Tâche à la demande : « ok », « erreur » (dernier tour échoué) ou « jamais ».
    `horloge` (secondes depuis 1970) se remplace dans les tests.
    """

    def __init__(self, horloge=time.time):
        self.horloge = horloge
        self._verrou = threading.Lock()
        self._taches: dict[str, dict] = {}
        self._numero = 0

    def declarer(self, nom: str, periode_s: float | None = None, type: str = "reguliere") -> None:   # noqa: A002
        if type not in ("reguliere", "demande"):
            raise ValueError("type « reguliere » ou « demande »")
        if type == "reguliere" and (not periode_s or periode_s <= 0):
            raise ValueError(f"tâche régulière « {nom} » sans période")
        with self._verrou:
            t = self._taches.get(nom)
            if t is None:
                self._taches[nom] = {"type": type, "periode_s": periode_s, "declaree": self.horloge(),
                                     "en_cours": {}, "derniere_reussite": None, "dernier_essai": None,
                                     "derniere_erreur": None, "message": "", "dernier": None}
            else:                      # redéclarée (nouveau démarrage du cycle de vie dans les tests) : garde l'histoire
                t.update(type=type, periode_s=periode_s)

    def _debut(self, nom: str) -> int:
        if nom not in self._taches:    # oubli de declarer : suivie comme tâche à la demande plutôt que de casser
            self.declarer(nom, type="demande")
        with self._verrou:
            self._numero += 1
            t = self._taches[nom]
            maintenant = self.horloge()
            t["en_cours"][self._numero] = maintenant
            t["dernier_essai"] = maintenant
            return self._numero

    def _fin(self, nom: str, numero: int, exc: BaseException | None, annule: bool = False) -> None:
        with self._verrou:
            t = self._taches[nom]
            t["en_cours"].pop(numero, None)
            if annule:
                return
            maintenant = self.horloge()
            if exc is None:
                t["derniere_reussite"] = maintenant
                t["dernier"] = "ok"
            else:
                t["derniere_erreur"] = maintenant
                t["message"] = message_erreur(exc)
                t["dernier"] = "erreur"

    @contextlib.contextmanager
    def tour(self, nom: str):
        numero = self._debut(nom)
        try:
            yield
        except Exception as exc:
            self._fin(nom, numero, exc)
            raise
        except BaseException:          # KeyboardInterrupt, arrêt : ni réussite ni erreur
            self._fin(nom, numero, None, annule=True)
            raise
        else:
            self._fin(nom, numero, None)

    @contextlib.asynccontextmanager
    async def tour_async(self, nom: str):
        numero = self._debut(nom)
        try:
            yield
        except asyncio.CancelledError:
            self._fin(nom, numero, None, annule=True)
            raise
        except Exception as exc:
            self._fin(nom, numero, exc)
            raise
        except BaseException:
            self._fin(nom, numero, None, annule=True)
            raise
        else:
            self._fin(nom, numero, None)

    def _etat_de(self, t: dict, maintenant: float) -> str:
        if t["type"] == "demande":
            return {"ok": "ok", "erreur": "erreur"}.get(t["dernier"], "jamais")
        periode = float(t["periode_s"])
        if t["en_cours"] and maintenant - min(t["en_cours"].values()) > min(periode, TOUR_MAX_S):
            return "bloquee"
        if t["derniere_reussite"] is not None and maintenant - t["derniere_reussite"] < 2 * periode + MARGE_S:
            return "ok"
        if t["dernier"] is None and maintenant - t["declaree"] < periode + MARGE_S:
            return "jamais"
        return "en_retard"

    def etat(self, avec_messages: bool = False) -> list[dict]:
        with self._verrou:
            maintenant = self.horloge()
            sortie = []
            for nom, t in self._taches.items():
                e = {"nom": nom, "type": t["type"], "periode_s": t["periode_s"], "etat": self._etat_de(t, maintenant),
                     "derniere_reussite": _iso(t["derniere_reussite"]), "dernier_essai": _iso(t["dernier_essai"]),
                     "derniere_erreur": _iso(t["derniere_erreur"])}
                if avec_messages:
                    e["message"] = t["message"]
                sortie.append(e)
            return sortie


TACHES = Taches()


# ---------------------------------------------------------------- copie cohérente des bases SQLite (0.9.0)

# Heure de Paris de la copie de nuit, étalée par appli (avant la collecte de l'Anneau à 03:30).
HEURES_COPIE = {"carnet": "01:00", "gazette": "01:10", "douze-points": "01:20", "sillage": "01:30",
                "millesime": "01:40", "transhumance": "01:50", "chambre-noire": "02:00", "comptoir": "02:10",
                "scriptorium": "02:20"}
TACHE_COPIE = "copie-des-bases"
_COPIE: dict = {"dossier": None, "dernier": None}
_COPIE_VERROU = threading.Lock()


def _nom_copie(chemin) -> str:
    return Path(chemin).stem


def _ecrire_copie_json(dossier: Path, resultat: dict) -> None:
    tmp = dossier / "copie.json.tmp"
    tmp.write_text(json.dumps(resultat, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, dossier / "copie.json")


def _retenir_copie(dossier: Path, resultat: dict) -> None:
    with _COPIE_VERROU:
        _COPIE.update(dossier=dossier, dernier=resultat)
    with contextlib.suppress(OSError):
        _ecrire_copie_json(dossier, resultat)


def _ouvrir_sqlite(chemin: Path, lecture_seule: bool = False):
    """Ouverture par défaut des bases à copier (SQLite en clair)."""
    if lecture_seule:
        return sqlite3.connect(Path(chemin).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    return sqlite3.connect(chemin)


def copier_bases(chemins, dossier, ouvrir=None) -> dict:
    """Copie cohérente de chaque base SQLite de l'appli (même pendant une écriture : API de sauvegarde de SQLite),
    vers <dossier>/<nom>-derniere.db, écrasée à chaque fois (Hyper Backup tient l'historique).

    Toutes les bases d'un coup : chacune est d'abord copiée en <nom>-derniere.db.partiel et vérifiée
    (PRAGMA integrity_check) ; c'est seulement quand toutes sont bonnes qu'elles remplacent les copies précédentes.
    Une copie qui échoue l'intégrité est effacée, et l'erreur repart (la tâche passe en erreur). Les copies sont
    en journal « delete » : un seul fichier par base, sans -wal ni -shm, prêt à remettre en place.
    0.9.1 : `ouvrir(chemin, lecture_seule)` rend une connexion (défaut : SQLite en clair) ; une appli à base
    chiffrée (carnet, SQLCipher) passe la sienne : la copie reste chiffrée avec la même clé.
    Retour (format copie_base de /health) : {"le", "ok", "bases", "taille"} ; gardé en mémoire et dans
    <dossier>/copie.json. Bloquant : à lancer dans un fil (asyncio.to_thread), jamais dans la boucle du serveur.
    """
    ouvrir = ouvrir or _ouvrir_sqlite
    dossier = Path(dossier)
    chemins = [Path(c) for c in chemins]
    noms = [_nom_copie(c) for c in chemins]
    if len(set(noms)) != len(noms):
        raise ValueError("deux bases portent le même nom : copies impossibles à distinguer")
    bases = [c.name for c in chemins]
    partiels: list[Path] = []
    try:
        dossier.mkdir(parents=True, exist_ok=True)
        for chemin, nom in zip(chemins, noms):
            if not chemin.is_file():
                raise FileNotFoundError(f"base absente : {chemin.name}")
            partiel = dossier / f"{nom}-derniere.db.partiel"
            partiels.append(partiel)
            with contextlib.suppress(FileNotFoundError):
                partiel.unlink()
            # lecture seule : la copie ne crée jamais une base vide à la place d'une base disparue
            src = ouvrir(chemin, True)
            try:
                dst = ouvrir(partiel, False)
                try:
                    src.backup(dst)            # en une seule étape : instantané cohérent de la base
                finally:
                    dst.close()
            finally:
                src.close()
            verif = ouvrir(partiel, False)
            try:
                verif.execute("PRAGMA journal_mode=DELETE").fetchall()
                lignes = [r[0] for r in verif.execute("PRAGMA integrity_check").fetchall()]
            finally:
                verif.close()
            if lignes != ["ok"]:
                raise sqlite3.DatabaseError(f"copie de {chemin.name} abîmée (integrity_check : {lignes[:1]})")
        taille = 0
        for partiel, nom in zip(partiels, noms):
            final = dossier / f"{nom}-derniere.db"
            os.replace(partiel, final)
            taille += final.stat().st_size
    except BaseException:
        for partiel in partiels:
            with contextlib.suppress(OSError):
                partiel.unlink()
        if dossier.is_dir():
            _retenir_copie(dossier, {"le": _iso(time.time()), "ok": False, "bases": bases, "taille": 0})
        raise
    resultat = {"le": _iso(time.time()), "ok": True, "bases": bases, "taille": taille}
    _retenir_copie(dossier, resultat)
    return resultat


def copie_base_etat() -> dict | None:
    """Dernière copie connue (format copie_base de /health) ; None pour une appli sans base (aucune copie prévue).
    Copie prévue mais jamais faite : {"le": None, "ok": False, …}."""
    with _COPIE_VERROU:
        return None if _COPIE["dernier"] is None else dict(_COPIE["dernier"])


def _charger_copie(dossier: Path, bases: list[str]) -> None:
    """Au démarrage : reprend la dernière copie dans <dossier>/copie.json (survit au redémarrage)."""
    try:
        lu = json.loads((dossier / "copie.json").read_text(encoding="utf-8"))
        if not isinstance(lu, dict) or "ok" not in lu:
            raise ValueError
        resultat = {"le": lu.get("le"), "ok": bool(lu.get("ok")), "bases": list(lu.get("bases") or bases),
                    "taille": int(lu.get("taille") or 0)}
    except (OSError, ValueError, TypeError):
        resultat = {"le": None, "ok": False, "bases": bases, "taille": 0}
    with _COPIE_VERROU:
        _COPIE.update(dossier=dossier, dernier=resultat)


# Heure de Paris sans dépendre du TZ du conteneur. zoneinfo d'abord ; s'il manque les données de fuseau
# (image sans tzdata), règle européenne : heure d'été du dernier dimanche de mars au dernier dimanche
# d'octobre, 01:00 UTC.
try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:                      # noqa: BLE001 — pas de données de fuseau dans l'image
    PARIS = None


def _dernier_dimanche(annee: int, mois: int) -> date:
    d = date(annee, mois + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - 6) % 7)


def _decalage_paris(utc: datetime) -> timedelta:
    """Décalage de Paris à l'instant UTC donné (repli sans zoneinfo)."""
    debut = datetime.combine(_dernier_dimanche(utc.year, 3), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    fin = datetime.combine(_dernier_dimanche(utc.year, 10), datetime.min.time(), timezone.utc) + timedelta(hours=1)
    return timedelta(hours=2 if debut <= utc < fin else 1)


def prochaine_copie(heure_paris: str, maintenant: datetime | None = None, paris=...) -> datetime:
    """Prochain instant (en UTC) où il est « HH:MM » à Paris, strictement après maintenant (UTC par défaut).
    Une heure qui n'existe pas (passage à l'heure d'été) tombe une heure plus tard."""
    zone = PARIS if paris is ... else paris
    h, m = (int(x) for x in heure_paris.split(":"))
    utc = (maintenant or datetime.now(timezone.utc)).astimezone(timezone.utc)
    for jours in range(0, 3):
        if zone is not None:
            jour = utc.astimezone(zone).date() + timedelta(days=jours)
            cible = datetime(jour.year, jour.month, jour.day, h, m, tzinfo=zone).astimezone(timezone.utc)
        else:
            jour = (utc + _decalage_paris(utc)).date() + timedelta(days=jours)
            local = datetime(jour.year, jour.month, jour.day, h, m, tzinfo=timezone.utc)   # heure de Paris « nue »
            cible = local - timedelta(hours=1)                 # hiver, et heure qui n'existe pas (une heure plus tard)
            if _decalage_paris(local - timedelta(hours=2)) == timedelta(hours=2):
                cible = local - timedelta(hours=2)             # été
        if cible > utc:
            return cible
    raise RuntimeError("heure de copie introuvable")       # impossible : un jour plus tard convient toujours


async def planifier_copie(appli: str, chemins, dossier, heure_paris: str | None = None, *, dormir=asyncio.sleep,
                          tours: int | None = None, ouvrir=None) -> None:
    """Boucle de nuit : à l'heure de Paris de l'appli (HEURES_COPIE), copier_bases dans un fil à part, sous la tâche
    régulière « copie-des-bases » (24 h) du registre. Une copie ratée est notée (tâche en retard, copie_base ok:
    false) et la boucle continue. À lancer au démarrage : asyncio.create_task(maison.planifier_copie(...)).
    `dormir` et `tours` servent aux tests."""
    heure = heure_paris or HEURES_COPIE[appli]
    dossier = Path(dossier)
    chemins = [Path(c) for c in chemins]
    TACHES.declarer(TACHE_COPIE, 86400)
    _charger_copie(dossier, [c.name for c in chemins])
    fait = 0
    while tours is None or fait < tours:
        cible = prochaine_copie(heure)
        # par morceaux d'une heure au plus : une horloge qui saute (veille du NAS, réglage) ne fait pas rater la nuit
        while (reste := (cible - datetime.now(timezone.utc)).total_seconds()) > 0:
            await dormir(min(reste, 3600))
        try:
            async with TACHES.tour_async(TACHE_COPIE):
                await asyncio.to_thread(copier_bases, chemins, dossier, ouvrir)
        except Exception as exc:       # noqa: BLE001 — la boucle de nuit ne meurt pas d'une copie ratée
            journal.warning("%s : copie des bases ratée (%s)", appli, message_erreur(exc))
        fait += 1


def sante(request=None, jeton_commun=None, session_ok: bool = False) -> dict:
    """Champs à ajouter au /health de l'appli (rien d'existant ne change) :
    {"version_socle", "taches", "copie_base"}. Les messages d'erreur des tâches n'y sont que si la requête porte
    le jeton commun (Authorization: Bearer …, comparé en temps constant) ou si session_ok (session valide) ;
    sinon la clé « message » est absente. jeton_commun : jetons acceptés (défaut : maison.jetons())."""
    if isinstance(jeton_commun, str):
        acceptes: tuple = (jeton_commun,) if jeton_commun else ()
    else:
        acceptes = tuple(jeton_commun) if jeton_commun is not None else jetons()
    autorise = bool(session_ok)
    if not autorise and request is not None:
        autorise = jeton_valide(jeton_propose(request.headers), acceptes)
    return {"version_socle": VERSION_SOCLE, "taches": TACHES.etat(avec_messages=autorise),
            "copie_base": copie_base_etat()}


# ---------------------------------------------------------------- fiches « Connexion » (contrat 3, 0.10.0)

ETATS_SERVICE = ("repond", "ne_repond_pas", "relie", "pas_relie")
GENRES_SERVICE = ("exterieur", "maison")
DELAI_VERIFIER_S = 30          # au plus un essai par service toutes les 30 s ; avant, le dernier résultat revient
DUREE_ESSAI_S = 8              # un essai plus long est arrêté et compte « ne répond pas »
_ADRESSE = re.compile(r"\b(?:https?|wss?|ftp)://\S+", re.I)
_HOTE_PORT = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b|\b[\w-]+(?:\.[\w-]+)+:\d{2,5}\b")
_ID_SERVICE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def cle_anneau() -> str:
    """ANNEAU_CLE (vide : l'Anneau ne lit pas les fiches)."""
    return _env("ANNEAU_CLE")


def cle_anneau_valide(entetes) -> bool:
    """Vrai si la requête porte ANNEAU_CLE (Authorization: Bearer …), comparée en temps constant."""
    c = cle_anneau()
    return bool(c) and jeton_valide(jeton_propose(entetes), (c,))


def nettoyer_detail(texte) -> str | None:
    """Phrase montrée sous une fiche : secrets masqués, adresses et hôtes retirés, une ligne, 160 caractères au plus."""
    if texte is None:
        return None
    t = masquer_secrets(str(texte)).strip().splitlines()
    t = t[0].strip() if t else ""
    t = _HOTE_PORT.sub("…", _ADRESSE.sub("…", t))
    if not t:
        return None
    return t if len(t) <= LONGUEUR_MESSAGE else t[:LONGUEUR_MESSAGE - 1] + "…"


def _textes(v, n: int = 30, long: int = 600) -> list[str]:
    return [str(x)[:long] for x in (v if isinstance(v, list) else [])[:n] if isinstance(x, (str, int, float))]


def nettoyer_guide(g) -> dict | None:
    """Guide d'une fiche (0.11.0) relu champ par champ : clés connues, textes bornés, secrets masqués. None si vide."""
    if not isinstance(g, dict):
        return None
    m = masquer_secrets
    sortie = {
        "reglages": [{"nom": m(str(r.get("nom", "")))[:80], "valeur": m(str(r.get("valeur", "")))[:300]}
                     for r in (g.get("reglages") or [])[:20] if isinstance(r, dict) and r.get("nom")],
        "allumer": [m(x) for x in _textes(g.get("allumer"))],
        "pannes": [{"signe": m(str(p.get("signe", "")))[:200], "faire": [m(x) for x in _textes(p.get("faire"), 12)],
                    "commandes": [m(x) for x in _textes(p.get("commandes"), 8, 400)]}
                   for p in (g.get("pannes") or [])[:20] if isinstance(p, dict) and p.get("signe")],
        "une_fois": [{"texte": m(str(u.get("texte", "")))[:600], "commande": m(str(u.get("commande", "") or ""))[:400]}
                     for u in (g.get("une_fois") or [])[:20] if isinstance(u, dict) and u.get("texte")],
        "terminal": m(str(g.get("terminal") or ""))[:200],
        "note": m(str(g.get("note") or ""))[:600],
    }
    return sortie if any(sortie.values()) else None


def _valeur(v):
    return v() if callable(v) else v


class Services:
    """Registre des services extérieurs d'une appli (fiches « Connexion », contrat 3).

    ajouter(id, nom, lit=, ecrit=, regle=, essai=, reglage=, genre=, cible=, geste=, derniere_ecriture=)
      id                 identifiant commun (liste du coffre : immich, carnet, home-assistant, icloud…)
      lit, ecrit         phrases montrées telles quelles (« Rien. » si rien n'est écrit)
      regle              booléen ou fonction : le service est-il réglé dans la stack ?
      essai              fonction (ou coroutine) LÉGÈRE : lit une version, un état ; n'écrit rien, ne coûte rien,
                         ne réveille rien. Rend True/False, (bool, phrase), ou lève une exception (= ne répond pas).
      reglage            nom de la variable de la stack qui le relie (montré quand il n'est pas réglé)
      genre              « exterieur » ou « maison » (une autre appli maison ; cible = sa clé)
      geste              {"id", "nom"} : au plus un geste qui écrit (Synchroniser, Livrer…), porté par l'appli
      derniere_ecriture  fonction rendant une date ISO (ou None) : dernière écriture de l'appli chez ce service
      guide              (0.11.0) dict ou fonction rendant un dict, pour un service qu'on allume et répare soi-même
                         (PC de calcul, IA du PC) : {"reglages": [{"nom", "valeur"}], "allumer": [phrase],
                         "pannes": [{"signe", "faire": [phrase], "commandes": [ligne]}], "une_fois": [{"texte", "commande"}],
                         "terminal": phrase (où taper les commandes), "note": phrase}. Tout est facultatif ; rien de
                         secret (le guide s'affiche aussi dans l'Anneau).
    """

    def __init__(self, appli: str, simule: bool = False, delai_s: float = DELAI_VERIFIER_S,
                 duree_essai_s: float = DUREE_ESSAI_S):
        self.appli = appli
        self.simule = simule
        self.delai_s = delai_s
        self.duree_essai_s = duree_essai_s
        self._ordre: list[str] = []
        self._def: dict[str, dict] = {}
        self._dernier: dict[str, dict] = {}
        self._verrou = threading.Lock()

    def ajouter(self, id: str, nom: str, *, lit: str, ecrit: str, regle=True, essai=None, reglage: str | None = None,
                genre: str = "exterieur", cible: str | None = None, geste: dict | None = None,
                derniere_ecriture=None, guide=None) -> "Services":
        if not _ID_SERVICE.match(id or ""):
            raise ValueError(f"identifiant de service invalide : {id!r}")
        if id in self._def:
            raise ValueError(f"service déjà déclaré : {id}")
        if genre not in GENRES_SERVICE:
            raise ValueError(f"genre inconnu : {genre!r}")
        if geste is not None and not (isinstance(geste, dict) and geste.get("id") and geste.get("nom")):
            raise ValueError("geste attendu sous la forme {'id': …, 'nom': …}")
        self._ordre.append(id)
        self._def[id] = {"id": id, "nom": nom, "lit": lit, "ecrit": ecrit or "Rien.", "regle": regle, "essai": essai,
                         "reglage": reglage, "genre": genre, "cible": cible, "geste": geste,
                         "derniere_ecriture": derniere_ecriture, "guide": guide}
        return self

    def ids(self) -> list[str]:
        return list(self._ordre)

    def _fiche(self, id: str) -> dict:
        d = self._def[id]
        try:
            regle = bool(_valeur(d["regle"]))
        except Exception:                                 # noqa: BLE001 — un réglage illisible = pas relié
            regle = False
        dernier = self._dernier.get(id) or {}
        if not regle:
            etat = "pas_relie"
        elif dernier:
            etat = "repond" if dernier.get("ok") else "ne_repond_pas"
        else:
            etat = "relie"
        try:
            ecriture = _valeur(d["derniere_ecriture"]) if d["derniere_ecriture"] is not None else None
        except Exception:                                 # noqa: BLE001
            ecriture = None
        try:
            guide = nettoyer_guide(_valeur(d["guide"])) if d["guide"] is not None else None
        except Exception:                                 # noqa: BLE001 — un guide illisible n'empêche pas la fiche
            guide = None
        return {"id": id, "nom": d["nom"], "genre": d["genre"], "cible": d["cible"], "etat": etat,
                "lit": d["lit"], "ecrit": d["ecrit"], "reglage": d["reglage"] if not regle else None,
                "detail": dernier.get("detail") if regle else None,
                "verifie_le": dernier.get("le") if regle else None,
                "derniere_ecriture": ecriture if isinstance(ecriture, str) else None,
                "gestes": [dict(d["geste"])] if d["geste"] else [], "guide": guide}

    def liste(self) -> dict:
        """Réponse de GET /api/maison/services : aucun essai lancé, le dernier résultat et son âge."""
        return {"contrat": CONTRAT, "appli": self.appli, "simule": self.simule,
                "services": [self._fiche(i) for i in self._ordre]}

    def _noter(self, id: str, ok: bool, detail) -> None:
        self._dernier[id] = {"ok": bool(ok), "detail": nettoyer_detail(detail),
                             "le": datetime.now().astimezone().isoformat(timespec="seconds"), "t": time.monotonic()}

    def _recent(self, id: str) -> bool:
        d = self._dernier.get(id)
        return bool(d) and time.monotonic() - d["t"] < self.delai_s

    @staticmethod
    def _lire_resultat(r) -> tuple[bool, str | None]:
        if isinstance(r, tuple):
            return bool(r[0]), (r[1] if len(r) > 1 else None)
        if isinstance(r, dict):
            return bool(r.get("ok")), r.get("detail")
        return bool(r), None

    def verifier(self, id: str) -> dict:
        """Un essai (synchrone). Inconnu : KeyError. Pas relié : la fiche telle quelle, sans essai."""
        if id not in self._def:
            raise KeyError(id)
        d = self._def[id]
        with self._verrou:
            if self._recent(id) or self._fiche(id)["etat"] == "pas_relie" or d["essai"] is None:
                return self._fiche(id)
        try:
            r = d["essai"]()
            if asyncio.iscoroutine(r):
                r = asyncio.run(asyncio.wait_for(r, self.duree_essai_s))
            ok, detail = self._lire_resultat(r)
        except Exception as exc:                          # noqa: BLE001 — l'essai a échoué : « ne répond pas »
            ok, detail = False, message_erreur(exc)
        self._noter(id, ok, detail)
        return self._fiche(id)

    async def verifier_async(self, id: str) -> dict:
        """Un essai depuis une route asynchrone : une coroutine est attendue, une fonction tourne à part."""
        if id not in self._def:
            raise KeyError(id)
        d = self._def[id]
        with self._verrou:
            if self._recent(id) or self._fiche(id)["etat"] == "pas_relie" or d["essai"] is None:
                return self._fiche(id)
        try:
            if asyncio.iscoroutinefunction(d["essai"]):
                r = await asyncio.wait_for(d["essai"](), self.duree_essai_s)
            else:
                r = await asyncio.wait_for(asyncio.to_thread(d["essai"]), self.duree_essai_s)
                if asyncio.iscoroutine(r):
                    r = await asyncio.wait_for(r, self.duree_essai_s)
            ok, detail = self._lire_resultat(r)
        except asyncio.TimeoutError:
            ok, detail = False, f"Pas de réponse en {int(self.duree_essai_s)} s."
        except Exception as exc:                          # noqa: BLE001
            ok, detail = False, message_erreur(exc)
        self._noter(id, ok, detail)
        return self._fiche(id)

    def noter(self, id: str, ok: bool, detail=None) -> None:
        """Pour un geste de l'appli (Synchroniser…) qui vient de joindre le service : son résultat sert d'essai."""
        if id in self._def:
            self._noter(id, ok, detail)


def adresse_anneau() -> str:
    """Adresse de l'Anneau dans la stack (MAISON_ANNEAU_URL, défaut http://anneau:8094)."""
    return (_env("MAISON_ANNEAU_URL") or "http://anneau:8094").rstrip("/")


def essai_http(url: str, chemin: str = "/health", jeton: str | None = None, duree: float = 5.0,
               entetes: dict | None = None) -> tuple[bool, str]:
    """Essai léger commun : un GET court (par défaut /health), rien d'écrit. (True, « Version x. ») si 2xx ;
    une erreur réseau ou HTTP lève une exception (le registre la note « ne répond pas », message nettoyé)."""
    if not url:
        raise ValueError("adresse absente")
    tetes = {"User-Agent": "maison", "Accept": "application/json", **(entetes or {})}
    if jeton:
        tetes["Authorization"] = f"Bearer {jeton}"
    req = urllib.request.Request(url.rstrip("/") + chemin, headers=tetes)
    with urllib.request.urlopen(req, timeout=duree) as r:    # noqa: S310 — adresse de la stack
        statut = r.status
        corps = r.read(65536)
    version = None
    try:
        donnees = json.loads(corps or b"null")
        if isinstance(donnees, dict):
            version = donnees.get("version") or donnees.get("version_socle")
    except ValueError:
        pass
    return 200 <= statut < 300, (f"Version {version}." if isinstance(version, str) and version else None)


CHEMIN_SERVICES = "/api/maison/services"


def monter_services(app, registre: Services, session_ok) -> None:
    """Branche les deux routes du contrat 3 sur une appli FastAPI/Starlette, AVANT sa propre garde : à appeler
    après les autres @app.middleware (le dernier ajouté passe en premier). session_ok(request) -> bool.
    Accès : session de l'appli, ou ANNEAU_CLE ; rien d'autre (MAISON_JETON n'ouvre pas les fiches)."""
    from starlette.responses import JSONResponse     # import local : maison.py reste sans dépendance

    def _reponse(corps, statut: int = 200):
        r = JSONResponse(corps, status_code=statut)
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.middleware("http")
    async def _services_maison(request, appel):
        chemin = request.url.path.rstrip("/")
        if chemin != CHEMIN_SERVICES and not chemin.startswith(CHEMIN_SERVICES + "/"):
            return await appel(request)
        try:
            permis = cle_anneau_valide(request.headers) or bool(session_ok(request))
        except Exception:                                 # noqa: BLE001 — garde illisible : refus
            permis = False
        if not permis:
            return _reponse({"detail": "Connexion nécessaire."}, 401)
        reste = chemin[len(CHEMIN_SERVICES):].strip("/").split("/") if chemin != CHEMIN_SERVICES else []
        if not reste and request.method == "GET":
            return _reponse(registre.liste())
        if len(reste) == 2 and reste[1] == "verifier" and request.method == "POST":
            try:
                return _reponse(await registre.verifier_async(reste[0]))
            except KeyError:
                return _reponse({"detail": "Service inconnu."}, 404)
        return _reponse({"detail": "Not Found"}, 404)

# ---------------------------------------------------------------- « À traiter » lu par l'Anneau (contrat 4, 0.12.0)

CHEMIN_A_TRAITER = "/api/maison/a-traiter"
DUREE_A_TRAITER_S = 60         # un calcul gardé une minute : l'Anneau peut relire sans charger l'appli
DELAI_A_TRAITER_S = 8          # au-delà, le calcul en cours continue mais la réponse part sans lui
_ID_TUILE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def tuiles_a_traiter(brutes, lien: str = "#/a-traiter") -> list[dict]:
    """Tuiles relues champ par champ : id court (lettres minuscules, chiffres, tirets), nom d'une ligne (60 caractères
    au plus, secrets et adresses retirés), nombre entier ≥ 0 ; une tuile mal formée est écartée sans bruit."""
    sortie, vus = [], set()
    for b in brutes or []:
        if not isinstance(b, dict):
            continue
        ident = str(b.get("id") or "")
        n = b.get("nombre")
        if not _ID_TUILE.match(ident) or ident in vus or isinstance(n, bool) or not isinstance(n, int) or n < 0:
            continue
        nom = nettoyer_detail(str(b.get("nom") or "")) or ident
        vus.add(ident)
        sortie.append({"id": ident, "nom": nom[:60], "nombre": n, "lien": f"{lien}?tuile={ident}"})
    return sortie


class ATraiter:
    """Le dernier calcul des tuiles « À traiter » d'une appli, gardé DUREE_A_TRAITER_S ; un seul calcul à la fois."""

    def __init__(self, calcul, lien: str = "#/a-traiter", horloge=time.monotonic):
        if not str(lien).startswith("#/"):
            raise ValueError("Le lien de l'écran « À traiter » commence par « #/ ».")
        self.calcul, self.lien, self.horloge = calcul, lien, horloge
        self._verrou = threading.Lock()
        self._dernier: dict | None = None
        self._quand = -math.inf
        self._en_cours: threading.Thread | None = None

    def _calculer(self) -> None:
        try:
            tuiles = tuiles_a_traiter(self.calcul(), self.lien)
            res = {"tuiles": tuiles, "total": sum(t["nombre"] for t in tuiles)}
        except Exception as exc:                          # noqa: BLE001 — l'erreur se lit, l'appli ne tombe pas
            res = {"erreur": nettoyer_detail(message_erreur(exc)) or "Calcul impossible."}
        res["le"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._verrou:
            self._dernier, self._quand = res, self.horloge()

    def lire(self, delai: float = DELAI_A_TRAITER_S) -> dict:
        with self._verrou:
            frais = self._dernier is not None and self.horloge() - self._quand < DUREE_A_TRAITER_S
            fil = self._en_cours
            if not frais and (fil is None or not fil.is_alive()):
                fil = self._en_cours = threading.Thread(target=self._calculer, daemon=True, name="a-traiter")
                fil.start()
        if not frais and fil is not None:
            fil.join(delai)
        with self._verrou:
            res = dict(self._dernier) if self._dernier is not None else {"erreur": "Calcul encore en cours.", "le": None}
        return {"contrat": CONTRAT_A_TRAITER, "lien": self.lien, "tuiles": [], "total": 0, **res}

    def oublier(self) -> None:
        """À appeler après un geste qui change l'« À traiter » : la prochaine lecture recalcule."""
        with self._verrou:
            self._quand = -math.inf


def monter_a_traiter(app, calcul, session_ok, lien: str = "#/a-traiter") -> ATraiter:
    """Branche GET /api/maison/a-traiter (contrat 4) AVANT la garde de l'appli (à appeler après ses autres
    @app.middleware, comme monter_services). Accès : session de l'appli, ou ANNEAU_CLE ; rien d'autre."""
    from starlette.concurrency import run_in_threadpool   # import local : maison.py reste sans dépendance
    from starlette.responses import JSONResponse

    registre = ATraiter(calcul, lien)

    @app.middleware("http")
    async def _a_traiter_maison(request, appel):
        if request.url.path.rstrip("/") != CHEMIN_A_TRAITER:
            return await appel(request)
        try:
            permis = cle_anneau_valide(request.headers) or bool(session_ok(request))
        except Exception:                                 # noqa: BLE001 — garde illisible : refus
            permis = False
        if not permis:
            r = JSONResponse({"detail": "Connexion nécessaire."}, status_code=401)
        elif request.method != "GET":
            r = JSONResponse({"detail": "Method Not Allowed"}, status_code=405)
        else:
            r = JSONResponse(await run_in_threadpool(registre.lire))
        r.headers["Cache-Control"] = "no-store"
        return r

    return registre


# ---------------------------------------------------------------- empreinte (copie non retouchée)

def empreinte_calculee(chemin: str | Path | None = None) -> str:
    texte = Path(chemin or __file__).read_text(encoding="utf-8")
    corps = texte.rsplit("\n# empreinte: ", 1)[0]
    return hashlib.sha256(corps.encode("utf-8")).hexdigest()[:16]


def empreinte_ecrite(chemin: str | Path | None = None) -> str:
    texte = Path(chemin or __file__).read_text(encoding="utf-8")
    return texte.rsplit("\n# empreinte: ", 1)[-1].strip() if "\n# empreinte: " in texte else ""


MARQUE_INTERFACE = "\n<!-- empreinte: "          # fichiers communs de l'interface (frontend/src/lib/services/*.svelte)
FICHIERS_INTERFACE = ("FicheService.svelte", "Services.svelte", "AllerALaTuile.svelte")


def empreinte_interface(chemin: str | Path) -> tuple[str, str]:
    """(écrite, calculée) pour un fichier commun de l'interface : égales si la copie n'a pas été retouchée."""
    texte = Path(chemin).read_text(encoding="utf-8")
    if MARQUE_INTERFACE not in texte:
        return "", hashlib.sha256(texte.rstrip("\n").encode("utf-8")).hexdigest()[:16]
    corps, fin = texte.rsplit(MARQUE_INTERFACE, 1)
    return fin.replace("-->", "").strip(), hashlib.sha256(corps.rstrip("\n").encode("utf-8")).hexdigest()[:16]
# empreinte: ef43b95657e5a9ad
