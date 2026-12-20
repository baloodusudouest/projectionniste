<script>
  // Verdict sur un film « à vérifier » (décision du 20/12/2026), après l'avoir regardé au Valerion :
  //  - « Bon » : pas de bande ; le film sort d'À traiter (famille Valider) ;
  //  - « Bande visible » : le film reste dans À traiter, signalé « non corrigeable par l'appli ».
  // Le geste est journalisé et s'annule depuis le Journal (Réglages). Permis en lecture seule : il n'écrit que chez l'appli.
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import { titreDe } from '$lib/format.js'
  import { rafraichir } from '$lib/rafraichir.svelte.js'
  import { annoncer } from '$lib/annonce.svelte.js'

  let { film, compact = false, onchange = () => {}, ondeconnecte = () => {} } = $props()
  const titre = $derived(titreDe(film))

  let message = $state('')
  let occupe = $state(false)

  async function noter(verdict) {
    occupe = true
    message = ''
    try {
      await api.post(`/api/films/${film.id}/verdict`, { verdict, signature: film.signature })
      annoncer(verdict === 'bon'
        ? 'Noté : pas de bande. Le film sort d\'À traiter.'
        : 'Noté : bande visible. Le film reste dans À traiter, signalé comme non corrigeable.')
      rafraichir()
      onchange()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else {
        // 409 : le fichier a changé depuis l'affichage ; on montre la phrase du serveur et on relit
        message = err.message
        rafraichir()
        onchange()
      }
    }
    occupe = false
  }
</script>

<div class="flex min-w-0 flex-col gap-1.5 {compact ? 'items-end' : 'items-start'}">
  <div class="flex flex-wrap gap-2" role="group" aria-label="Verdict : {titre}">
    <Button variant="valider" onclick={() => noter('bon')} disabled={occupe} aria-label="Bon : {titre}">Bon</Button>
    {#if film.verdict !== 'bande'}
      <Button variant="outline" onclick={() => noter('bande')} disabled={occupe} aria-label="Bande visible : {titre}">Bande visible</Button>
    {/if}
  </div>
  {#if message}<p class="min-w-0 text-secondaire" role="status">{message}</p>{/if}
</div>
