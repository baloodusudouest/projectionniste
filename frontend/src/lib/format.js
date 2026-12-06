// Mises en forme communes aux écrans (français).
const OCTETS_PAR_GO = 1024 ** 3

export const go = (octets) => (octets / OCTETS_PAR_GO).toLocaleString('fr-FR', { maximumFractionDigits: 1 })

export function dureeMinutes(minutes) {
  if (!minutes) return '0 min'
  const h = Math.floor(minutes / 60), m = minutes % 60
  if (!h) return `${m} min`
  return m ? `${h} h ${String(m).padStart(2, '0')}` : `${h} h`
}

export const nombre = (n) => (n ?? 0).toLocaleString('fr-FR')

export function dateCourte(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

export const pluriel = (n, un, plusieurs) => (n > 1 ? plusieurs : un)
