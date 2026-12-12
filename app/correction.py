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

import errno
import json
import logging
import os
import shutil
import stat
import time
from datetime import datetime
from pathlib import Path

from . import maison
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


def _framemd5(fichier: Path, sortie: Path, masques: dict, delai: float) -> list[str]:
    lancer(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(fichier), "-map", "0:V",
            "-map", "0:a?", "-map", "0:s?", "-c", "copy", "-bsf:v", FILTRE_IMAGES, "-f", "framemd5", str(sortie)],
           masques=masques, delai=delai)
    # On garde piste, pts, taille et empreinte : dts et durée de paquet se recalculent au remultiplexage
    # (durée par défaut arrondie à la ms par Matroska) sans que l'image ou le son change.
    lignes = []
    for ligne in sortie.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ligne.strip() or ligne.startswith("#"):
            continue
        champs = [c.strip() for c in ligne.split(",")]
        lignes.append(",".join((champs[0], champs[2], champs[4], champs[5])) if len(champs) >= 6 else ligne)
    return lignes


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
        if empreintes != _framemd5(sortie, travail / "sortie.framemd5", masques, delai):
            raise EchecCorrection("Contrôle rouge : les images ou le son diffèrent de l'original.")
        nb_images = sum(1 for ligne in empreintes if ligne.split(",", 1)[0].strip() == "0")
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
        raisons = [f"Zone utile remise à zéro le {datetime.now().strftime('%d/%m/%Y à %H:%M')} en {int(duree // 60)} min ; "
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

def reprendre(base, films_root: Path | None) -> list[str]:
    """Au démarrage : termine ou annule chaque correction interrompue, puis purge le dossier de travail.
    - remplacement fait (le chemin porte l'inode de la sortie) : la correction est notée faite ;
    - remplacement pas fait (le chemin porte l'original) : le lien dans la corbeille est retiré, échec noté ;
    - chemin vide (ne devrait jamais arriver avec link + replace) : l'original est remis depuis la corbeille.
    Rend les messages pour le journal."""
    messages = []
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
            messages.append(f"correction {c['id']} : remplacement constaté, notée faite")
            continue
        if st is None and c["corbeille"] and os.path.lexists(c["corbeille"]):
            try:
                os.link(c["corbeille"], chemin)
                messages.append(f"correction {c['id']} : original remis depuis la corbeille")
            except OSError as exc:
                messages.append(f"correction {c['id']} : ORIGINAL À REMETTRE À LA MAIN depuis la corbeille ({exc.errno})")
        elif (st is not None and c["corbeille"] and c["ino_origine"] and st.st_ino == c["ino_origine"]
              and os.path.lexists(c["corbeille"]) and os.stat(c["corbeille"]).st_ino == c["ino_origine"]):
            try:
                os.unlink(c["corbeille"])            # second lien de l'original, posé juste avant l'arrêt : inutile
            except OSError as exc:
                if exc.errno != errno.ENOENT:
                    messages.append(f"correction {c['id']} : lien de corbeille laissé ({exc.errno})")
        base.noter_correction(c["id"], etat="echec", message="Appli arrêtée pendant la correction : rien n'a été remplacé.")
        base.marquer_film(c["film_id"], "echec_correction", ["Appli arrêtée pendant la correction : rien n'a été remplacé."])
        messages.append(f"correction {c['id']} : annulée")
    if films_root:
        racine = travail_racine(films_root)
        if racine.is_dir() and not racine.is_symlink():
            for enfant in racine.iterdir():
                nettoyer(enfant, films_root)
    return messages


# ================================================================ l'atelier : une correction à la fois

class Atelier:
    """Orchestre les corrections : refus, une seule à la fois, pause de l'analyse (verrou partagé avec le moteur),
    blocage après un échec jusqu'au réarmement (« arrêt au premier échec » du dossier § 7)."""

    def __init__(self, base, cfg, plex, verrou_lourd):
        self.base = base
        self.cfg = cfg
        self.plex = plex
        self.verrou_lourd = verrou_lourd          # threading.Lock partagé avec l'analyse : un seul travail lourd
        self.en_cours: dict | None = None         # {film_id, titre, etape, depuis, cid}

    # ---------------------------------------------------------------- état et refus

    def bloque(self) -> bool:
        return self.base.meta("corrections_bloquees") == "oui"

    def rearmer(self) -> None:
        self.base.ecrire_meta("corrections_bloquees", "non")

    def refus_generaux(self) -> list[str]:
        """Raisons qui empêchent toute correction, quel que soit le film."""
        r = []
        if self.cfg.lecture_seule:
            r.append("Lecture seule : aucune correction n'est permise.")
        if not self.cfg.films_root:
            r.append("FILMS_ROOT n'est pas réglé.")
        if self.en_cours:
            r.append("Une correction est déjà en cours.")
        if self.bloque():
            r.append("Une correction précédente a échoué : la lire, puis « Réarmer les corrections » dans Réglages.")
        if not self.plex.regle:
            r.append("Plex n'est pas réglé : impossible de vérifier qu'un film n'est pas en cours de lecture.")
        elif self.cfg.films_root and not corbeille_utilisable(self.cfg.films_root):
            r.append("La corbeille #recycle du dossier des films est absente ou fermée en écriture (corbeille DSM à activer).")
        return r

    def refus(self, film) -> list[str]:
        """Raisons de refuser la correction de ce film (vide : le bouton est actif). Plex est interrogé ici."""
        if film is None:
            return ["Film inconnu."]
        r = self.refus_generaux()
        if film["etat"] != "a_corriger":
            r.append("Seul un film « à corriger » peut être corrigé.")
        if r:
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

    # ---------------------------------------------------------------- lancement

    def preparer(self, film) -> int:
        """Réserve l'atelier pour ce film (appelé dans la requête, avant le fil) ; rend le n° de correction."""
        cid = self.base.ouvrir_correction(film)
        self.en_cours = {"film_id": film["id"], "titre": film["titre"], "etape": "en attente de la fin de l'analyse en cours",
                         "depuis": datetime.now().astimezone().isoformat(timespec="seconds"), "cid": cid}
        return cid

    def executer(self, film, cid: int) -> dict:
        """Corps bloquant (dans un fil) : attend la fin de l'analyse en cours, puis corrige."""
        try:
            with self.verrou_lourd:
                def etape(nom: str) -> None:
                    if self.en_cours is not None:
                        self.en_cours["etape"] = nom
                res = corriger(film, self.cfg.films_root, self.base, self.plex, cid, etape)
            if not res["ok"]:
                self.base.ecrire_meta("corrections_bloquees", "oui")
            return res
        finally:
            self.en_cours = None
