<script>
  // « Langue » (0.3.0) dans À traiter : imports écartés pour VFQ seul, signalements, VFQ du stock, équipes à exclure.
  // GET /api/langue (compteurs, propositions), /api/langue/controles, /api/langue/stock ; relus toutes les 20 s.
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import Repliable from '$lib/components/Repliable.svelte'
  import { dateCourte, nombre, pluriel } from '$lib/format.js'

  let { lectureSeule = false, ondeconnecte = () => {} } = $props()

  const TUILES = [
    { id: 'ecarte', nom: 'VFQ écartés', texte: 'Imports qui n\'avaient que du québécois : sortie en liste noire chez Radarr, fichier dans sa corbeille.' },
    { id: 'signale', nom: 'À regarder', texte: 'Imports québécois non écartés (garde-fou, lecture seule, fichier introuvable) et échecs.' },
    { id: 'stock', nom: 'VFQ dans le stock', texte: 'Films déjà là qui n\'ont que du québécois : signalés seulement, jamais supprimés.' },
    { id: 'equipes', nom: 'Équipes à exclure', texte: 'Équipes prises 2 fois avec du québécois nommé « MULTi » : ton bouton les exclut dans Radarr.' },
  ]

  let langue = $state(null)
  let liste = $state([])
  // « #/a-traiter?tuile=langue-<id> » ouvre la liste de la tuile
  const voulue = new URLSearchParams(location.hash.split('?')[1] ?? '').get('tuile')
  let ouvert = $state(TUILES.find((t) => 'langue-' + t.id === voulue)?.id ?? 'ecarte')
  let erreur = $state('')
  let message = $state('')
  let envoi = $state('')

  const compte = (id) => {
    if (!langue) return 0
    if (id === 'ecarte') return langue.controles.ecarte ?? 0
    if (id === 'signale') return (langue.controles.signale ?? 0) + (langue.controles.echec ?? 0)
    if (id === 'stock') return langue.stock.vfq ?? 0
    return langue.propositions.length
  }

  async function lire() {
    try {
      langue = await api.get('/api/langue')
      if (ouvert === 'stock') liste = (await api.get('/api/langue/stock?etat=vfq')).films
      else if (ouvert === 'ecarte') liste = (await api.get('/api/langue/controles?action=ecarte')).controles
      else if (ouvert === 'signale') {
        const [s, e] = await Promise.all([api.get('/api/langue/controles?action=signale'), api.get('/api/langue/controles?action=echec')])
        liste = [...s.controles, ...e.controles].sort((a, b) => b.id - a.id)
      } else liste = langue.propositions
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
      await lire()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    } finally {
      envoi = ''
    }
  }

  $effect(() => { ouvert; liste = []; lire() })
  onMount(() => {
    const id = setInterval(lire, 20000)
    return () => clearInterval(id)
  })
</script>

<section class="mt-10" aria-label="Langue des films">
  <h2 class="mb-1 text-lg font-semibold">Langue</h2>
  <p class="mb-4 text-sm text-muted-foreground">
    Contrôle des pistes audio à chaque import de Radarr.
    {#if langue && !langue.webhook_ouvert}Le webhook de Radarr est fermé (PROJECTIONNISTE_RADARR_WEBHOOK_JETON vide).{/if}
    {#if langue && langue.stock.a_lire}Stock : {nombre(langue.stock.a_lire)} {pluriel(langue.stock.a_lire, 'film', 'films')} encore à lire.{/if}
  </p>

  {#if erreur && !langue}
    <p class="rounded-xl border border-destructive/40 p-4 text-sm text-destructive" role="alert">Lecture impossible : {erreur}</p>
  {:else}
    <div class="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4 md:gap-4" role="group" aria-label="Langue : ce qui attend">
      {#each TUILES as t}
        {@const n = compte(t.id)}
        <button
          type="button"
          id={'langue-' + t.id}
          aria-pressed={ouvert === t.id}
          aria-label="{t.nom} : {n}"
          onclick={() => (ouvert = t.id)}
          class="flex min-w-0 flex-col gap-3 rounded-2xl border bg-card p-5 text-left text-card-foreground transition-colors hover:border-foreground/30 aria-pressed:ring-2 aria-pressed:ring-ring"
        >
          <span class="flex items-baseline justify-between gap-3">
            <span class="text-base font-semibold">{t.nom}</span>
            <span class="chiffre text-4xl">{nombre(n)}</span>
          </span>
          <span class="text-sm text-muted-foreground">{t.texte}</span>
        </button>
      {/each}
    </div>

    {#if message}<p class="mt-4 rounded-xl border p-3 text-sm" role="status">{message}</p>{/if}

    <div class="mt-4">
      {#if liste.length === 0}
        <p class="rounded-xl border p-4 text-sm text-muted-foreground">Rien ici.</p>
      {:else}
        {#key ouvert}
        <Repliable titre={TUILES.find((t) => t.id === ouvert)?.nom ?? ''} nombre={liste.length}>
        {#if ouvert === 'equipes'}
        <ul class="flex flex-col divide-y overflow-hidden rounded-2xl" aria-label="Équipes proposées">
          {#each liste as e (e.equipe)}
            <li class="flex min-w-0 flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div class="min-w-0">
                <p class="break-words font-medium">{e.equipe}</p>
                <p class="text-sm text-muted-foreground">{nombre(e.sorties)} sorties québécoises écartées · dernière {dateCourte(e.dernier)}</p>
              </div>
              <Button onclick={() => exclure(e.equipe)} disabled={lectureSeule || envoi !== ''}>
                {envoi === e.equipe ? 'Exclusion…' : 'Exclure dans Radarr'}
              </Button>
            </li>
          {/each}
        </ul>
        {:else if ouvert === 'stock'}
        <ul class="flex flex-col divide-y overflow-hidden rounded-2xl" aria-label="Films du stock en VFQ">
          {#each liste as f (f.id)}
            <li class="flex min-w-0 flex-col gap-1 px-4 py-3">
              <p class="break-words font-medium">{f.titre}</p>
              <p class="truncate text-xs text-muted-foreground">{f.fichier}</p>
              {#each f.raisons as r}<p class="text-sm text-muted-foreground">{r}</p>{/each}
            </li>
          {/each}
        </ul>
        {:else}
        <ul class="flex flex-col divide-y overflow-hidden rounded-2xl" aria-label="Contrôles d'import">
          {#each liste as c (c.id)}
            <li class="flex min-w-0 flex-col gap-1 px-4 py-3">
              <div class="flex min-w-0 items-start justify-between gap-3">
                <p class="min-w-0 break-words font-medium">{c.titre}</p>
                <span class="shrink-0 text-xs text-muted-foreground">{dateCourte(c.fini_le || c.recu_le)}</span>
              </div>
              {#if c.sortie}<p class="break-all text-xs text-muted-foreground">{c.sortie}</p>{/if}
              <p class="text-sm">{c.message}</p>
            </li>
          {/each}
        </ul>
        {/if}
        </Repliable>
        {/key}
      {/if}
    </div>
  {/if}
</section>
