"""Fiche d'un film (0.7.0) : fonctions PURES qui disent un film en mots du quotidien (aucune lecture de fichier, aucun
réseau, aucune base).

- `titre_affiche` : « Le Film (2019) (tt1234567) » -> titre, année, identifiant IMDb (l'identifiant et le nom du
  fichier ne se voient que dans la fiche du film, jamais dans une liste) ;
- `consigne_a_verifier` : quoi regarder au projecteur pour un film « à vérifier » (tutoiement) ;
- `cause_echec`, `phrase_echec`, `gestes_du_film` : un échec d'analyse lisible, et les gestes dans l'ordre qui convient
  à sa cause ;
- `phrase_verdict_*`, `phrase_vus` : les phrases du verdict au projecteur et du compte des films vus.
Les raisons stockées en base ne changent pas : tout ceci est calculé à la lecture.
"""
from __future__ import annotations

import json
import re

from . import regles
from .journal import date_courte

# ---------------------------------------------------------------- titre affiché

_IMDB = re.compile(r"\btt\d{5,}\b", re.I)
# « (tt123…) », « {imdb-tt123…} », « [imdbid-tt123…] » : l'identifiant et son contenant
_CONTENANT_IMDB = re.compile(r"\s*[\(\{\[]\s*(?:imdb(?:id)?\s*[-=:]?\s*)?tt\d{5,}\s*[\)\}\]]", re.I)
_ACCOLADES = re.compile(r"\s*\{[^{}]*\}")                                  # {tmdb-123}, {edition-…} : jamais affichés
_CROCHET_ID = re.compile(r"\s*\[\s*(?:imdb|tmdb|tvdb)(?:id)?\s*[-=:]?\s*(?:tt)?\d+\s*\]", re.I)
_ANNEE_FIN = re.compile(r"\s*\((\d{4})\)\s*$")


def titre_affiche(titre_dossier: str) -> dict:
    """« Le Film (2019) (tt1234567) » -> {"titre": "Le Film", "annee": 2019, "imdb": "tt1234567"}. Tolère l'absence de
    l'année ou de l'identifiant, et les écritures « {imdb-tt…} » et « [tt…] ». Une parenthèse qui n'est pas l'année
    (« (Director's Cut) ») reste dans le titre."""
    texte = str(titre_dossier or "").strip()
    trouve = _IMDB.search(texte)
    imdb = trouve.group(0).lower() if trouve else None
    texte = _CONTENANT_IMDB.sub("", texte)
    texte = _ACCOLADES.sub("", texte)
    texte = _CROCHET_ID.sub("", texte)
    texte = _IMDB.sub("", texte).strip()                                  # identifiant resté sans contenant
    annee = None
    m = _ANNEE_FIN.search(texte)
    if m and 1888 <= int(m.group(1)) <= 2200:
        annee = int(m.group(1))
        texte = texte[:m.start()]
    texte = " ".join(texte.split()) or str(titre_dossier or "").strip()
    return {"titre": texte, "annee": annee, "imdb": imdb}


def libelle_titre(titre_dossier: str) -> str:
    """« Le Film (2019) » ; « Le Film » si l'année manque. C'est ce que montrent toutes les listes."""
    t = titre_affiche(titre_dossier)
    return f"{t['titre']} ({t['annee']})" if t["annee"] else t["titre"]


# ---------------------------------------------------------------- zones L5 lisibles

def zones_l5_resume(plages_l5) -> list[dict]:
    """Les presets de zone utile en pixels : [{haut, bas, gauche, droite, images, libelle}] ; vide si le film n'a pas été
    lu jusqu'aux zones. `plages_l5` : l'export (dict) ou son JSON."""
    if isinstance(plages_l5, str):
        try:
            plages_l5 = json.loads(plages_l5) if plages_l5 else None
        except ValueError:
            plages_l5 = None
    zones = []
    for p in regles.resumer_plages(plages_l5 if isinstance(plages_l5, dict) else None):
        texte = f"Haut {p['haut']} px, bas {p['bas']} px"
        if p["gauche"] or p["droite"]:
            texte += f", gauche {p['gauche']} px, droite {p['droite']} px"
        zones.append({"haut": p["haut"], "bas": p["bas"], "gauche": p["gauche"], "droite": p["droite"],
                      "images": p["images"], "libelle": texte})
    return zones


# ---------------------------------------------------------------- consigne « à vérifier »

CONSIGNE_BASE = ("Lance le film au Valerion en Dolby Vision et regarde s'il y a une bande noire ou grise en haut ou en bas, "
                 "ou une image décalée ; compare en HDR10.")


def _liste(valeur) -> list:
    if isinstance(valeur, str):
        try:
            valeur = json.loads(valeur or "[]")
        except ValueError:
            return []
    return [str(x) for x in valeur] if isinstance(valeur, (list, tuple)) else []


def _champ(film, cle):
    try:
        return film[cle]
    except (KeyError, IndexError):
        return None


def cause_a_verifier(film) -> str:
    """Pourquoi ce film est « à vérifier », en une phrase ; vide si aucune cause connue."""
    raisons = " ".join(_liste(_champ(film, "raisons")))
    profil, compat = _champ(film, "profil"), _champ(film, "compat")
    if profil == 8 and compat is not None and compat != 1:
        return f"Profil Dolby Vision 8.{compat} : l'appli ne mesure que le 8.1."
    if "Mesure des bandes impossible" in raisons:
        return "La mesure des bandes n'a pas pu trancher."
    if "ffprobe n'a pas pu lire" in raisons:
        return "Le profil Dolby Vision de ce fichier est inconnu : ffprobe n'a pas pu le lire."
    if "Plein cadre" in raisons:
        return "La zone utile est symétrique et non nulle : l'appli ne peut pas dire seule si la bande se voit."
    return ""


def consigne_a_verifier(film) -> str:
    """Ce qu'il faut regarder au projecteur, puis la cause en une phrase (si on la connaît)."""
    cause = cause_a_verifier(film)
    return f"{CONSIGNE_BASE} {cause}" if cause else CONSIGNE_BASE


# ---------------------------------------------------------------- échec d'analyse

_DELAI = re.compile(r"n'a pas fini en (\d+) min", re.I)
_DELAI_DOVI = re.compile(r"^\s*dovi_tool n'a pas fini en \d+ min", re.I)
_ILLISIBLE = ("fichier illisible ou mal formé", "invalid", "ebml header", "moov atom", "end of file",
              "could not find codec", "ne reconnaît pas le fichier", "aucune piste vidéo")
_OUTIL_NON_LU = re.compile(r"\b(ffprobe|mkvmerge)\b[^.]*\ba échoué", re.I)
_PREFIXE_CLASSE = re.compile(r"^(?:ErreurOutil|FichierIllisible|PasDeRpu|OSError|RuntimeError|ValueError)\s*:\s*")
_ENVELOPPE = re.compile(r"^Fichier illisible ou mal formé : à retélécharger\.\s*\((?P<outil>[\w.-]+)\s*:\s*(?P<fin>.*)\)\s*$", re.S)


def cause_echec(raison: str) -> str:
    """« delai » (l'outil n'a pas fini à temps), « illisible » (le fichier est abîmé ou que ffprobe/mkvmerge ne lisent pas),
    sinon « autre »."""
    texte = _PREFIXE_CLASSE.sub("", str(raison or "").strip())
    if _DELAI_DOVI.search(texte):                 # « plus de temps » ne sert que si c'est la lecture complète qui a coupé
        return "delai"
    bas = texte.lower()
    if any(m in bas for m in _ILLISIBLE) or _OUTIL_NON_LU.search(texte):
        return "illisible"
    return "autre"


def _phrase(texte: str) -> str:
    texte = " ".join(texte.split())
    if not texte:
        return "L'analyse a échoué sans dire pourquoi."
    texte = texte[0].upper() + texte[1:]
    return texte if texte.endswith((".", "!", "?")) else texte + "."


def phrase_echec(raison: str) -> dict:
    """La raison d'un échec d'analyse en phrase lisible : {"phrase", "detail"}. `detail` garde le texte brut, tel qu'en
    base (l'écran le montre replié). « ErreurOutil: » est retiré ; les cas connus sont traduits."""
    brut = str(raison or "").strip()
    texte = _PREFIXE_CLASSE.sub("", brut)
    cause = cause_echec(texte)
    m = _ENVELOPPE.match(texte)
    delai = _DELAI.search(texte)
    outil = m.group("outil") if m else None
    fin = m.group("fin") if m else texte
    if delai:
        nom = re.match(r"\s*([\w.-]+)", texte)
        quoi = nom.group(1) if nom else "L'outil"
        phrase = f"{quoi} n'a pas fini de lire le film en {delai.group(1)} min : l'analyse a été arrêtée."
    elif cause == "illisible":
        if outil == "dovi_tool" or (outil is None and texte.lower().startswith("dovi_tool")):
            phrase = "dovi_tool n'a pas pu lire le flux vidéo (fichier probablement abîmé)."
        elif outil:
            phrase = f"{outil} n'arrive pas à lire le fichier (probablement abîmé)."
        elif "ne reconnaît pas le fichier" in texte:
            phrase = "mkvmerge ne reconnaît pas ce fichier (probablement abîmé)."
        elif "aucune piste vidéo" in texte.lower():
            phrase = "Aucune piste vidéo n'a pu être lue dans ce fichier (probablement abîmé)."
        else:
            nom = re.match(r"\s*(ffprobe|mkvmerge|dovi_tool|ffmpeg)\b", texte, re.I)
            phrase = (f"{nom.group(1)} n'arrive pas à lire le fichier (probablement abîmé)." if nom
                      else "Le fichier est illisible ou mal formé (probablement abîmé).")
    elif re.search(r"est introuvable dans l'image", texte):
        nom = re.match(r"\s*([\w.-]+)", texte)
        phrase = f"L'outil {nom.group(1) if nom else ''} manque dans l'image de l'appli.".replace("  ", " ")
    else:
        m2 = re.match(r"\s*([\w.-]+) a échoué \(code (\d+)\)", texte)
        phrase = f"{m2.group(1)} a échoué (code {m2.group(2)})." if m2 else _phrase(fin if m else texte)
    return {"phrase": phrase, "detail": brut}


# ---------------------------------------------------------------- gestes

NOM_GESTES = {
    "relancer": "Relancer l'analyse",
    "relancer_plus": "Relancer avec plus de temps",
    "retelecharger": "Retélécharger (Radarr)",
    "ignorer": "Ignorer",
    "ne_plus_ignorer": "Ne plus ignorer",
    "verdict_bon": "Bon",
    "verdict_bande": "Bande visible",
}
FAMILLE_GESTES = {
    "relancer": "relancer", "relancer_plus": "relancer", "retelecharger": "relancer",
    "ignorer": "neutre", "ne_plus_ignorer": "neutre", "verdict_bon": "valider", "verdict_bande": "neutre",
}
# Ordre selon la cause de l'échec : « Ignorer » toujours en dernier
ORDRE_ECHEC = {
    "delai": ("relancer_plus", "relancer", "retelecharger"),
    "illisible": ("retelecharger", "relancer"),
    "autre": ("relancer", "relancer_plus", "retelecharger"),
}
ETATS_IGNORABLES = ("echec", "a_verifier")


def _geste(ident: str) -> dict:
    # `ecrit` : le geste écrit chez un service extérieur (refusé en lecture seule) ; l'écran le désactive alors
    return {"id": ident, "nom": NOM_GESTES[ident], "famille": FAMILLE_GESTES[ident], "ecrit": ident == "retelecharger"}


def gestes_du_film(etat: str, raisons, verdict: str | None, ignore: bool) -> list[dict]:
    """Les gestes de la fiche, dans l'ordre qui convient. « À vérifier » : Bon, Bande visible (sauf si la bande est déjà
    notée), Ignorer. Échec d'analyse : selon la cause (voir ORDRE_ECHEC). Ignorer (ou « Ne plus ignorer ») toujours dernier."""
    ids: list[str] = []
    if etat == "a_verifier":
        ids = ["verdict_bon"] + ([] if verdict == "bande" else ["verdict_bande"])
    elif etat == "echec":
        premiere = (_liste(raisons) or [""])[0]
        ids = list(ORDRE_ECHEC[cause_echec(premiere)])
    if etat in ETATS_IGNORABLES:
        ids.append("ne_plus_ignorer" if ignore else "ignorer")
    return [_geste(i) for i in ids]


# ---------------------------------------------------------------- verdict et films vus

RACINE_BON = "Vérifié à l'image le"
PHRASE_BANDE_PROFIL = "Bande visible au projecteur : profil non 8.1, pas corrigeable par l'appli."
PHRASE_BANDE_INCONNUE = "Bande visible au projecteur : l'appli n'a pas su la mesurer ; à regarder à la main."
PREFIXES_VERDICT = (RACINE_BON, "Bande visible au projecteur")


def phrase_verdict_bon(jour: str) -> str:
    """`jour` : date ISO (AAAA-MM-JJ) ; la phrase la dit en date courte (« 20 déc. 2026 »)."""
    return f"{RACINE_BON} {date_courte(jour)} : pas de bande."


def phrase_bande(profil, compat) -> str:
    """Profil 8 qui n'est pas un 8.1 : la cause est connue ; sinon l'appli n'a pas su mesurer."""
    if profil == 8 and compat is not None and compat != 1:
        return PHRASE_BANDE_PROFIL
    return PHRASE_BANDE_INCONNUE


_DATE_NUM = re.compile(r"\ble (\d{2})/(\d{2})/(\d{4}) à (\d{2}:\d{2})")
_MOIS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")


def date_heure_courte(d) -> str:
    """« 20 déc. 2026 à 14:05 » (format commun de la maison)."""
    return f"{d.day} {_MOIS[d.month - 1]} {d.year} à {d:%H:%M}"


def moderniser_dates(raisons) -> list[str]:
    """Les anciennes raisons disent « le 20/12/2026 à 14:05 » : rendues « le 20 déc. 2026 à 14:05 » à l'affichage."""
    def un(m):
        jour, mois, annee, heure = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
        return f"le {jour} {_MOIS[mois - 1]} {annee} à {heure}" if 1 <= mois <= 12 else m.group(0)
    return [_DATE_NUM.sub(un, str(r)) for r in raisons]


def sans_verdict(raisons) -> list[str]:
    """Les raisons sans les phrases d'un verdict précédent (un nouveau verdict remplace l'ancien)."""
    return [r for r in _liste(raisons) if not r.startswith(PREFIXES_VERDICT)]


def phrase_vus(vus: int, objectif: int = 10) -> str:
    base = f"Films corrigés vérifiés au projecteur : {vus} sur {objectif}."
    if vus >= objectif:
        return base + " La correction en continu (palier 3) peut maintenant être essayée."
    return base + f" À {objectif}, la correction en continu (palier 3) pourra être essayée."
