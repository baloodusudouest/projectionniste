// Dates et durées affichées (socle 0.17.0, format.md § 11) : « 20 déc. 2026 », « 20 déc. 2026, 11:06 ».
// Le format est construit à la main : il ne dépend pas de la version d'ICU du navigateur (Intl varie d'un
// appareil à l'autre : « déc. », « déc » ou « décembre » selon le moteur). Aucun appel à Intl ici.
// Jamais de date au format machine (2026-12-05) ni courte (30/11/26) à l'écran.
// Un jour seul (« 2026-12-20 ») est lu tel quel. Un INSTANT (avec heure et fuseau) est montré à l'heure de l'appareil
// qui affiche : le même instant peut donc s'écrire « 11:06 » à Paris et « 05:06 » ailleurs. Une date illisible ou
// impossible (31 février) donne une chaîne vide, jamais « Invalid Date » ni un autre jour.

const MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']
const MOIS_LONGS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']

const SEUL_JOUR = /^(\d{4})-(\d{2})-(\d{2})$/

type Entree = string | number | Date | null | undefined

/** Un jour sans heure (« 2026-12-20 ») est lu tel quel, sans décalage de fuseau. */
function jourSeul(iso: Entree): { a: number; m: number; j: number } | null {
  if (typeof iso !== 'string') return null
  const t = SEUL_JOUR.exec(iso.trim())
  if (!t) return null
  const a = Number(t[1]), m = Number(t[2]), j = Number(t[3])
  const d = new Date(Date.UTC(a, m - 1, j))                  // « 31 février » n'existe pas : le jour déborderait sur mars
  if (m < 1 || m > 12 || d.getUTCFullYear() !== a || d.getUTCMonth() !== m - 1 || d.getUTCDate() !== j) return null
  return { a, m, j }
}

function lire(iso: Entree): Date | null {
  if (iso === null || iso === undefined || iso === '') return null
  const d = iso instanceof Date ? iso : new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d
}

const deux = (n: number) => String(n).padStart(2, '0')

/** « 20 déc. 2026 ». Date illisible : chaîne vide (jamais « Invalid Date »). */
export function dateCourte(iso: Entree): string {
  const s = jourSeul(iso)
  if (s) return `${s.j} ${MOIS[s.m - 1]} ${s.a}`
  if (typeof iso === 'string' && SEUL_JOUR.test(iso.trim())) return ''     // « 2026-02-31 » : impossible, jamais « 3 mars »
  const d = lire(iso)
  if (!d) return ''
  return `${d.getDate()} ${MOIS[d.getMonth()]} ${d.getFullYear()}`
}

/** « 20 déc. 2026, 11:06 » (heure de l'appareil). Un jour sans heure donne seulement la date. */
export function dateHeure(iso: Entree): string {
  if (typeof iso === 'string' && SEUL_JOUR.test(iso.trim())) return dateCourte(iso)
  const d = lire(iso)
  if (!d) return ''
  return `${dateCourte(d)}, ${deux(d.getHours())}:${deux(d.getMinutes())}`
}

/**
 * « il y a 15 s », « il y a 3 min », « il y a 2 h » : seulement pour moins de 24 h (état d'un service, d'une
 * vérification). Au-delà, ou pour une date future, ou illisible : chaîne vide, l'appelant écrit dateHeure().
 * Moins de 5 s (ou une horloge en avance de quelques secondes) : « à l'instant ».
 */
export function ilYA(iso: Entree, maintenant: Entree = new Date()): string {
  const d = lire(iso)
  const n = lire(maintenant)
  if (!d || !n) return ''
  const s = Math.floor((n.getTime() - d.getTime()) / 1000)
  if (s < -60) return ''                       // vraiment dans le futur : pas un « il y a »
  if (s < 5) return "à l'instant"
  if (s < 60) return `il y a ${s} s`
  if (s < 3600) return `il y a ${Math.floor(s / 60)} min`
  if (s < 86400) return `il y a ${Math.floor(s / 3600)} h`
  return ''
}

/** Relatif si moins de 24 h, sinon date et heure : pour un état qui vieillit (« Vérifié il y a 3 min »). */
export function ilYAOuDate(iso: Entree, maintenant: Entree = new Date()): string {
  return ilYA(iso, maintenant) || dateHeure(iso)
}

/** Nombre de nuits entre l'arrivée et le départ (jours calendaires, sans effet des changements d'heure). */
export function nuits(arrivee: Entree, depart: Entree): number {
  const a = jourSeul(arrivee) ?? (() => { const d = lire(arrivee); return d ? { a: d.getFullYear(), m: d.getMonth() + 1, j: d.getDate() } : null })()
  const b = jourSeul(depart) ?? (() => { const d = lire(depart); return d ? { a: d.getFullYear(), m: d.getMonth() + 1, j: d.getDate() } : null })()
  if (!a || !b) return 0
  const jours = (Date.UTC(b.a, b.m - 1, b.j) - Date.UTC(a.a, a.m - 1, a.j)) / 86400000
  return Math.max(0, Math.round(jours))
}

/** « 1 nuit », « 3 nuits ». */
export function libelleNuits(n: number): string {
  return `${n} nuit${n > 1 ? 's' : ''}`
}

/**
 * Remet en forme une date déjà écrite en toutes lettres (« 20 décembre 2026 », telle que le CHANGELOG la donne)
 * ou en ISO ; tout autre texte est rendu tel quel.
 */
export function dateLisible(texte: string): string {
  const t = (texte || '').trim()
  if (/^\d{4}-\d{2}-\d{2}/.test(t)) return dateCourte(t)
  const m = /^(\d{1,2})(?:er)?\s+([a-zéûè]+)\s+(\d{4})$/i.exec(t)
  if (m) {
    const i = MOIS_LONGS.indexOf(m[2].toLowerCase())
    if (i >= 0) return `${Number(m[1])} ${MOIS[i]} ${m[3]}`
  }
  return t
}
