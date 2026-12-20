// Mises en forme communes aux écrans (français). Les dates passent par `lib/dates.ts` (dateCourte, dateHeure, ilYA) : jamais ici.
const OCTETS_PAR_GO = 1024 ** 3

export const go = (octets) => (octets / OCTETS_PAR_GO).toLocaleString('fr-FR', { maximumFractionDigits: 1 })

export function dureeMinutes(minutes) {
  if (!minutes) return '0 min'
  const h = Math.floor(minutes / 60), m = minutes % 60
  if (!h) return `${m} min`
  return m ? `${h} h ${String(m).padStart(2, '0')}` : `${h} h`
}

export const nombre = (n) => (n ?? 0).toLocaleString('fr-FR')

export const pluriel = (n, un, plusieurs) => (n > 1 ? plusieurs : un)

// Titre à l'écran : « Titre (année) », jamais l'identifiant IMDb (seule la fiche du film le montre). Le serveur donne
// `titre_affiche` ; ce repli retire « (tt1234567) », « {imdb-tt1234567} » et « [tt1234567] » quand une réponse n'en porte pas
// (film de la file, film en cours d'analyse).
export function titreAffiche(titre) {
  return String(titre ?? '').replace(/\s*[[{(]\s*(?:imdb-)?tt\d{5,}\s*[\]})]/gi, '').replace(/\s{2,}/g, ' ').trim()
}
export const titreDe = (x) => x?.titre_affiche ?? titreAffiche(x?.titre)
