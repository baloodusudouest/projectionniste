"""Critère 8 : l'appli n'écrit jamais sous FILMS_ROOT.

Trois preuves, comme les applis qui lisent chez un service (leçons § 6) :
 1. le dossier des films est en lecture seule (dossiers 555, fichiers 444) et le parcours puis l'analyse réussissent,
    lancés par un compte sans droit d'écriture (root contourne les permissions : on bascule alors sur `nobody`) ;
 2. l'état du dossier (noms, tailles, dates, droits) est identique avant et après ;
 3. le code qui touche aux films (parcours, outils) ne contient aucune fonction qui écrit.
Le montage `:ro` du conteneur est la garantie réelle (noyau) ; ces tests prouvent que le code n'en a pas besoin.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests.fabrique import Fabrique, outils_presents

RACINE_DEPOT = Path(__file__).resolve().parents[1]
APP = RACINE_DEPOT / "app"

SCRIPT = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from app.analyse import analyser
from app.base import Base
from app.parcours import parcourir

racine, data = Path(sys.argv[2]), Path(sys.argv[3])
assert not os.access(racine, os.W_OK), "le dossier des films devrait être en lecture seule pour ce compte"
base = Base(data / "essai.db")
compte = parcourir(base, racine)
etats = {}
while (ligne := base.prendre_suivant()) is not None:
    r = analyser(Path(ligne["chemin"]), data)
    base.enregistrer_resultat(ligne["id"], ligne["taille"], ligne["mtime_ns"], r)
    etats[ligne["titre"]] = r["etat"]
base.fermer()
print(json.dumps({"compte": compte, "etats": etats}))
"""


def instantane(racine: Path) -> list:
    sortie = []
    for dossier, noms_d, noms_f in os.walk(racine):
        for nom in sorted(noms_d + noms_f):
            p = Path(dossier) / nom
            st = p.lstat()
            sortie.append((str(p.relative_to(racine)), stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns, stat.S_IMODE(st.st_mode)))
    return sorted(sortie)


def verrouiller(racine: Path) -> None:
    """Lecture seule pour tout le monde : dossiers 555, fichiers 444 (lisibles par le compte de repli)."""
    for dossier, noms_d, noms_f in os.walk(racine, topdown=False):
        for nom in noms_f:
            os.chmod(Path(dossier) / nom, 0o444)
        os.chmod(dossier, 0o555)


def deverrouiller(racine: Path) -> None:
    for dossier, _d, _f in os.walk(racine):
        os.chmod(dossier, 0o755)


@pytest.mark.skipif(not outils_presents(), reason="dovi_tool, ffmpeg, ffprobe ou mkvmerge absents")
def test_parcours_et_analyse_reussissent_sur_un_dossier_en_lecture_seule():
    tmp = Path(tempfile.mkdtemp(prefix="projectionniste-ro-"))
    try:
        os.chmod(tmp, 0o755)
        fab = Fabrique(tmp / "fabrique")
        racine = tmp / "films"
        fab.film(racine / "Film recadré (2030)" / "Film recadré (2030).mkv", 640, 268, l5=[(37, 37), (0, 0)])
        fab.film(racine / "Film asymétrique (2030)" / "Film asymétrique (2030).mkv", 640, 360, l5=[(0, 46)])
        fab.film(racine / "Film sans DV (2030)" / "Film sans DV (2030).mkv", 640, 360, dv=False)
        data = tmp / "donnees"
        data.mkdir()
        os.chmod(tmp / "fabrique", 0o755)
        for p in (tmp / "fabrique").iterdir():
            os.chmod(p, 0o755 if p.is_dir() else 0o644)
        verrouiller(racine)
        avant = instantane(racine)
        commande = [sys.executable, "-I", "-c", SCRIPT, str(RACINE_DEPOT), str(racine), str(data)]
        options: dict = {}
        if os.geteuid() == 0:                       # root ignore les droits : on lance l'analyse comme `nobody`
            os.chown(data, 65534, 65534)
            options = {"user": 65534, "group": 65534}
        try:
            r = subprocess.run(commande, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, **options)
        except (PermissionError, OSError) as exc:    # pas le droit de changer de compte dans ce conteneur
            pytest.skip(f"impossible de lancer l'analyse sans droits d'écriture : {exc}")
        assert r.returncode == 0, r.stderr[-800:]
        sortie = json.loads(r.stdout.strip().splitlines()[-1])
        assert sortie["compte"]["nouveaux"] == 3
        assert sortie["etats"] == {"Film recadré (2030)": "a_corriger", "Film asymétrique (2030)": "a_corriger",
                                   "Film sans DV (2030)": "sans_dv"}                      # l'analyse a réussi, sans écrire
        assert instantane(racine) == avant                                                # rien n'a changé dans les films
        assert (data / "essai.db").exists()                                              # tout est allé dans les données
    finally:
        deverrouiller(tmp)
        subprocess.run(["rm", "-rf", str(tmp)], check=False)


ECRITURES = re.compile(r"\b(open\s*\(|write_text|write_bytes|\.write\s*\(|unlink|rmdir|rmtree|rename|os\.replace|"
                       r"os\.remove|chmod|chown|utime|touch|mkdir|makedirs|symlink|link\s*\(|"
                       r"shutil\.(?:move|copy\w*|rm\w*|chown|make_archive)|truncate|mkdtemp|mkstemp)")


@pytest.mark.parametrize("fichier", ["parcours.py", "outils.py", "regles.py", "plex.py"])
def test_le_code_qui_touche_aux_films_n_ecrit_nulle_part(fichier):
    source = (APP / fichier).read_text(encoding="utf-8")
    sans_commentaires = "\n".join(ligne.split("#")[0] for ligne in source.splitlines())
    sans_textes = re.sub(r'""".*?"""', "", sans_commentaires, flags=re.S)
    assert not ECRITURES.findall(sans_textes), (fichier, ECRITURES.findall(sans_textes))


def test_analyse_n_ecrit_que_dans_le_dossier_de_travail_des_donnees():
    """analyse.py : mkdir, mkdtemp et rmtree existent, mais jamais ailleurs que sous <données>/travail."""
    source = (APP / "analyse.py").read_text(encoding="utf-8")
    lignes = [ligne.strip() for ligne in source.splitlines() if ECRITURES.search(ligne.split("#")[0])
              and not ligne.strip().startswith(('"', "'"))]
    attendu = {"shutil.rmtree(racine, ignore_errors=True)", "(data / DOSSIER_TRAVAIL).mkdir(parents=True, exist_ok=True)",
               "return Path(tempfile.mkdtemp(prefix=\"film-\", dir=data / DOSSIER_TRAVAIL))",
               "shutil.rmtree(travail, ignore_errors=True)"}
    assert set(lignes) <= attendu, set(lignes) - attendu
    assert "film" not in "".join(re.findall(r"rmtree\((\w+)", source)), "rmtree ne vise jamais le film"
