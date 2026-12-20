// Appels à l'API du socle. Une réponse 401 renvoie à l'écran de connexion.
// 0.13.0 : `champ` vient du serveur quand l'erreur porte sur un champ du formulaire ({"detail": …, "champ": "date"}) ;
// l'écran l'écrit alors sous ce champ (composant Champ, prop `erreur`) au lieu d'un message général.
export class ErreurApi extends Error {
  constructor(message, statut, champ = null) {
    super(message)
    this.statut = statut
    this.champ = champ
  }
}

async function appel(methode, chemin, corps) {
  const r = await fetch(chemin, {
    method: methode,
    headers: corps ? { 'Content-Type': 'application/json' } : undefined,
    body: corps ? JSON.stringify(corps) : undefined,
    credentials: 'same-origin',
  })
  let donnees = null
  try { donnees = await r.json() } catch { /* réponse sans contenu */ }
  if (!r.ok) throw new ErreurApi(donnees?.detail || `Le serveur a répondu ${r.status}.`, r.status, donnees?.champ ?? null)
  return donnees
}

export const api = {
  get: (chemin) => appel('GET', chemin),
  post: (chemin, corps) => appel('POST', chemin, corps ?? {}),
  put: (chemin, corps) => appel('PUT', chemin, corps ?? {}),
}
