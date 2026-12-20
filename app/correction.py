"""Palier 2 : correction d'un film « à corriger », lancée à la main, un film à la fois (avenant 0.2.0 § C et
arbitrages d'Ultron du 12/12/2026).

Seul module qui écrit dans FILMS_ROOT, et seulement à trois endroits :
- le dossier de travail caché `<FILMS_ROOT>/.projectionniste/c-<n°>/` (même volume que les films : le volume Docker ne
  se remplit jamais ; le parcours ignore les dossiers cachés) ;
- la corbeille `<FILMS_ROOT>/#recycle/<chemin relatif>` : un LIEN DUR vers l'original (os.link, jamais de copie) ;
- le chemin du film : `os.replace` du fichier corrigé, atomique. Il n'y a jamais d'instant sans fichier au chemin du film.

Ordre : contrôles de départ → extraction (vidéo, horodatages) → RPU à zone utile nulle → réinjection sans AUD →
remultiplexage avec les horodatages d'origine → contrôles (mkvmerge -J, framemd5 sans NAL 35/62, RPU relue identique,
L5 à zéro, résumé DV identique hors L5, nombre de RPU = nombre d'images) → signature et Plex revérifiés → lien de
l'original dans #recycle → intention notée en base → os.replace → fsync → date du lien mise au jour de la correction
(vidage de la corbeille par ancienneté) → Plex actualisé.

Une étape qui échoue efface le dossier de travail et laisse l'original intact. Au démarrage, `reprendre` termine ou
annule une correction interrompue, puis purge le dossier de travail.
"""
from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import shutil
import stat
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from . import maison
from .fiche import date_heure_courte, libelle_titre
from .outils import DELAI_OUTIL_S, ErreurOutil, delai_selon_taille, lancer

journal = logging.getLogger("projectionniste")

DOSSIER_TRAVAIL_FILMS = ".projectionniste"
CORBEILLE = "#recycle"
FACTEUR_PLACE = 2.2                       # pic : vidéo extraite + vidéo corrigée, puis vidéo corrigée + film corrigé
PLANCHER_OCTETS = 10 * 1024 ** 3          # jamais en dessous de 10 Go libres sur le volume des films
ECART_DUREE_MS = 50
EDITION_L5 = {"active_area": {"crop": True}}   # seule clé : remet la zone utile (L5) de chaque image à zéro
FILTRE_IMAGES = "filter_units=remove_types=35|62"   # AUD et RPU retirés : on compare les images et les SEI
PROPRIETES_PISTE = ("language", "language_ietf", "track_name", "default_track", "forced_track", "enabled_track",
                    "flag_hearing_impaired", "flag_visual_impaired", "flag_original", "flag_commentary",
                    "pixel_dimensions", "display_dimensions", "audio_channels", "audio_sampling_frequency",
                    "audio_bits_per_sample")
COULEURS = ("color_matrix_coefficients:colour-matrix-coefficients", "color_primaries:colour-primaries",
            "color_range:colour-range", "color_transfer_characteristics:colour-transfer-characteristics",
            "max_content_light:max-content-light", "max_frame_light:max-frame-light", "max_luminance:max-luminance",
            "min_luminance:min-luminance", "chromaticity_coordinates:chromaticity-coordinates",
            "white_color_coordinates:white-colour-coordinates", "chroma_siting:chroma-siting")


class EchecCorrection(Exception):
    """Une étape a échoué : rien n'a été remplacé. Message court, sans chemin."""


class Avertissement(EchecCorrection):
    """mkvmerge a émis un avertissement (code 1) : rien n'est remplacé, le film passe « à vérifier »."""


# ================================================================ chemins et place

def travail_racine(films_root: Path) -> Path:
    return Path(films_root) / DOSSIER_TRAVAIL_FILMS


def corbeille(films_root: Path) -> Path:
    return Path(films_root) / CORBEILLE


def corbeille_utilisable(films_root: Path) -> bool:
    """La corbeille du dossier partagé existe ET accepte l'écriture (DSM peut la poser réservée aux administrateurs).
    Jamais créée par l'appli : son absence veut dire « corbeille désactivée »."""
    c = corbeille(films_root)
    if not c.is_dir() or c.is_symlink():
        return False
    essai = c / f".projectionniste-essai-{os.getpid()}-{time.monotonic_ns()}"
    try:
        essai.mkdir()
        essai.rmdir()
        return True
    except OSError:
        return False


def chemin_sur(films_root: Path, chemin: str | Path) -> Path:
    """Le film est un fichier ordinaire (pas un lien), sous FILMS_ROOT une fois les liens résolus, hors des dossiers
    cachés et de la corbeille. Sinon EchecCorrection (constat 11 d'Ultron)."""
    racine = Path(os.path.realpath(films_root))
    p = Path(chemin)
    try:
        st = os.lstat(p)
    except OSError:
        raise EchecCorrection("Le fichier du film est introuvable.") from None
    if not stat.S_ISREG(st.st_mode):
        raise EchecCorrection("Le film n'est pas un fichier ordinaire (lien symbolique ?) : refusé.")
    reel = Path(os.path.realpath(p))
    if reel != Path(os.path.abspath(p)) or racine not in reel.parents:
        raise EchecCorrection("Le film n'est pas sous le dossier des films une fois les liens résolus : refusé.")
    relatif = reel.relative_to(racine)
    if any(part.startswith(".") or part == CORBEILLE for part in relatif.parts[:-1]):
        raise EchecCorrection("Le film est dans un dossier caché ou dans la corbeille : refusé.")
    return reel


def place_libre(dossier: Path) -> int:
    return shutil.disk_usage(dossier).free


def place_suffisante(films_root: Path, taille: int) -> tuple[bool, int, int]:
    """(assez ?, libre, nécessaire) sur le volume des films."""
    libre = place_libre(films_root)
    besoin = int(taille * FACTEUR_PLACE) + PLANCHER_OCTETS
    return libre >= besoin, libre, besoin


def _verifier_plancher(dossier: Path, encore: int) -> None:
    if place_libre(dossier) < encore + PLANCHER_OCTETS:
        raise EchecCorrection("Place insuffisante sur le volume des films pour continuer : arrêté avant de la remplir.")


def _fsync(chemin: Path) -> None:
    fd = os.open(chemin, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def nom_dans_corbeille(films_root: Path, film: Path) -> Path:
    """`#recycle/<chemin relatif>` ; si le nom existe déjà (version précédente supprimée par Radarr), suffixe daté."""
    relatif = film.relative_to(Path(os.path.realpath(films_root)))
    cible = corbeille(films_root) / relatif
    if not os.path.lexists(cible):
        return cible
    horodatage = datetime.now().strftime("%Y-%m-%d %H%M%S")
    for n in range(100):
        suffixe = f" (projectionniste {horodatage}{'' if n == 0 else f' {n}'})"
        autre = cible.with_name(cible.stem + suffixe + cible.suffix)
        if not os.path.lexists(autre):
            return autre
    raise EchecCorrection("Impossible de trouver un nom libre dans la corbeille.")


# ================================================================ outils

def _masques(film: Path, travail: Path) -> dict[str, str]:
    return {str(film): "le film", str(travail): "le dossier de travail"}


def _mkvmerge_json(fichier: Path, masques: dict) -> dict:
    sortie = lancer(["mkvmerge", "-J", str(fichier)], masques=masques, delai=300, codes_ok=(0, 1))
    try:
        return json.loads(sortie)
    except ValueError:
        raise EchecCorrection("mkvmerge -J a rendu une réponse illisible.") from None


def _normaliser(info: dict) -> dict:
    """Ce qui doit être identique entre l'original et la sortie (uid, statistiques, données privées exclus)."""
    pistes = []
    for t in info.get("tracks") or []:
        prop = t.get("properties") or {}
        pistes.append({"type": t.get("type"), "codec": t.get("codec"),
                       **{k: prop.get(k) for k in PROPRIETES_PISTE if k in prop}})
    pistes.sort(key=lambda p: ({"video": 0, "audio": 1, "subtitles": 2}.get(p["type"], 3)))
    chapitres = sum(int(c.get("num_entries") or 0) for c in info.get("chapters") or [])
    pieces = sorted((a.get("file_name"), a.get("size")) for a in info.get("attachments") or [])
    return {"pistes": pistes, "chapitres": chapitres, "pieces_jointes": pieces}


def _duree_ns(info: dict) -> int:
    return int(((info.get("container") or {}).get("properties") or {}).get("duration") or 0)


TOLERANCE_PTS_MS = 5   # son et sous-titres : mkvmerge réarrondit leurs horodatages au remultiplexage (TrueHD, AAC, DTS :
                        # 0 à 2 ms constatés, sans dérive ; 5 ms = 1/8 d'image à 24 i/s, imperceptible). Contenu et ordre
                        # des paquets restent comparés à l'identique. Image : exacte.
TYPES = {"video": "image", "audio": "son", "subtitle": "sous-titres"}


def _framemd5(fichier: Path, sortie: Path, masques: dict, delai: float) -> dict:
    """Empreinte de chaque paquet, piste par piste : {"types": {piste: type}, "tb": {piste: (num, den)},
    "paquets": {piste: [(pts, taille, empreinte), …]}}. L'entrelacement des pistes n'est pas gardé : il change au
    remultiplexage sans que l'image ou le son change ; dts et durée de paquet aussi."""
    lancer(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(fichier), "-map", "0:V",
            "-map", "0:a?", "-map", "0:s?", "-c", "copy", "-bsf:v", FILTRE_IMAGES, "-f", "framemd5", str(sortie)],
           masques=masques, delai=delai)
    types: dict[str, str] = {}
    tb: dict[str, tuple[int, int]] = {}
    paquets: dict[str, list[tuple[int, int, str]]] = {}
    for ligne in sortie.read_text(encoding="utf-8", errors="replace").splitlines():
        brut = ligne.strip()
        if not brut:
            continue
        if brut.startswith("#"):
            cle, _, val = brut[1:].partition(":")
            mots = cle.split()
            if len(mots) == 2 and mots[0] in ("media_type", "tb"):
                if mots[0] == "media_type":
                    types[mots[1]] = val.strip()
                else:
                    try:
                        num, den = (int(x) for x in val.strip().split("/"))
                        tb[mots[1]] = (num, den)
                    except ValueError:
                        pass
            continue
        champs = [c.strip() for c in brut.split(",")]
        if len(champs) < 6:
            continue
        try:
            paquets.setdefault(champs[0], []).append((int(champs[2]), int(champs[4]), champs[5]))
        except ValueError:
            paquets.setdefault(champs[0], []).append((0, -1, brut))
    return {"types": types, "tb": tb, "paquets": paquets}


def _comparer_empreintes(origine: dict, sortie: dict) -> str | None:
    """None si chaque piste a les mêmes paquets, dans le même ordre, de même taille et de même empreinte, aux mêmes
    horodatages (image exacte ; son et sous-titres à TOLERANCE_PTS_MS près). Sinon la différence, en clair : le premier
    paquet au contenu différent, ou l'écart d'horodatage le plus grand de la piste (pour savoir de combien on est loin)."""
    if sorted(origine["paquets"]) != sorted(sortie["paquets"]):
        return f"{len(origine['paquets'])} pistes lues dans l'original, {len(sortie['paquets'])} dans la sortie"
    for piste in sorted(origine["paquets"], key=lambda x: int(x) if x.isdigit() else 999):
        genre = origine["types"].get(piste, "")
        nom = f"piste {piste} ({TYPES.get(genre, genre or 'inconnue')})"
        if sortie["types"].get(piste) != origine["types"].get(piste):
            return f"{nom} : type différent dans la sortie"
        a, b = origine["paquets"][piste], sortie["paquets"][piste]
        if len(a) != len(b):
            return f"{nom} : {len(a)} paquets dans l'original, {len(b)} dans la sortie"
        num, den = origine["tb"].get(piste, (1, 1000))
        tolerance = 0 if genre == "video" else max(1, round(TOLERANCE_PTS_MS * den / (1000 * num)))
        pire, pire_n = 0, 0
        for n, (x, y) in enumerate(zip(a, b), start=1):
            if x[1:] != y[1:]:
                return f"{nom} : paquet {n} au contenu différent"
            if abs(x[0] - y[0]) > pire:
                pire, pire_n = abs(x[0] - y[0]), n
        if pire > tolerance:
            ecart_ms = pire * num * 1000 / den
            return f"{nom} : décalée jusqu'à {ecart_ms:g} ms (paquet {pire_n}), tolérance {0 if genre == 'video' else TOLERANCE_PTS_MS} ms"
    return None


def _resume_dv(rpu: Path, masques: dict) -> tuple[list[str], int | None]:
    """Résumé de dovi_tool info -s sans les lignes de zone utile (L5) ; et le nombre d'images."""
    texte = lancer(["dovi_tool", "info", "-i", str(rpu), "-s"], masques=masques, delai=600)
    lignes, images = [], None
    for ligne in texte.splitlines():
        brut = ligne.strip()
        if not brut or "L5" in brut or "active area" in brut.lower():
            continue
        if brut.startswith("Frames:"):
            try:
                images = int(brut.split(":", 1)[1].split()[0])
            except (ValueError, IndexError):
                images = None
        lignes.append(brut)
    return lignes, images


def _l5_nul(rpu: Path, travail: Path, masques: dict) -> bool:
    export = travail / "l5-controle.json"
    lancer(["dovi_tool", "export", "-i", str(rpu), "-d", f"level5={export}"], masques=masques, delai=600)
    try:
        donnees = json.loads(export.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    presets = ((donnees or {}).get("active_area") or {}).get("presets") or []
    return all(not any(int(p.get(k) or 0) for k in ("left", "right", "top", "bottom")) for p in presets)


def _options_video(prop: dict) -> list[str]:
    opts = ["--language", f"0:{prop.get('language_ietf') or prop.get('language') or 'und'}"]
    if prop.get("track_name"):
        opts += ["--track-name", f"0:{prop['track_name']}"]
    opts += ["--default-track-flag", f"0:{'yes' if prop.get('default_track', True) else 'no'}"]
    if prop.get("default_duration"):
        opts += ["--default-duration", f"0:{int(prop['default_duration'])}ns"]
    if prop.get("forced_track"):
        opts += ["--forced-display-flag", "0:yes"]
    if prop.get("display_dimensions") and prop.get("display_dimensions") != prop.get("pixel_dimensions"):
        opts += ["--display-dimensions", f"0:{prop['display_dimensions']}"]
    for paire in COULEURS:
        cle, opt = paire.split(":")
        val = prop.get(cle)
        if val in (None, ""):
            continue
        if cle.endswith("luminance"):
            val = f"{float(val):.4f}"
        opts += [f"--{opt}", f"0:{val}"]
    return opts


# ================================================================ la correction

def corriger(film_row, films_root: Path, base, plex, cid: int, etape=lambda nom: None) -> dict:
    """Corrige un film. Rend {ok, etat, raisons, duree_s, corbeille, plex}. Ne lève jamais pour une étape ratée :
    l'échec est rendu (ok False) et l'original n'a pas bougé. `etape(nom)` informe l'écran de l'avancement."""
    debut = time.monotonic()
    films_root = Path(films_root)
    travail = travail_racine(films_root) / f"c-{cid}"
    film = Path(film_row["chemin"])
    masques = _masques(film, travail)
    remplace = False

    def noter(nom: str) -> None:
        etape(nom)
        base.noter_correction(cid, etape=nom)

    try:
        # ---------------------------------------------------------- 1. départ
        noter("contrôles de départ")
        film = chemin_sur(films_root, film)
        masques = _masques(film, travail)
        st0 = os.stat(film)
        if st0.st_size != film_row["taille"] or st0.st_mtime_ns != film_row["mtime_ns"]:
            raise EchecCorrection("Le fichier a changé depuis l'analyse : relancer le parcours d'abord.")
        if not corbeille_utilisable(films_root):
            raise EchecCorrection("La corbeille #recycle du dossier des films est absente ou fermée en écriture.")
        if os.stat(corbeille(films_root)).st_dev != st0.st_dev:
            raise EchecCorrection("La corbeille n'est pas sur le même volume que le film.")
        assez, libre, besoin = place_suffisante(films_root, st0.st_size)
        if not assez:
            raise EchecCorrection(f"Place insuffisante : {libre // 1024 ** 3} Go libres, {besoin // 1024 ** 3} Go nécessaires.")
        travail.mkdir(parents=True, exist_ok=False)
        if os.stat(travail).st_dev != st0.st_dev:
            raise EchecCorrection("Le dossier de travail n'est pas sur le même volume que le film.")
        base.noter_correction(cid, ino_origine=st0.st_ino)
        delai = min(DELAI_OUTIL_S, delai_selon_taille(st0.st_size))

        info = _mkvmerge_json(film, masques)
        videos = [t for t in info.get("tracks") or [] if t.get("type") == "video"]
        if len(videos) != 1:
            raise EchecCorrection(f"{len(videos)} pistes vidéo dans le film : une seule est prise en charge.")
        vid = videos[0]["id"]
        prop = videos[0].get("properties") or {}

        # ---------------------------------------------------------- 2. extraction
        noter("extraction de la vidéo")
        video, horodatages = travail / "video.hevc", travail / "horodatages.txt"
        lancer(["mkvextract", str(film), "tracks", f"{vid}:{video}"], masques=masques, delai=delai, codes_ok=(0, 1))
        lancer(["mkvextract", str(film), "timestamps_v2", f"{vid}:{horodatages}"], masques=masques, delai=delai,
               codes_ok=(0, 1))

        # ---------------------------------------------------------- 3. RPU à zone utile nulle, réinjection
        noter("zone utile à zéro")
        _verifier_plancher(travail, st0.st_size)
        rpu, rpu_c, edition = travail / "rpu.bin", travail / "rpu-corrigee.bin", travail / "edition.json"
        lancer(["dovi_tool", "extract-rpu", "-i", str(video), "-o", str(rpu)], masques=masques, delai=delai)
        edition.write_text(json.dumps(EDITION_L5), encoding="utf-8")
        lancer(["dovi_tool", "editor", "-i", str(rpu), "-j", str(edition), "-o", str(rpu_c)], masques=masques, delai=600)
        resume_origine, images_rpu = _resume_dv(rpu, masques)
        noter("réinjection")
        corrige = travail / "corrige.hevc"
        lancer(["dovi_tool", "inject-rpu", "--no-add-aud", "-i", str(video), "--rpu-in", str(rpu_c), "-o", str(corrige)],
               masques=masques, delai=delai)
        video.unlink()

        # ---------------------------------------------------------- 4. remultiplexage
        noter("remultiplexage")
        _verifier_plancher(travail, st0.st_size)
        sortie = travail / "sortie.mkv"
        commande = ["mkvmerge", "-o", str(sortie), *_options_video(prop), "--timestamps", f"0:{horodatages}", str(corrige),
                    "-D", str(film)]
        try:
            lancer(commande, masques=masques, delai=delai)
        except ErreurOutil as exc:
            if "code 1)" in str(exc):
                raise Avertissement("mkvmerge a émis un avertissement : film à vérifier à la main, rien n'a été remplacé.") from None
            raise
        corrige.unlink()

        # ---------------------------------------------------------- 5. contrôles
        noter("contrôles de la sortie")
        info_s = _mkvmerge_json(sortie, masques)
        if _normaliser(info_s) != _normaliser(info):
            raise EchecCorrection("Contrôle rouge : pistes, chapitres ou pièces jointes différents de l'original.")
        if abs(_duree_ns(info_s) - _duree_ns(info)) > ECART_DUREE_MS * 1_000_000:
            raise EchecCorrection("Contrôle rouge : durée différente de l'original.")
        rpu_s = travail / "rpu-sortie.bin"
        lancer(["dovi_tool", "extract-rpu", "-i", str(sortie), "-o", str(rpu_s)], masques=masques, delai=delai)
        if rpu_s.read_bytes() != rpu_c.read_bytes():
            raise EchecCorrection("Contrôle rouge : la RPU relue dans la sortie diffère de la RPU corrigée.")
        if not _l5_nul(rpu_s, travail, masques):
            raise EchecCorrection("Contrôle rouge : la zone utile relue n'est pas à zéro.")
        resume_sortie, images_sortie = _resume_dv(rpu_s, masques)
        if resume_sortie != resume_origine or images_sortie != images_rpu:
            raise EchecCorrection("Contrôle rouge : métadonnées Dolby Vision différentes en dehors de la zone utile.")
        noter("empreintes des images")
        empreintes = _framemd5(film, travail / "origine.framemd5", masques, delai)
        ecart = _comparer_empreintes(empreintes, _framemd5(sortie, travail / "sortie.framemd5", masques, delai))
        if ecart:
            journal.warning("Correction %s : empreintes différentes, %s.", cid, ecart)
            raise EchecCorrection(f"Contrôle rouge : les images ou le son diffèrent de l'original ({ecart}).")
        nb_images = len(empreintes["paquets"].get("0", []))
        if images_rpu is None or images_rpu != nb_images:
            raise EchecCorrection(f"{images_rpu} métadonnées Dolby Vision pour {nb_images} images : refusé.")

        # ---------------------------------------------------------- 6. remplacement
        noter("remplacement")
        st1 = os.stat(film)
        if (st1.st_ino, st1.st_size, st1.st_mtime_ns) != (st0.st_ino, st0.st_size, st0.st_mtime_ns):
            raise EchecCorrection("Le film a changé pendant la correction (Radarr ?) : remplacement annulé.")
        if plex.en_lecture(film):
            raise EchecCorrection("Le film est en cours de lecture dans Plex : remplacement annulé.")
        try:
            os.chown(sortie, st0.st_uid, st0.st_gid)
        except OSError:
            pass                                     # compte sans ce droit : le propriétaire reste celui du conteneur
        os.chmod(sortie, stat.S_IMODE(st0.st_mode))  # mêmes droits que l'original (choix du 12/12/2026)
        _fsync(sortie)
        dest = nom_dans_corbeille(films_root, film)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.link(film, dest)                          # l'original reste à l'abri : même inode, aucune copie
        _fsync(dest.parent)
        ino_sortie = os.stat(sortie).st_ino
        base.noter_correction(cid, etat="remplacement", part=str(sortie), corbeille=str(dest), ino_sortie=ino_sortie)
        os.replace(sortie, film)                     # atomique : jamais d'instant sans fichier au chemin du film
        remplace = True
        _fsync(film.parent)
        maintenant_s = time.time()
        try:
            os.utime(dest, (maintenant_s, maintenant_s))  # la corbeille compte l'ancienneté à partir de la correction
        except OSError:
            pass

        # ---------------------------------------------------------- 7. après
        noter("actualisation de Plex")
        try:
            cle = plex.actualiser(film.parent)
            plex_note = f"Plex actualisé (bibliothèque {cle})."
        except Exception as exc:                     # noqa: BLE001 — le film est corrigé, Plex le verra à son scan
            plex_note = f"Plex non actualisé : {maison.message_erreur(exc)}"
        st2 = os.stat(film)
        duree = round(time.monotonic() - debut, 1)
        raisons = [f"Zone utile remise à zéro le {date_heure_courte(datetime.now())} en {int(duree // 60)} min ; "
                   "original dans la corbeille #recycle du dossier des films.", plex_note]
        base.marquer_film(film_row["id"], "corrige", raisons, taille=st2.st_size, mtime_ns=st2.st_mtime_ns)
        base.noter_correction(cid, etat="fait", etape="terminé", duree_s=duree, plex=plex_note, part=None)
        return {"ok": True, "etat": "corrige", "raisons": raisons, "duree_s": duree}
    except Exception as exc:                         # noqa: BLE001 — une correction ratée ne fait jamais tomber l'appli
        duree = round(time.monotonic() - debut, 1)
        if remplace:                                 # remplacé, puis une erreur dans l'après : le film EST corrigé
            journal.warning("après-correction en erreur (%s)", maison.message_erreur(exc))
            base.noter_correction(cid, etat="fait", etape="terminé", message=maison.message_erreur(exc), duree_s=duree)
            return {"ok": True, "etat": "corrige", "raisons": [], "duree_s": duree}
        if isinstance(exc, (EchecCorrection, ErreurOutil)):
            message = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
            message = maison.masquer_secrets(message)[:maison.LONGUEUR_MESSAGE]
        else:
            message = maison.message_erreur(exc)
        etat = "a_verifier" if isinstance(exc, Avertissement) else "echec_correction"
        base.noter_correction(cid, etat="a_verifier" if etat == "a_verifier" else "echec", message=message, duree_s=duree)
        base.marquer_film(film_row["id"], etat, [message])
        return {"ok": False, "etat": etat, "raisons": [message], "duree_s": duree}
    finally:
        nettoyer(travail, films_root)


def nettoyer(travail: Path, films_root: Path) -> None:
    """Efface un dossier de travail — seulement s'il est bien sous <FILMS_ROOT>/.projectionniste."""
    racine = travail_racine(films_root)
    try:
        if travail.is_dir() and not travail.is_symlink() and racine in travail.parents:
            shutil.rmtree(travail, ignore_errors=True)
    except OSError:
        pass


# ================================================================ démarrage

def reprendre(base, films_root: Path | None, noter=None) -> list[str]:
    """Au démarrage : termine ou annule chaque correction interrompue, puis purge le dossier de travail.
    - remplacement fait (le chemin porte l'inode de la sortie) : la correction est notée faite ;
    - remplacement pas fait (le chemin porte l'original) : le lien dans la corbeille est retiré, échec noté ;
    - chemin vide (ne devrait jamais arriver avec link + replace) : l'original est remis depuis la corbeille.
    Rend les messages pour le journal technique. 0.7.0 : `noter(film_id, phrase, detail)` (facultatif) écrit chaque cas au
    Journal commun en phrase lisible ; un original impossible à remettre est aussi gardé (`originaux_a_remettre`) pour
    devenir une tuile d'« À traiter »."""
    messages = []

    def dire(c, message: str, phrase: str) -> None:
        messages.append(message)
        if noter is not None:
            try:
                noter(c["film_id"], f"Reprise au démarrage : {phrase.format(nom=libelle_titre(c['titre']))}", message)
            except Exception as exc:                   # noqa: BLE001 — le Journal ne bloque jamais la reprise
                journal.warning("reprise : ligne de journal non écrite (%s)", maison.message_erreur(exc))

    for c in base.corrections_pendantes():
        chemin = Path(c["chemin"])
        try:
            st = os.stat(chemin)
        except FileNotFoundError:
            st = None
        if c["etat"] == "remplacement" and st is not None and c["ino_sortie"] and st.st_ino == c["ino_sortie"]:
            base.noter_correction(c["id"], etat="fait", etape="terminé (reprise au démarrage)", part=None)
            base.marquer_film(c["film_id"], "corrige", ["Corrigé ; remplacement constaté au redémarrage (Plex non actualisé)."],
                              taille=st.st_size, mtime_ns=st.st_mtime_ns)
            dire(c, f"correction {c['id']} : remplacement constaté, notée faite",
                 "le remplacement de « {nom} » avait eu lieu, la correction est notée faite (Plex n'a pas été actualisé).")
            continue
        if st is None and c["corbeille"] and os.path.lexists(c["corbeille"]):
            try:
                os.link(c["corbeille"], chemin)
                dire(c, f"correction {c['id']} : original remis depuis la corbeille",
                     "l'original de « {nom} » a été remis depuis la corbeille du dossier des films.")
            except OSError as exc:
                base.noter_original_a_remettre(c["id"], c["film_id"], libelle_titre(c["titre"]), str(chemin))
                dire(c, f"correction {c['id']} : ORIGINAL À REMETTRE À LA MAIN depuis la corbeille ({exc.errno})",
                     "l'original de « {nom} » est à remettre à la main depuis la corbeille du dossier des films.")
        elif (st is not None and c["corbeille"] and c["ino_origine"] and st.st_ino == c["ino_origine"]
              and os.path.lexists(c["corbeille"]) and os.stat(c["corbeille"]).st_ino == c["ino_origine"]):
            try:
                os.unlink(c["corbeille"])            # second lien de l'original, posé juste avant l'arrêt : inutile
            except OSError as exc:
                if exc.errno != errno.ENOENT:
                    dire(c, f"correction {c['id']} : lien de corbeille laissé ({exc.errno})",
                         "un lien inutile de « {nom} » est resté dans la corbeille du dossier des films.")
        base.noter_correction(c["id"], etat="echec", message="Appli arrêtée pendant la correction : rien n'a été remplacé.")
        base.marquer_film(c["film_id"], "echec_correction", ["Appli arrêtée pendant la correction : rien n'a été remplacé."])
        dire(c, f"correction {c['id']} : annulée",
             "la correction de « {nom} » était interrompue, elle est annulée (rien n'avait été remplacé).")
    if films_root:
        racine = travail_racine(films_root)
        if racine.is_dir() and not racine.is_symlink():
            for enfant in racine.iterdir():
                nettoyer(enfant, films_root)
    return messages


# ================================================================ l'atelier : une correction à la fois, une file

TACHE_CORRECTION = "correction"
PERIODE_FILE_S = 60                 # file en pause : la cause est revérifiée chaque minute (ou dès un geste)
MESSAGE_LECTURE = "Le film est en cours de lecture dans Plex"


class Atelier:
    """Orchestre les corrections (0.5.0 : file d'attente, dossier § H) : une seule à la fois, pause de l'analyse
    (verrou partagé avec le moteur), file passée dans l'ordre par un travailleur de fond.

    - un échec propre à un film le laisse « échec de correction » et la file continue (plus de blocage global) ;
    - un refus GÉNÉRAL (lecture seule, corbeille, Plex non réglé ou muet) met la file en pause, rien n'en sort ;
      la cause est revérifiée chaque minute ;
    - une lecture Plex du film suivant : la file attend, sans le retirer ;
    - place insuffisante pour CE film : il sort de la file avec la raison, reste « à corriger » ;
    - un film dont la signature a changé depuis son ajout sort de la file, jamais corrigé.
    Le palier 2 de chaque correction (`corriger`) est inchangé."""

    def __init__(self, base, cfg, plex, verrou_lourd, auto=lambda: False):
        self.base = base
        self.cfg = cfg
        self.plex = plex
        self.verrou_lourd = verrou_lourd          # threading.Lock partagé avec l'analyse : un seul travail lourd
        self.auto = auto                          # réglage « Corriger automatiquement les films trouvés »
        self.en_cours: dict | None = None         # {film_id, titre, etape, depuis, cid}
        self.pause: str | None = None             # raison de la pause de la file (None : elle avance)
        self.sortis: deque = deque(maxlen=5)      # derniers films sortis de la file sans correction (titre, raison, le)
        self.periode_s = PERIODE_FILE_S
        self.apres = lambda: None                 # après chaque film fini, sauté ou retiré : « À traiter », analyse
        # 0.7.0 : journal commun. noter(quoi, phrase, origine, film_id, detail=…) ; origine « ecran » | « automatique ».
        # Une panne du journal ne touche jamais une correction (voir _noter).
        self.noter = lambda quoi, phrase, origine="automatique", film_id=None, detail=None: None
        self.marquer = lambda cid: None           # marque la correction `cid` comme déjà écrite au Journal (clé correction-<id>)
        self._boucle: asyncio.AbstractEventLoop | None = None
        self._reveil: asyncio.Event | None = None
        self._travailleur: asyncio.Task | None = None
        self._arrete = False

    # ---------------------------------------------------------------- état et refus

    def bloque(self) -> bool:
        """Ancien blocage (0.2.0 à 0.4.0) après un échec. Plus posé depuis la 0.5.0 ; respecté s'il reste en base."""
        return self.base.meta("corrections_bloquees") == "oui"

    def rearmer(self) -> None:
        self.base.ecrire_meta("corrections_bloquees", "non")
        self.signaler()

    def refus_generaux(self) -> list[str]:
        """Raisons qui empêchent toute correction, quel que soit le film (elles mettent la file en pause)."""
        r = []
        if self.cfg.lecture_seule:
            r.append("Lecture seule : aucune correction n'est permise.")
        if not self.cfg.films_root:
            r.append("FILMS_ROOT n'est pas réglé.")
        if self.bloque():
            r.append("Une correction précédente a échoué : la lire, puis « Réarmer les corrections » dans Réglages.")
        if not self.plex.regle:
            r.append("Plex n'est pas réglé : impossible de vérifier qu'un film n'est pas en cours de lecture.")
        elif self.cfg.films_root and not corbeille_utilisable(self.cfg.films_root):
            r.append("La corbeille #recycle du dossier des films est absente ou fermée en écriture (corbeille DSM à activer).")
        return r

    def occupe(self) -> bool:
        """Une correction tourne ou la file n'est pas vide : un ajout prend sa place dans la file."""
        return self.en_cours is not None or self.base.file_taille() > 0

    def file_active(self) -> bool:
        """Vrai pendant une correction, ou tant que la file avance (pas en pause) : l'analyse attend."""
        if self.en_cours is not None:
            return True
        return (self._travailleur is not None and not self._travailleur.done() and self.pause is None
                and self.base.file_taille() > 0)

    def refus(self, film) -> list[str]:
        """Raisons de refuser la demande pour ce film (vide : le bouton est actif). Quand rien ne tourne, place et
        lecture Plex sont vérifiées tout de suite ; sinon elles le seront à son tour dans la file."""
        if film is None:
            return ["Film inconnu."]
        r = self.refus_generaux()
        if film["etat"] != "a_corriger":
            r.append("Seul un film « à corriger » peut être corrigé.")
        entree = self.base.file_entree(film["id"])
        if entree is not None and entree["signature"] == f"{film['taille']}-{film['mtime_ns']}":
            r.append("Ce film est déjà dans la file.")
        if r or self.occupe():
            return r
        assez, libre, besoin = place_suffisante(self.cfg.films_root, int(film["taille"]))
        if not assez:
            r.append(f"Place insuffisante : {libre // 1024 ** 3} Go libres, {besoin // 1024 ** 3} Go nécessaires.")
        try:
            if self.plex.en_lecture(film["chemin"]):
                r.append("Le film est en cours de lecture dans Plex.")
        except Exception as exc:                 # noqa: BLE001
            r.append(f"Plex ne répond pas : {maison.message_erreur(exc)}")
        return r

    # ---------------------------------------------------------------- file

    def ajouter(self, film, origine: str = "main") -> int | None:
        """Met le film dans la file et réveille le travailleur. Rend sa position (None : il y était déjà)."""
        position = self.base.file_ajouter(film, origine)
        self.signaler()
        return position

    def ajout_auto(self, film_id: int) -> int | None:
        """Appelé à la fin de l'analyse d'un film devenu « à corriger » (fil de l'analyse) : ajouté à la file si le
        réglage « Corriger automatiquement » est allumé."""
        try:
            if not self.auto():
                return None
        except Exception:                        # noqa: BLE001 — réglages illisibles : rien d'automatique
            return None
        film = self.base.film(film_id)
        if film is None or film["etat"] != "a_corriger":
            return None
        position = self.ajouter(film, "auto")
        if position is not None:
            self._noter("file", f"« {libelle_titre(film['titre'])} » ajouté à la file de corrections (correction automatique).",
                        "automatique", film["id"])
        return position

    def retirer(self, film_id: int) -> bool:
        ok = self.base.file_retirer(film_id)
        self.signaler()
        return ok

    def etat_file(self) -> dict:
        """Pour /api/resume : la file dans l'ordre, la pause et sa raison, le réglage automatique."""
        films = [{"film_id": r["film_id"], "titre": r["titre"] or "Film retiré de la liste", "origine": r["origine"],
                  "position": i, "ajoute_le": r["ajoute_le"]} for i, r in enumerate(self.base.file(), 1)]
        pause = self.pause
        if pause is None and films and self.en_cours is None:
            generaux = self.refus_generaux()       # travailleur pas encore passé (démarrage, tâches coupées)
            pause = generaux[0] if generaux else None
        try:
            auto = bool(self.auto())
        except Exception:                          # noqa: BLE001
            auto = False
        return {"films": films, "pause": pause if films else None, "auto": auto,
                "hors_file": len(self.base.a_corriger_hors_file()), "sortis": list(self.sortis)}

    def _sortir(self, tete, film, raison: str, noter: bool) -> None:
        """Retire la tête de la file sans la corriger ; la raison va dans « sortis » (et sur le film si `noter`)."""
        self.base.file_retirer(tete["film_id"])
        if noter and film is not None:
            self.base.noter_sortie_file(film["id"], raison)
        titre = film["titre"] if film is not None else "Film retiré de la liste"
        self.sortis.appendleft({"titre": titre, "raison": raison,
                                "le": datetime.now().astimezone().isoformat(timespec="seconds")})
        journal.warning("file de corrections : film %s sorti (%s)", tete["film_id"], raison)

    @staticmethod
    def _meme_fichier(film) -> bool:
        try:
            st = os.stat(film["chemin"])
        except OSError:
            return False
        return st.st_size == film["taille"] and st.st_mtime_ns == film["mtime_ns"]

    def prochain(self):
        """Un tour du travailleur, sans rien d'écrit dans les films. Rend (action, film, tête) ; action :
        « vide », « pause » (refus général ou lecture Plex : rien ne sort), « sorti » (film sauté ou retiré),
        « corriger » (le film est prêt : place et lecture vérifiées)."""
        tete = self.base.file_tete()
        if tete is None:
            self.pause = None
            return "vide", None, None
        generaux = self.refus_generaux()
        if generaux:
            self.pause = generaux[0]
            return "pause", None, tete
        film = self.base.film(tete["film_id"])
        if film is None:
            self._sortir(tete, None, "le film n'est plus dans la liste (fichier retiré ?).", noter=False)
            return "sorti", None, tete
        if f"{film['taille']}-{film['mtime_ns']}" != tete["signature"] or not self._meme_fichier(film):
            self._sortir(tete, film, "le film a changé depuis son ajout : jamais corrigé, relancer le parcours.", noter=True)
            return "sorti", film, tete
        if film["etat"] != "a_corriger":
            self._sortir(tete, film, "le film n'est plus « à corriger ».", noter=False)
            return "sorti", film, tete
        try:
            lecture = self.plex.en_lecture(film["chemin"])
        except Exception as exc:                   # noqa: BLE001 — Plex muet : on ne sait pas, on attend
            self.pause = f"Plex ne répond pas : {maison.message_erreur(exc)}"
            return "pause", film, tete
        if lecture:
            self.pause = f"« {film['titre']} » est en cours de lecture dans Plex : la file attend la fin."
            return "pause", film, tete
        assez, libre, besoin = place_suffisante(self.cfg.films_root, int(film["taille"]))
        if not assez:
            self._sortir(tete, film, f"place insuffisante ({libre // 1024 ** 3} Go libres, {besoin // 1024 ** 3} Go "
                                     "nécessaires) : il reste à corriger.", noter=True)
            return "sorti", film, tete
        self.pause = None
        return "corriger", film, tete

    # ---------------------------------------------------------------- travailleur de fond

    def brancher(self, boucle: asyncio.AbstractEventLoop, demarrer: bool) -> None:
        """Au démarrage de l'appli : la boucle où vit le travailleur ; `demarrer` le lance si la file n'est pas vide."""
        self._boucle = boucle
        self._reveil = asyncio.Event()
        self._arrete = False
        if demarrer and self.base.file_taille() > 0:
            self._assurer()

    def signaler(self) -> None:
        """Réveille (ou lance) le travailleur ; utilisable depuis un fil (fin d'analyse) comme depuis la boucle."""
        boucle = self._boucle
        if boucle is None or self._arrete:
            return
        try:
            courante = asyncio.get_running_loop()
        except RuntimeError:
            courante = None
        if courante is boucle:
            self._assurer()
            return
        try:
            boucle.call_soon_threadsafe(self._assurer)
        except RuntimeError:                       # boucle fermée (arrêt de l'appli)
            pass

    def _assurer(self) -> None:
        if self._arrete:
            return
        if self._travailleur is None or self._travailleur.done():
            self._travailleur = asyncio.get_running_loop().create_task(self._travailler())
        elif self._reveil is not None:
            self._reveil.set()

    async def arreter(self) -> None:
        self._arrete = True
        t = self._travailleur
        if t is not None and not t.done():
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)

    def _noter(self, quoi: str, phrase: str, origine: str, film_id: int, detail: str | None = None) -> None:
        try:
            self.noter(quoi, phrase, origine, film_id, detail=detail)
        except Exception as exc:                   # noqa: BLE001 — le journal ne casse jamais la file
            journal.warning("journal : ligne de correction non écrite (%s)", maison.message_erreur(exc))

    def _apres(self) -> None:
        try:
            self.apres()
        except Exception as exc:                   # noqa: BLE001
            journal.warning("après un tour de file (%s)", maison.message_erreur(exc))

    async def _travailler(self) -> None:
        while not self._arrete:
            if self._reveil is not None:
                self._reveil.clear()
            try:
                action, film, tete = await asyncio.to_thread(self.prochain)
            except Exception as exc:               # noqa: BLE001 — base illisible… : pause, nouvel essai plus tard
                journal.warning("file de corrections illisible (%s)", maison.message_erreur(exc))
                self.pause = "Lecture de la file impossible : nouvel essai dans une minute."
                action, film, tete = "pause", None, None
            if action == "vide":
                self._apres()
                return
            if action == "pause":
                self._apres()                      # l'analyse reprend pendant la pause
                try:
                    await asyncio.wait_for(self._reveil.wait(), self.periode_s)
                except TimeoutError:
                    pass
                continue
            if action == "corriger":
                await self._corriger(film, tete)
            self._apres()

    async def _corriger(self, film, tete) -> None:
        # L'atelier est réservé AVANT que le film quitte la file : on ne voit jamais un instant « file vide et rien
        # en cours » alors qu'une correction démarre (l'écran et les tests lisent la file, puis l'état en cours).
        self.en_cours = {"film_id": film["id"], "titre": film["titre"], "etape": "départ",
                         "depuis": datetime.now().astimezone().isoformat(timespec="seconds"), "cid": None}
        try:
            if not self.base.file_retirer(film["id"]):  # retiré à la main entre-temps
                return
            cid = self.preparer(film)
            try:
                self.marquer(cid)
            except Exception as exc:               # noqa: BLE001
                journal.warning("journal : correction %s non marquée (%s)", cid, maison.message_erreur(exc))
            origine = "ecran" if tete["origine"] == "main" else "automatique"
            nom = libelle_titre(film["titre"])
            self._noter("correction", f"Correction de « {nom} » commencée.", origine, film["id"])
            try:
                async with maison.TACHES.tour_async(TACHE_CORRECTION):
                    res = await asyncio.to_thread(self.executer, film, cid)
            except Exception as exc:               # noqa: BLE001 — déjà noté par corriger
                journal.warning("correction en erreur (%s)", maison.message_erreur(exc))
                self._noter("correction", f"Échec : la correction de « {nom} » s'est arrêtée sur une erreur.", origine,
                            film["id"], detail=maison.message_erreur(exc))
                return
            self._journaliser_fin(res, nom, origine, film["id"])
            if not res["ok"] and res["raisons"] and str(res["raisons"][0]).startswith(MESSAGE_LECTURE):
                # Lecture commencée pendant la correction : rien n'a été remplacé. Le film n'est pas en échec, il
                # reprend sa place en tête de la file et la file attend la fin de la lecture.
                try:
                    raisons = json.loads(film["raisons"] or "[]")
                except ValueError:
                    raisons = []
                self.base.marquer_film(film["id"], "a_corriger", raisons)
                frais = self.base.film(film["id"])
                if frais is not None:
                    self.base.file_ajouter(frais, tete["origine"], en_tete=True)
        finally:
            self.en_cours = None

    def _journaliser_fin(self, res: dict, nom: str, origine: str, film_id: int) -> None:
        """Les lignes de fin de correction : remplacement, Plex et « Corrigé » ; ou « Échec : raison »."""
        duree = f"Durée : {int((res.get('duree_s') or 0) // 60)} min."
        if res.get("ok"):
            self._noter("correction", f"« {nom} » : l'original est remplacé par le film corrigé (il est dans la corbeille du "
                                      "dossier des films).", origine, film_id)
            plex_note = str((res.get("raisons") or ["", ""])[1] if len(res.get("raisons") or []) > 1 else "")
            if plex_note.startswith("Plex actualisé"):
                self._noter("correction", f"Plex a été actualisé pour « {nom} ».", origine, film_id)
            elif plex_note:
                self._noter("correction", f"Plex n'a pas été actualisé pour « {nom} » : il verra le film à son prochain scan.",
                            origine, film_id, detail=plex_note)
            self._noter("correction", f"Corrigé : « {nom} ».", origine, film_id, detail=duree)
            return
        raison = str((res.get("raisons") or ["raison inconnue"])[0])
        if res.get("etat") == "a_verifier":
            self._noter("correction", f"Correction de « {nom} » arrêtée, à vérifier : {raison}", origine, film_id, detail=duree)
        else:
            self._noter("correction", f"Échec : la correction de « {nom} » a été refusée. {raison}", origine, film_id, detail=duree)

    # ---------------------------------------------------------------- une correction

    def preparer(self, film) -> int:
        """Réserve l'atelier pour ce film ; rend le n° de correction."""
        cid = self.base.ouvrir_correction(film)
        self.en_cours = {"film_id": film["id"], "titre": film["titre"], "etape": "en attente de la fin de l'analyse en cours",
                         "depuis": datetime.now().astimezone().isoformat(timespec="seconds"), "cid": cid}
        return cid

    def executer(self, film, cid: int) -> dict:
        """Corps bloquant (dans un fil) : attend la fin de l'analyse en cours, puis corrige. Un échec ne bloque plus
        les corrections suivantes (0.5.0) : le film reste « échec de correction » avec sa raison. L'atelier est libéré
        par `_corriger`, une fois le film remis en file s'il le faut."""
        with self.verrou_lourd:
            def etape(nom: str) -> None:
                if self.en_cours is not None:
                    self.en_cours["etape"] = nom
            return corriger(film, self.cfg.films_root, self.base, self.plex, cid, etape)
