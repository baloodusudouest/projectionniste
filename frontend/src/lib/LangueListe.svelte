<script>
  // « Langue » (0.3.0), liste de la tuile ouverte dans « À traiter » : imports écartés pour VFQ seul, signalements,
  // VFQ du stock, équipes à exclure. Les tuiles et leurs nombres sont dans l'écran « À traiter » (0.7.0) ; ici, seulement
  // la liste : GET /api/langue (propositions), /api/langue/controles, /api/langue/stock ; relue toutes les 20 s.
  //   tuile : « ecarte » | « signale » | « stock » | « equipes »
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import Repliable from '$lib/components/Repliable.svelte'
  import Vide from '$lib/components/Vide.svelte'
  import { dateCourte } from '$lib/dates.ts'
  import { nombre, titreAffiche } from '$lib/format.js'
  import { rafraichir } from '$lib/rafraichir.svelte.js'

  let { tuile, nom = '', lectureSeule = false, ondeconnecte = () => {} } = $props()

  let liste = $state([])
  let charge = $state(false)
  let erreur = $state('')
  let message = $state('')
  let envoi = $state('')

  async function lire() {
    try {
      if (tuile === 'stock') liste = (await api.get('/api/langue/stock?etat=vfq')).films
      else if (tuile === 'ecarte') liste = (await api.get('/api/langue/controles?action=ecarte')).controles
      else if (tuile === 'signale') {
        const [s, e] = await Promise.all([api.get('/api/langue/controles?action=signale'), api.get('/api/langue/controles?action=echec')])
        liste = [...s.controles, ...e.controles].sort((a, b) => b.id - a.id)
      } else liste = (await api.get('/api/langue')).propositions
      charge = true
      erreur = ''
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else erreur = err.message
    }
  }

  async function exclure(equipe) {
    envoi = equipe
    message = ''
    try {
      await api.post('/api/langue/equipes/exclure', { equipe })
      message = `« ${equipe} » est exclue du format MULTi présumé VFF dans Radarr.`
      rafraichir()
      await lire()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    } finally {
      envoi = ''
    }
  }

  onMount(() => {
    lire()
    const id = setInterval(lire, 20000)
    return () => clearInterval(id)
  })
</script>

{#if erreur && !charge}
  <p class="rounded-xl border border-destructive/40 p-4 text-secondaire text-destructive" role="alert">Lecture impossible : {erreur}</p>
{:else if charge && liste.length === 0}
  <Vide ton="calme" titre="Rien ici." />
{:else if charge}
  {#if message}<p class="mb-3 rounded-xl border p-3 text-secondaire" role="status">{message}</p>{/if}
  <Repliable titre={nom} nombre={liste.length}>
    {#if tuile === 'equipes'}
      <ul class="flex flex-col divide-y overflow-hidden rounded-2xl" aria-label="Équipes proposées">
        {#each liste as e (e.equipe)}
          <li class="flex min-w-0 flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div class="min-w-0">
              <p class="break-words font-medium">{e.equipe}</p>
              <p class="text-secondaire text-muted-foreground">{nombre(e.sorties)} sorties québécoises écartées · dernière {dateCourte(e.dernier)}</p>
            </div>
            <Button variant="outline" onclick={() => exclure(e.equipe)} disabled={lectureSeule || envoi !== ''}>
              {envoi === e.equipe ? 'Exclusion…' : 'Exclure dans Radarr'}
            </Button>
          </li>
        {/each}
      </ul>
    {:else if tuile === 'stock'}
      <ul class="flex flex-col divide-y overflow-hidden rounded-2xl" aria-label="Films du stock en VFQ">
        {#each liste as f (f.id)}
          <li class="flex min-w-0 flex-col gap-1 px-4 py-3">
            <a href={'#/film/' + f.id} class="min-w-0 break-words font-medium hover:text-app-texte">{f.titre_affiche ?? titreAffiche(f.titre)}</a>
            {#each f.raisons as r}<p class="text-secondaire text-muted-foreground">{r}</p>{/each}
          </li>
        {/each}
      </ul>
    {:else}
      <ul class="flex flex-col divide-y overflow-hidden rounded-2xl" aria-label="Contrôles d'import">
        {#each liste as c (c.id)}
          <li class="flex min-w-0 flex-col gap-1 px-4 py-3">
            <div class="flex min-w-0 items-start justify-between gap-3">
              <p class="min-w-0 break-words font-medium">{titreAffiche(c.titre)}</p>
              <span class="shrink-0 text-secondaire text-muted-foreground">{dateCourte(c.fini_le || c.recu_le)}</span>
            </div>
            <p class="text-secondaire">{c.message}</p>
          </li>
        {/each}
      </ul>
    {/if}
  </Repliable>
{/if}
