"""Fabrique de petits vrais fichiers Dolby Vision pour les tests (aucun film réel, aucun réseau).

ffmpeg (libx265) fait une courte vidéo HEVC, `dovi_tool generate` une RPU avec les zones utiles voulues,
`dovi_tool inject-rpu` la pose dans la vidéo, mkvmerge fabrique le .mkv. Une base HEVC par taille est gardée.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

OUTILS = ("dovi_tool", "ffmpeg", "mkvmerge", "ffprobe")
IMAGES = 24
LUMINANCES = {"max_display_mastering_luminance": 1000, "min_display_mastering_luminance": 1,
              "max_content_light_level": 1000, "max_frame_average_light_level": 400}


def outils_presents() -> bool:
    return all(shutil.which(o) for o in OUTILS)


def _lancer(commande: list[str], cwd: Path) -> None:
    r = subprocess.run(commande, cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(f"{commande[0]} a échoué : {(r.stderr or r.stdout)[-300:]}")


class Fabrique:
    def __init__(self, dossier: Path):
        self.dossier = Path(dossier)
        self.dossier.mkdir(parents=True, exist_ok=True)
        self._bases: dict[tuple, Path] = {}
        self._n = 0

    def base_hevc(self, largeur: int, hauteur: int, transfert: str = "smpte2084",
                  bandes: tuple[int, int, int] | None = None) -> Path:
        """bandes = (haut, bas, jusqu'à l'image n) : vraies bandes noires peintes sur les n premières images
        (n = IMAGES : tout le film ; n < IMAGES : film à format variable, plein cadre ensuite)."""
        cle = (largeur, hauteur, transfert, bandes)
        if cle not in self._bases:
            sortie = self.dossier / f"base-{largeur}x{hauteur}-{transfert}-{len(self._bases)}.hevc"
            filtre = f"testsrc2=size={largeur}x{hauteur}:rate=24000/1001"
            if bandes:
                h, b, n = bandes
                filtre += (f",drawbox=x=0:y=0:w=iw:h={h}:color=black:t=fill:enable='lt(n,{n})'"
                           f",drawbox=x=0:y=ih-{b}:w=iw:h={b}:color=black:t=fill:enable='lt(n,{n})'")
            _lancer(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                     filtre, "-frames:v", str(IMAGES), "-c:v", "libx265",
                     "-pix_fmt", "yuv420p10le", "-x265-params",
                     f"log-level=error:colorprim=bt2020:transfer={transfert}:colormatrix=bt2020nc", "-f", "hevc", str(sortie)],
                    self.dossier)
            self._bases[cle] = sortie
        return self._bases[cle]

    def _rpu(self, l5: list[tuple[int, int]] | None, profil: str) -> Path:
        """RPU de IMAGES images : l5 = [(haut, bas), …], une tranche d'images égale par couple ; None : pas de L5 écrit."""
        self._n += 1
        config: dict = {"cm_version": "V40", "length": IMAGES, "level6": LUMINANCES}
        if profil != "8.1":
            config["profile"] = profil
        if l5:
            tranche = IMAGES // len(l5)
            config["shots"] = [
                {"start": i * tranche, "duration": tranche if i < len(l5) - 1 else IMAGES - i * tranche,
                 "metadata_blocks": [{"Level5": {"active_area_left_offset": 0, "active_area_right_offset": 0,
                                                 "active_area_top_offset": haut, "active_area_bottom_offset": bas}}]}
                for i, (haut, bas) in enumerate(l5)]
        gen = self.dossier / f"gen-{self._n}.json"
        gen.write_text(json.dumps(config), encoding="utf-8")
        rpu = self.dossier / f"rpu-{self._n}.bin"
        _lancer(["dovi_tool", "generate", "-j", str(gen), "-o", str(rpu)], self.dossier)
        return rpu

    def film(self, chemin: Path, largeur: int, hauteur: int, *, l5: list[tuple[int, int]] | None = None, dv: bool = True,
             profil: str = "8.1", codec: str = "hevc", bandes: tuple[int, int, int] | None = None) -> Path:
        """Fabrique un .mkv de IMAGES images à `chemin`. dv=False : HEVC sans Dolby Vision ; codec « mpeg4 » : pas HEVC ;
        bandes : vraies bandes noires peintes dans l'image (voir base_hevc)."""
        chemin = Path(chemin)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        if codec != "hevc":
            _lancer(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                     f"testsrc2=size={largeur}x{hauteur}:rate=24000/1001", "-frames:v", str(IMAGES), "-c:v", codec, str(chemin)],
                    self.dossier)
            return chemin
        transfert = "arib-std-b67" if profil == "8.4" else "smpte2084"
        base = self.base_hevc(largeur, hauteur, transfert, bandes)
        flux = base
        if dv:
            flux = self.dossier / f"dv-{self._n + 1}.hevc"
            rpu = self._rpu(l5, profil)
            _lancer(["dovi_tool", "inject-rpu", "-i", str(base), "--rpu-in", str(rpu), "-o", str(flux)], self.dossier)
        _lancer(["mkvmerge", "-q", "-o", str(chemin), "--default-duration", "0:24000/1001p", str(flux)], self.dossier)
        return chemin
