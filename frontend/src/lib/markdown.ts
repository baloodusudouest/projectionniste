// Markdown minimal pour le changelog (socle 0.17.0, format.md § 8 « Routes ») : titres, listes, gras, code, liens.
// Le résultat n'est PAS du HTML : ce sont des blocs et des morceaux de texte que Svelte écrit lui-même (échappés
// d'office). Aucun `{@html}` n'est jamais employé sur ce texte. Tout ce qui n'est pas reconnu reste du texte brut ;
// un lien n'est gardé que s'il va vers http(s), un mailto ou une adresse de l'appli (« #/… », « /… ») : jamais
// `javascript:` ni `data:`.

export type Morceau =
  | { t: 'texte'; v: string }
  | { t: 'gras'; enfants: Morceau[] }
  | { t: 'code'; v: string }
  | { t: 'lien'; v: string; href: string }

export type Bloc =
  | { t: 'titre'; niveau: 2 | 3 | 4; morceaux: Morceau[] }
  | { t: 'liste'; elements: { niveau: number; morceaux: Morceau[] }[] }
  | { t: 'paragraphe'; morceaux: Morceau[] }
  | { t: 'code'; v: string }

const SUR = /^(https?:\/\/|mailto:|#\/|\/(?![\/\\]))/i

export function lienSur(href: string): boolean {
  const h = href.trim()
  // « /\ » et « \ » : certains navigateurs les lisent comme « // » (adresse d'un autre site) ; pas de caractère de commande
  if (/[\\\u0000-\u001f\u007f]/.test(h)) return false
  return SUR.test(h)
}

/** Morceaux d'une ligne : `code`, **gras** (qui peut contenir du code), [texte](adresse). */
export function morceaux(ligne: string): Morceau[] {
  const sortie: Morceau[] = []
  const re = /(`[^`\n]+`)|(\*\*(?=\S)(.+?)(?<=\S)\*\*)|(\[([^\]\n]+)\]\(([^)\s]+)\))/g
  let fin = 0
  for (let m = re.exec(ligne); m; m = re.exec(ligne)) {
    if (m.index > fin) sortie.push({ t: 'texte', v: ligne.slice(fin, m.index) })
    if (m[1]) sortie.push({ t: 'code', v: m[1].slice(1, -1) })
    else if (m[2]) sortie.push({ t: 'gras', enfants: morceaux(m[3]) })
    else if (lienSur(m[6])) sortie.push({ t: 'lien', v: m[5], href: m[6] })
    else sortie.push({ t: 'texte', v: m[5] })                  // lien douteux : seulement son texte
    fin = m.index + m[0].length
  }
  if (fin < ligne.length) sortie.push({ t: 'texte', v: ligne.slice(fin) })
  return sortie
}

export function blocs(source: string): Bloc[] {
  const sortie: Bloc[] = []
  const lignes = String(source ?? '').replace(/\r\n?/g, '\n').split('\n')
  let paragraphe: string[] = []
  let liste: { niveau: number; morceaux: Morceau[] }[] | null = null
  let code: string[] | null = null

  const vider = () => {
    if (paragraphe.length) sortie.push({ t: 'paragraphe', morceaux: morceaux(paragraphe.join(' ')) })
    paragraphe = []
    if (liste) sortie.push({ t: 'liste', elements: liste })
    liste = null
  }

  for (const brute of lignes) {
    if (code !== null) {
      if (/^\s*```/.test(brute)) { sortie.push({ t: 'code', v: code.join('\n') }); code = null }
      else code.push(brute)
      continue
    }
    if (/^\s*```/.test(brute)) { vider(); code = []; continue }
    const titre = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(brute)
    if (titre) {
      vider()
      const niveau = Math.min(4, Math.max(2, titre[1].length)) as 2 | 3 | 4     // un seul niveau 1 : le nom de la version, ailleurs
      sortie.push({ t: 'titre', niveau, morceaux: morceaux(titre[2]) })
      continue
    }
    const puce = /^(\s*)[-*+]\s+(.*)$/.exec(brute)
    if (puce) {
      if (paragraphe.length) { sortie.push({ t: 'paragraphe', morceaux: morceaux(paragraphe.join(' ')) }); paragraphe = [] }
      liste ??= []
      liste.push({ niveau: Math.min(2, Math.floor(puce[1].replace(/\t/g, '  ').length / 2)), morceaux: morceaux(puce[2]) })
      continue
    }
    if (!brute.trim()) { vider(); continue }
    if (liste && /^\s{2,}\S/.test(brute)) {                      // suite d'une puce
      const dernier = liste[liste.length - 1]
      dernier.morceaux = [...dernier.morceaux, { t: 'texte', v: ' ' }, ...morceaux(brute.trim())]
      continue
    }
    if (liste) vider()
    paragraphe.push(brute.trim())
  }
  if (code !== null) sortie.push({ t: 'code', v: code.join('\n') })
  vider()
  return sortie
}
