<script>
  // Geste du palier 2 sur un film (avenant 0.2.0 § C), dans la fiche du film et sur la ligne de « À corriger » :
  // - « à corriger » : « Corriger… » ouvre la confirmation (taille, durée estimée, place libre) ou dit pourquoi c'est
  //   refusé ; « Corriger maintenant » lance la correction (un seul bouton plein dans le bloc) ;
  // - « corrigé » : « Vu au projecteur » (10 films vus = condition du palier 3).
  // 0.5.0 (file de corrections) : quand une correction tourne ou que la file n'est pas vide (`occupe`), le bouton dit
  // « Ajouter à la file » et ajoute le film sans confirmation ; un film déjà dans la file montre sa position et
  // « Retirer de la file » (geste qui retire : appui maintenu ou deux temps, BoutonMaintenu). Le serveur refait tous les
  // contrôles (signature, origine de la demande). 0.7.0 : la signature est lue à l'ouverture (GET …/correction),
  // jamais portée par la ligne ; boutons du socle, une seule hauteur.
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import BoutonMaintenu from '$lib/components/BoutonMaintenu.svelte'
  import { dureeMinutes, go, titreDe } from '$lib/format.js'
  import { rafraichir } from '$lib/rafraichir.svelte.js'

  let { film, occupe = false, onchange = () => {}, ondeconnecte = () => {} } = $props()
  const titre = $derived(titreDe(film))
  const enFile = $derived(film.file_position ? `En file, position ${film.file_position}.` : film.en_file ? 'En file.' : '')

  let ouvert = $state(false)
  let info = $state(null)          // { possible, refus, taille, minutes, libre, signature, occupe }
  let message = $state('')
  let attente = $state(false)

  async function lireInfo() {
    try {
      info = await api.get(`/api/films/${film.id}/correction`)
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
  }

  async function ouvrir() {
    ouvert = true
    info = null
    message = ''
    await lireInfo()
  }

  async function lancer(signature) {
    attente = true
    try {
      const r = await api.post(`/api/films/${film.id}/corriger`, { signature })
      message = r.en_file
        ? `Ajouté à la file, position ${r.position}. Suivi dans la Salle.`
        : `Correction lancée : environ ${dureeMinutes(r.minutes)}. Suivi dans la Salle.`
      info = null
      ouvert = false
      rafraichir()
      onchange()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
    attente = false
  }

  // Sans confirmation : on lit d'abord la signature du fichier (refus lisibles : lecture seule, place, plus « à corriger »)
  async function ajouterALaFile() {
    message = ''
    attente = true
    await lireInfo()
    attente = false
    if (info?.possible) await lancer(info.signature)
    else if (info) { ouvert = true }
  }

  async function retirer() {
    attente = true
    try {
      await api.post(`/api/file/${film.id}/retirer`)
      message = 'Retiré de la file.'
      rafraichir()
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
      rafraichir()
      onchange()
    } catch (err) {
      message = err.message
    }
    attente = false
  }
</script>

{#if film.etat === 'a_corriger'}
  {#if enFile}
    <div class="flex flex-wrap items-center gap-3">
      <p class="text-secondaire">{enFile}</p>
      <BoutonMaintenu forme="bouton" nom="Retirer de la file" disabled={attente} onconfirme={retirer} />
      {#if message}<p class="min-w-0 text-secondaire" role="status">{message}</p>{/if}
    </div>
  {:else if !ouvert && occupe}
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="outline" onclick={ajouterALaFile} disabled={attente} aria-label="Ajouter à la file : {titre}">Ajouter à la file</Button>
      {#if message}<p class="min-w-0 text-secondaire" role="status">{message}</p>{/if}
    </div>
  {:else if !ouvert}
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="outline" onclick={ouvrir} aria-label="Corriger : {titre}">Corriger…</Button>
      {#if message}<p class="min-w-0 text-secondaire" role="status">{message}</p>{/if}
    </div>
  {:else}
    <div class="flex min-w-0 flex-col gap-2 rounded-xl border p-3" role="group" aria-label="Corriger {titre}">
      {#if info && info.possible}
        <p class="text-secondaire">
          Remettre la zone utile à zéro, sans réencodage : {go(info.taille)} Go, environ {dureeMinutes(info.minutes)}
          {#if info.libre !== null}, {go(info.libre)} Go libres{/if}. L'original part dans la corbeille du dossier des films.
        </p>
        <div class="flex flex-wrap gap-2">
          <Button onclick={() => lancer(info.signature)} disabled={attente}>
            {info.occupe ? 'Ajouter à la file' : 'Corriger maintenant'}
          </Button>
          <Button variant="outline" onclick={() => (ouvert = false)}>Fermer</Button>
        </div>
      {:else if info}
        <ul class="list-disc pl-5 text-secondaire text-muted-foreground" aria-label="Correction impossible">
          {#each info.refus as r}<li>{r}</li>{/each}
        </ul>
        <div><Button variant="outline" onclick={() => (ouvert = false)}>Fermer</Button></div>
      {:else if !message}
        <p class="text-secondaire text-muted-foreground" role="status">Vérifications…</p>
      {/if}
      {#if message}<p class="text-secondaire" role="status">{message}</p>{/if}
    </div>
  {/if}
{:else if film.etat === 'corrige'}
  {#if film.vu_projecteur}
    <p class="text-secondaire text-muted-foreground">Vu au projecteur.</p>
  {:else}
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="outline" onclick={vu} disabled={attente}>Vu au projecteur</Button>
      {#if message}<p class="text-secondaire" role="status">{message}</p>{/if}
    </div>
  {/if}
{/if}
