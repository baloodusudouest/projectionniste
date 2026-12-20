#!/usr/bin/env python3
"""Contrôle des boutons (socle 0.17.0, format.md § 12) : un seul composant de bouton dans toute l'interface.

Échoue (code 1) si une balise `<button` apparaît dans `frontend/src` hors de `lib/components/ui/` (le composant
Button du socle) et des composants communs listés ci-dessous. Une page ou un composant d'écran n'écrit jamais son propre
bouton : il emploie `Button`, `BoutonMaintenu`, `BoutonLong`, `IconesLigne` ou `Interrupteur`.
Contrôle aussi, hors fichiers signés, qu'aucune taille de texte n'est choisie au jugé (`text-[0.95rem]`, `text-sm`…) :
l'échelle commune (`text-petit`, `text-secondaire`, `text-courant`…) suffit.

Usage : python3 tools/controle_boutons.py [racine-du-dépôt]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# Composants communs autorisés à écrire un bouton (chemins relatifs à frontend/src, avec / )
AUTORISES = (
    "lib/components/ui/",                   # le composant Button et ses voisins (shadcn-svelte)
    "lib/components/BoutonMaintenu.svelte",
    "lib/components/BoutonLong.svelte",
    "lib/components/IconesLigne.svelte",
    "lib/components/Interrupteur.svelte",
    "lib/components/Rail.svelte",          # la version, en bas du rail
)
# Fichiers signés exclus du contrôle des tailles de texte (aucun depuis 0.17.0 : lib/services/ suit l'échelle, lui aussi)
SIGNES: tuple[str, ...] = ()

# Tout ce qui fait un bouton, sans passer par le composant : <button (toute casse), <svelte:element this="button",
# role="button", type="button|submit|reset" (sur un élément natif : <input type="submit">, <a type="button">…)
BOUTON = re.compile(r"<\s*(button)\b|createElement\(\s*[\"']button[\"']", re.I)   # « <Button » (le composant) est filtré plus bas
ELEMENT = re.compile(r"<svelte:element\b[^>]*\bthis\s*=\s*\{?\s*[\"']button[\"']", re.I | re.S)
ROLE = re.compile(r"\brole\s*=\s*[\"']?\s*button\b", re.I)
# Tailles de texte « au jugé » : l'échelle par défaut de Tailwind ou une valeur entre crochets (hors couleurs : text-[#…], text-[var(--…)])
TAILLE = re.compile(r"(?<![\w-])(?:[a-z0-9-]+:)*text-(?:xs|sm|base|lg|xl|[2-9]xl|\[[0-9.]+(?:rem|px|em)\])(?![\w-])")
TYPE = re.compile(r"\btype\s*=\s*[\"']?\s*(?:button|submit|reset)\b", re.I)
def sans_commentaires(texte: str) -> str:
    """Retire les commentaires HTML et JS/CSS pour ne pas se plaindre d'un <button cité dans une explication."""
    texte = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), texte, flags=re.S)
    texte = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), texte, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", texte)


def _numero(texte: str, position: int) -> int:
    return texte.count("\n", 0, position) + 1


def _balise_native(texte: str, position: int) -> bool:
    """Vrai si l'attribut en `position` appartient à un élément natif (<input …>, <a …>), pas à un composant (<Button …>)."""
    debut = texte.rfind("<", 0, position)
    nom = re.match(r"<\s*([A-Za-z][\w:.-]*)", texte[debut:]) if debut >= 0 else None
    return bool(nom) and nom.group(1)[0].islower()


def controler(racine: Path) -> list[str]:
    src = racine / "frontend" / "src"
    if not src.is_dir():
        return [f"Dossier introuvable : {src}"]
    problemes: list[str] = []
    consigne = ("employer Button (lib/components/ui/button) ou un composant commun "
                "(BoutonMaintenu, BoutonLong, IconesLigne, Interrupteur).")
    for fichier in sorted(src.rglob("*")):
        if fichier.suffix not in (".svelte", ".js", ".ts") or not fichier.is_file():
            continue
        rel = fichier.relative_to(src).as_posix()
        texte = sans_commentaires(fichier.read_text(encoding="utf-8"))
        if not rel.startswith(AUTORISES):
            trouves: list[tuple[int, str]] = []
            for m in BOUTON.finditer(texte):
                if m.group(0).lstrip("< \t\n").startswith("Button"):      # le composant du socle, pas un bouton natif
                    continue
                trouves.append((m.start(), "<button écrit à la main"))
            for m in ELEMENT.finditer(texte):
                trouves.append((m.start(), "<svelte:element this=\"button\">"))
            for m in ROLE.finditer(texte):
                trouves.append((m.start(), "role=\"button\" sur autre chose qu'un bouton"))
            for m in TYPE.finditer(texte):
                if _balise_native(texte, m.start()):
                    trouves.append((m.start(), "type=\"button|submit|reset\" sur un élément natif"))
            for position, quoi in sorted(trouves):
                problemes.append(f"{rel}:{_numero(texte, position)} : {quoi} ; {consigne}")
        if not rel.startswith(SIGNES):
            for n, ligne in enumerate(texte.splitlines(), 1):
                m = TAILLE.search(ligne)
                if m:
                    problemes.append(f"{rel}:{n} : taille de texte au jugé « {m.group(0)} » ; employer l'échelle "
                                     "(text-mini, text-petit, text-secondaire, text-courant, text-intertitre, text-grand, text-titre, text-affiche).")
    return problemes


def main(argv: list[str]) -> int:
    racine = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    problemes = controler(racine)
    if problemes:
        print("Contrôle des boutons : ÉCHEC")
        for p in problemes:
            print("  -", p)
        return 1
    print("Contrôle des boutons : bon (aucun <button> hors des composants communs, aucune taille de texte au jugé).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
