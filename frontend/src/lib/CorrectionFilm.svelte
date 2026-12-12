<script>
  // Geste du palier 2 sur la fiche d'un film (avenant 0.2.0 § C) :
  // - « à corriger » : « Corriger… » ouvre la confirmation (taille, durée estimée, place libre) ou dit pourquoi c'est
  //   refusé ; « Corriger maintenant » lance la correction (un seul bouton plein dans le bloc) ;
  // - « corrigé » : « Vu au projecteur » (10 films vus = condition du palier 3).
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import { dureeMinutes, go } from '$lib/format.js'

  let { film, onchange = () => {}, ondeconnecte = () => {} } = $props()

  let ouvert = $state(false)
  let info = $state(null)          // { possible, refus, taille, minutes, libre, signature }
  let message = $state('')
  let attente = $state(false)

  async function ouvrir() {
    ouvert = true
    info = null
    message = ''
    try {
      info = await api.get(`/api/films/${film.id}/correction`)
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
  }

  async function lancer() {
    attente = true
    try {
      const r = await api.post(`/api/films/${film.id}/corriger`, { signature: info.signature })
      message = `Correction lancée : environ ${dureeMinutes(r.minutes)}. Suivi dans la Salle.`
      info = null
      onchange()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
    attente = false
  }

  async function vu() {
    attente = true
    try {
      const r = await api.post(`/api/films/${film.id}/vu`)
      message = `Noté : ${r.vus} / 10 films vus au projecteur.`
      onchange()
    } catch (err) {
      message = err.message
    }
    attente = false
  }
</script>

{#if film.etat === 'a_corriger'}
  {#if !ouvert}
    <div><Button variant="outline" size="lg" class="h-11 px-4" onclick={ouvrir}>Corriger…</Button></div>
  {:else}
    <div class="flex min-w-0 flex-col gap-2 rounded-xl border p-3" role="group" aria-label="Corriger {film.titre}">
      {#if info && info.possible}
        <p class="text-sm">
          Remettre la zone utile à zéro, sans réencodage : {go(info.taille)} Go, environ {dureeMinutes(info.minutes)}
          {#if info.libre !== null}, {go(info.libre)} Go libres{/if}. L'original part dans la corbeille #recycle du dossier des films.
        </p>
        <div class="flex flex-wrap gap-2">
          <Button size="lg" class="h-11 px-4" onclick={lancer} disabled={attente}>Corriger maintenant</Button>
          <Button variant="outline" size="lg" class="h-11 px-4" onclick={() => (ouvert = false)}>Annuler</Button>
        </div>
      {:else if info}
        <ul class="list-disc pl-5 text-sm text-muted-foreground" aria-label="Correction impossible">
          {#each info.refus as r}<li>{r}</li>{/each}
        </ul>
        <div><Button variant="outline" size="lg" class="h-11 px-4" onclick={() => (ouvert = false)}>Fermer</Button></div>
      {:else if !message}
        <p class="text-sm text-muted-foreground" role="status">Vérifications…</p>
      {/if}
      {#if message}<p class="text-sm" role="status">{message}</p>{/if}
    </div>
  {/if}
{:else if film.etat === 'corrige'}
  {#if film.vu_projecteur}
    <p class="text-sm text-muted-foreground">Vu au projecteur.</p>
  {:else}
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="outline" size="lg" class="h-11 px-4" onclick={vu} disabled={attente}>Vu au projecteur</Button>
      {#if message}<p class="text-sm" role="status">{message}</p>{/if}
    </div>
  {/if}
{/if}
