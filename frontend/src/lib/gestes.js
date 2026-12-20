// Gestes d'un film (format.md § 11 « Relancer un échec »). Le serveur donne, dans la fiche, l'ordre qui convient à la
// cause (`film.gestes`, [{id, nom, famille, ecrit}], app/fiche.py) ; une liste de films n'en porte pas, mais porte la
// cause de l'échec (`film.echec.cause`) : l'ordre est alors refait ici avec la même règle. Ce fichier relie chaque geste
// à son icône et à son type.
import RotateCcw from '@lucide/svelte/icons/rotate-ccw'
import Timer from '@lucide/svelte/icons/timer'
import Download from '@lucide/svelte/icons/download'
import EyeOff from '@lucide/svelte/icons/eye-off'
import Eye from '@lucide/svelte/icons/eye'

export const NOMS = {
  relancer: "Relancer l'analyse",
  relancer_plus: 'Relancer avec plus de temps',
  retelecharger: 'Retélécharger (Radarr)',
  ignorer: 'Ignorer',
  ne_plus_ignorer: 'Ne plus ignorer',
}
const ICONES = { relancer: RotateCcw, relancer_plus: Timer, retelecharger: Download, ignorer: EyeOff, ne_plus_ignorer: Eye }
// Même règle que app/fiche.py (ORDRE_ECHEC) : « Ignorer » toujours dernier
const ORDRE = {
  delai: ['relancer_plus', 'relancer', 'retelecharger'],
  illisible: ['retelecharger', 'relancer'],
  autre: ['relancer', 'relancer_plus', 'retelecharger'],
}

/** Les gestes qui se montrent en icônes (tout sauf les verdicts), dans l'ordre du serveur ou, à défaut, celui de la cause. */
export function gestesDe(film) {
  let liste = Array.isArray(film?.gestes) ? film.gestes.filter((g) => !String(g.id).startsWith('verdict')) : null
  if (!liste) {
    const ids = film?.etat === 'echec' ? ORDRE[film?.echec?.cause] ?? ORDRE.autre : []
    liste = [...ids, film?.ignore ? 'ne_plus_ignorer' : 'ignorer'].map((id) => ({ id, nom: NOMS[id], ecrit: id === 'retelecharger' }))
  }
  return liste.map((g) => ({ id: g.id, nom: g.nom || NOMS[g.id], icone: ICONES[g.id] ?? RotateCcw, ecrit: !!g.ecrit }))
}
