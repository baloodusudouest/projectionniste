// Signal de rafraîchissement commun : un geste (verdict, relance, ajout à la file…) change ce que montrent la liste, le
// compteur du rail et la fiche. Chacun lit `maj.n` dans un $effect et relit ses données quand il change.
export const maj = $state({ n: 0 })
export const rafraichir = () => { maj.n += 1 }
