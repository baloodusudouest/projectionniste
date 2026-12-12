"""Règles de décision de Projectionniste (palier 1) : pures, sans fichier ni outil, donc faciles à tester.

Entrée : ce que ffprobe et dovi_tool ont lu (dimensions, profil Dolby Vision, zones utiles L5).
Sortie : un état et ses raisons, en français. Dossier § 3 et avenant 0.2.0 § B.
"""
from __future__ import annotations

import re

# États d'un film (code stocké en base -> libellé affiché)
ETATS = {
    "en_attente": "En attente",
    "en_cours": "En cours",
    "correct": "DV correct",
    "a_corriger": "À corriger",
    "a_verifier": "À vérifier",
    "sans_dv": "Sans DV",
    "non_pris_en_charge": "Non pris en charge",
    "echec": "Échec d'analyse",
    "corrige": "Corrigé",
    "echec_correction": "Échec de correction",
}
ETATS_FINIS = ("correct", "a_corriger", "a_verifier", "sans_dv", "non_pris_en_charge", "echec", "corrige", "echec_correction")
# Ordre d'affichage de la Salle avec « Tous les états » : ce qui demande une action d'abord, puis le reste par titre
ORDRE_A_TRAITER = ("a_corriger", "echec_correction", "a_verifier", "echec")

# Version des règles de décision : quand elle change, les films dont l'état peut changer repartent en file
# (base.appliquer_version_regles). 1 = 0.1.x ; 2 = 0.2.0 (tolérance de 2 px, Sans DV d'abord, mesure des bandes).
VERSION_REGLES = 2

TOLERANCE_PX = 2                  # une zone utile ou un écart haut/bas de 2 px ou moins ne compte pas (invisible à l'image)
ECART_MESURE_PX = 16              # la zone utile dépasse la bande mesurée de plus de 16 px : bande grisée visible
MESURES_MINIMUM = 5               # en dessous, la mesure ne tranche pas
PART_HAUTEUR_MINIMUM = 0.5        # mesure écartée si l'image fait moins de la moitié de la hauteur (scène sombre)
PART_LARGEUR_MINIMUM = 0.9        # … ou moins de 90 % de la largeur

SEIZE_NEUF = 16 / 9
TOLERANCE_CADRE = 0.01            # 1 % de 16/9 : au-delà, le fichier est « recadré »


def est_recadre(largeur: int, hauteur: int) -> bool:
    """Fichier dont les bandes noires ont été retirées : rapport largeur/hauteur différent de 16:9 à 1 % près."""
    if not largeur or not hauteur:
        return False
    return abs(largeur / hauteur - SEIZE_NEUF) > TOLERANCE_CADRE * SEIZE_NEUF


def _entier(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def lire_presets(l5: dict | None) -> list[dict]:
    """Presets de zone utile d'un export `dovi_tool export -d level5=…` : [{id, left, right, top, bottom}]."""
    zone = (l5 or {}).get("active_area") or {}
    sortie = []
    for p in zone.get("presets") or []:
        if isinstance(p, dict):
            sortie.append({"id": _entier(p.get("id")), "left": _entier(p.get("left")), "right": _entier(p.get("right")),
                           "top": _entier(p.get("top")), "bottom": _entier(p.get("bottom"))})
    return sortie


def _bornes(plage) -> tuple[int, int] | None:
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", str(plage))
    if not m:
        return None
    debut = int(m.group(1))
    return debut, int(m.group(2)) if m.group(2) is not None else debut


def lire_plages(l5: dict | None) -> list[tuple[int, int, int]]:
    """Plages d'images de l'export : [(début, fin, id du preset)], dans l'ordre. Clé « 0-123 » ou « 5 »."""
    zone = (l5 or {}).get("active_area") or {}
    edits = zone.get("edits") or {}
    sortie = []
    if isinstance(edits, dict):
        for cle, ident in edits.items():
            b = _bornes(cle)
            if b is not None:
                sortie.append((b[0], b[1], _entier(ident)))
    return sorted(sortie)


def compter_images(l5: dict | None) -> int | None:
    """Nombre d'images d'après les plages d'edits : la dernière borne + 1 ; None si l'export n'en donne aucune."""
    plages = lire_plages(l5)
    return max(fin for _, fin, _ in plages) + 1 if plages else None


def resumer_plages(l5: dict | None) -> list[dict]:
    """Une ligne par preset : valeurs L5 et nombre d'images concernées (pour l'affichage « haut/bas »)."""
    presets = {p["id"]: p for p in lire_presets(l5)}
    images: dict[int, int] = {}
    for debut, fin, ident in lire_plages(l5):
        images[ident] = images.get(ident, 0) + (fin - debut + 1)
    resume = []
    for ident, p in sorted(presets.items()):
        resume.append({"id": ident, "haut": p["top"], "bas": p["bottom"], "gauche": p["left"], "droite": p["right"],
                       "images": images.get(ident)})
    return resume


def libelle_plage(p: dict) -> str:
    """« 37/37 » (haut/bas), avec « g/d 0/8 » ajouté seulement si gauche ou droite sont non nulles."""
    texte = f"{p['haut']}/{p['bas']}"
    if p.get("gauche") or p.get("droite"):
        texte += f" (g/d {p.get('gauche', 0)}/{p.get('droite', 0)})"
    return texte


def _significatif(v: int) -> bool:
    return v > TOLERANCE_PX


def decider(largeur: int, hauteur: int, presets: list[dict]) -> tuple[str, list[str]]:
    """Décision pour un film HEVC Dolby Vision 8.1 dont on a lu les zones utiles. Rend (état, raisons).
    Tolérance de 2 px (avenant § B.1) : 276/277, 0/1 ou 1/1 ne sont ni une zone utile ni une asymétrie."""
    recadre = est_recadre(largeur, hauteur)
    valeurs = [(p["top"], p["bottom"], p["left"], p["right"]) for p in presets]
    non_nul = any(any(_significatif(x) for x in v) for v in valeurs)
    asymetrique = any(abs(t - b) > TOLERANCE_PX or abs(g - d) > TOLERANCE_PX for t, b, g, d in valeurs)
    haut_max = max([max(t, b) for t, b, _, _ in valeurs] or [0])
    lateral_max = max([max(g, d) for _, _, g, d in valeurs] or [0])
    taille = f"{largeur}×{hauteur}"
    raisons: list[str] = []
    if recadre and non_nul:
        raisons.append(f"Recadré ({taille}) alors que la zone utile L5 n'est pas à zéro "
                       f"(jusqu'à {haut_max} px en haut ou en bas, {lateral_max} px sur les côtés) : "
                       "le projecteur assombrit une bande qui n'existe pas dans l'image.")
    if asymetrique:
        raisons.append("Zone utile L5 asymétrique (haut différent de bas, ou gauche de droite) sur au moins une plage : "
                       "la bande grisée n'est pas la même en haut et en bas.")
    if raisons:
        return "a_corriger", raisons
    if non_nul:
        return "a_verifier", [f"Plein cadre ({taille}) avec une zone utile L5 symétrique non nulle "
                              f"(jusqu'à {haut_max} px en haut et en bas) : à vérifier à l'image, "
                              "la mesure des bandes n'est pas faite dans cette version."]
    if any(any(v) for v in valeurs):
        return "correct", [f"Zone utile L5 de {TOLERANCE_PX} px au plus : invisible à l'image."]
    return "correct", ["Zone utile L5 entièrement à zéro."]


# ---------------------------------------------------------------- mesure des bandes (avenant § B.7)

def preset_a_l_image(l5: dict | None, image: int) -> dict | None:
    """Preset de zone utile en vigueur à l'image donnée (plage qui la contient, sinon la plus proche avant)."""
    presets = {p["id"]: p for p in lire_presets(l5)}
    choisi = None
    for debut, fin, ident in lire_plages(l5):
        if debut <= image <= fin:
            return presets.get(ident)
        if debut <= image:
            choisi = presets.get(ident)
    if choisi is None:
        plages = lire_plages(l5)
        if plages:
            choisi = presets.get(plages[0][2])
        elif len(presets) == 1:
            choisi = next(iter(presets.values()))
    return choisi


def mesure_credible(m: dict, largeur: int, hauteur: int) -> bool:
    """Une mesure de scène sombre (image ridiculement petite) est écartée."""
    return (m.get("image_haut", 0) >= PART_HAUTEUR_MINIMUM * hauteur and m.get("image_larg", 0) >= PART_LARGEUR_MINIMUM * largeur)


def _horodatage(t: float) -> str:
    t = int(t)
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


def decider_avec_mesure(etat: str, raisons: list[str], largeur: int, hauteur: int, l5: dict | None,
                        mesures: list[dict]) -> tuple[str, list[str]]:
    """Tranche « à corriger » / « à vérifier » des règles avec les bandes réellement mesurées.
    `mesures` : [{t (s), image (index), haut, bas, image_larg, image_haut}].
    - la zone utile en vigueur dépasse la bande mesurée de plus de 16 px à un instant : à corriger ;
    - sinon, avec au moins 5 mesures retenues : DV correct ;
    - sinon l'état des règles reste, avec la raison « mesure impossible »."""
    retenues = [m for m in mesures if mesure_credible(m, largeur, hauteur)]
    if len(retenues) < MESURES_MINIMUM:
        return etat, [*raisons, f"Mesure des bandes impossible ({len(retenues)} mesure(s) utilisable(s) sur {len(mesures)}) : "
                                "l'état des règles est gardé."]
    pires: list[tuple[int, dict, dict]] = []
    for m in retenues:
        p = preset_a_l_image(l5, int(m.get("image", 0))) or {"top": 0, "bottom": 0}
        ecart = max(p["top"] - m["haut"], p["bottom"] - m["bas"])
        if ecart > ECART_MESURE_PX:
            pires.append((ecart, m, p))
    if pires:
        ecart, m, p = max(pires, key=lambda x: x[0])
        garde = raisons if etat == "a_corriger" else []
        return "a_corriger", [*garde, f"Bandes mesurées : à {_horodatage(m['t'])}, l'image occupe {ecart} px de la bande que la zone utile "
                              f"assombrit (zone utile {p['top']}/{p['bottom']}, bandes mesurées {m['haut']}/{m['bas']}) ; "
                              f"{len(pires)} instant(s) sur {len(retenues)} dans ce cas."]
    return "correct", [f"Bandes mesurées conformes à la zone utile ({len(retenues)} instants sur {len(mesures)}, "
                       f"écart de {ECART_MESURE_PX} px au plus)."]
