<script>
  // Geste du palier 2 sur la fiche d'un film (avenant 0.2.0 § C) :
  // - « à corriger » : « Corriger… » ouvre la confirmation (taille, durée estimée, place libre) ou dit pourquoi c'est
  //   refusé ; « Corriger maintenant » lance la correction (un seul bouton plein dans le bloc) ;
  // - « corrigé » : « Vu au projecteur » (10 films vus = condition du palier 3).
  // 0.5.0 (file de corrections) : quand une correction tourne ou que la file n'est pas vide (`occupe`), le bouton dit
  // « Ajouter à la file » et ajoute le film sans confirmation ; un film déjà dans la file montre sa position et
  // « Retirer ». Le serveur refait tous les contrôles (signature, origine de la demande).
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import { dureeMinutes, go } from '$lib/format.js'

  let { film, occupe = false, onchange = () => {}, ondeconnecte = () => {} } = $props()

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

  async function lancer(signature) {
    attente = true
    try {
      const r = await api.post(`/api/films/${film.id}/corriger`, { signature })
      message = r.en_file
        ? `Ajouté à la file, position ${r.position}. Suivi dans la Salle.`
        : `Correction lancée : environ ${dureeMinutes(r.minutes)}. Suivi dans la Salle.`
      info = null
      onchange()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
    attente = false
  }

  async function ajouterALaFile() {
    ouvert = false
    message = ''
    await lancer(film.signature)
  }

  async function retirer() {
    attente = true
    try {
      await api.post(`/api/file/${film.id}/retirer`)
      message = 'Retiré de la file.'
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
  {#if film.file_position}
    <div class="flex flex-wrap items-center gap-3">
      <p class="text-sm">En file, position {film.file_position}.</p>
      <Button variant="outline" size="lg" class="h-11 px-4" onclick={retirer} disabled={attente}>Retirer de la file</Button>
    </div>
  {:else if !ouvert && occupe}
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="outline" size="lg" class="h-11 px-4" onclick={ajouterALaFile} disabled={attente}>Ajouter à la file</Button>
      {#if message}<p class="min-w-0 text-sm" role="status">{message}</p>{/if}
    </div>
  {:else if !ouvert}
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="outline" size="lg" class="h-11 px-4" onclick={ouvrir}>Corriger…</Button>
      {#if message}<p class="min-w-0 text-sm" role="status">{message}</p>{/if}
    </div>
  {:else}
    <div class="flex min-w-0 flex-col gap-2 rounded-xl border p-3" role="group" aria-label="Corriger {film.titre}">
      {#if info && info.possible}
        <p class="text-sm">
          Remettre la zone utile à zéro, sans réencodage : {go(info.taille)} Go, environ {dureeMinutes(info.minutes)}
          {#if info.libre !== null}, {go(info.libre)} Go libres{/if}. L'original part dans la corbeille #recycle du dossier des films.
        </p>
        <div class="flex flex-wrap gap-2">
          <Button size="lg" class="h-11 px-4" onclick={() => lancer(info.signature)} disabled={attente}>
            {info.occupe ? 'Ajouter à la file' : 'Corriger maintenant'}
          </Button>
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
