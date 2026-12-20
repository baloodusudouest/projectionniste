// Annonce d'un geste réussi (« Film ignoré… », « Noté : pas de bande. ») : la ligne qui l'a fait peut avoir quitté la liste
// (un film ignoré, un verdict « bon » sortent d'À traiter), donc la phrase ne vit pas dans la ligne mais dans un message
// posé au bas de l'écran (role="status"), qui s'efface seul.
export const annonce = $state({ texte: '', n: 0 })
let minuteur
export function annoncer(texte, duree = 7000) {
  annonce.texte = texte
  annonce.n += 1
  clearTimeout(minuteur)
  minuteur = setTimeout(() => { annonce.texte = '' }, duree)
}
