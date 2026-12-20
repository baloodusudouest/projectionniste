<script>
  // Gestes sur un film (format.md § 11 « Relancer un échec »), en icônes de ligne (`IconesLigne`) : pour un échec d'analyse,
  // Relancer l'analyse, Relancer avec plus de temps, Retélécharger (Radarr), Ignorer, dans l'ordre que le serveur
  // donne selon la cause ; pour un film à vérifier, Ignorer seulement (les verdicts sont dans VerdictFilm). « Retélécharger » écrit chez Radarr (recherche d'un remplaçant, rien n'est supprimé) : coupé en
  // lecture seule, avec la phrase commune dessous. Le résultat de chaque geste s'écrit sous la rangée.
  import { api } from '$lib/api.js'
  import IconesLigne from '$lib/components/IconesLigne.svelte'
  import { gestesDe } from '$lib/gestes.js'
  import { rafraichir } from '$lib/rafraichir.svelte.js'
  import { annoncer } from '$lib/annonce.svelte.js'

  let { film, lectureSeule = false, phrase = true, onchange = () => {}, ondeconnecte = () => {} } = $props()

  let message = $state('')
  let occupe = $state(false)

  async function faire(type) {
    occupe = true
    message = ''
    annoncer('')
    try {
      if (type === 'relancer') {
        await api.post(`/api/films/${film.id}/relancer`, { plus_de_temps: false })
        annoncer("L'analyse repart : le film est remis en file.")
      } else if (type === 'relancer_plus') {
        await api.post(`/api/films/${film.id}/relancer`, { plus_de_temps: true })
        annoncer("L'analyse repart avec trois fois plus de temps.")
      } else if (type === 'retelecharger') {
        const r = await api.post(`/api/films/${film.id}/retelecharger`)
        annoncer(r.message || 'Recherche de remplacement lancée dans Radarr. Rien n\'est supprimé.')
      } else {
        const rendre = type === 'ne_plus_ignorer'
        await api.post(`/api/films/${film.id}/ignorer`, { ignore: !rendre })
        annoncer(rendre ? 'Le film compte de nouveau dans À traiter.' : 'Film ignoré : il ne compte plus dans À traiter. Tu peux annuler dans le Journal (Réglages).')
      }
      rafraichir()
      onchange()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
    occupe = false
  }

  const actions = $derived(
    gestesDe(film).map((g) => ({
      id: g.id,
      nom: g.nom,
      icone: g.icone,
      disabled: occupe || (g.ecrit && lectureSeule),
      onclick: () => faire(g.id),
    })),
  )
  const coupe = $derived(lectureSeule && gestesDe(film).some((g) => g.ecrit))
</script>

<div class="flex min-w-0 flex-col items-end gap-1">
  <IconesLigne {actions} etiquette="Gestes sur ce film" />
  {#if coupe && phrase}<p class="text-secondaire text-muted-foreground" data-lecture-seule>Retélécharger : lecture seule, rien n'est écrit dans Radarr.</p>{/if}
  {#if message}<p class="min-w-0 text-secondaire" role="status">{message}</p>{/if}
</div>
