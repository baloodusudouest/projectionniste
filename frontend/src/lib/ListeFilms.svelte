<script>
  // Liste de films (GET /api/films) : titre, dimensions, profil, plages L5 « haut/bas », raisons, geste de correction.
  // `etat` : code d'état (ou liste séparée par des virgules) ; `q` : texte cherché ; relue toutes les 20 s.
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import EtatBadge from '$lib/EtatBadge.svelte'
  import CorrectionFilm from '$lib/CorrectionFilm.svelte'
  import { Button } from '$lib/components/ui/button/index.js'
  import { go, nombre } from '$lib/format.js'

  let { etat = '', q = '', vide = 'Aucun film.', ondeconnecte = () => {} } = $props()

  const PAS = 100
  const PLAGES_MAX = 6
  let films = $state([])
  let total = $state(0)
  let occupe = $state(false)            // 0.5.0 : une correction tourne ou la file n'est pas vide
  let limite = $state(PAS)
  let erreur = $state('')
  let charge = $state(false)
  let demande = 0                       // seule la dernière réponse demandée compte (réponses dans le désordre)

  async function lire() {
    const numero = ++demande
    try {
      const r = await api.get(`/api/films?etat=${encodeURIComponent(etat)}&q=${encodeURIComponent(q)}&limite=${limite}`)
      if (numero !== demande) return
      films = r.films
      total = r.total
      occupe = !!r.occupe
      erreur = ''
      charge = true
    } catch (err) {
      if (numero !== demande) return
      if (err.statut === 401) ondeconnecte()
      else erreur = err.message
    }
  }

  // Un changement de filtre repart de la première page
  let precedent = ''
  $effect(() => {
    const cle = etat + '|' + q
    if (cle !== precedent) { precedent = cle; limite = PAS }
    limite
    lire()
  })

  onMount(() => {
    const id = setInterval(lire, 20000)
    return () => clearInterval(id)
  })

  const dimensions = (f) => (f.largeur && f.hauteur ? `${f.largeur}×${f.hauteur}` : '')
  const plages = (f) => f.plages.slice(0, PLAGES_MAX)
  const reste = (f) => Math.max(0, f.plages.length - PLAGES_MAX)
</script>

{#if erreur}
  <p class="rounded-xl border border-destructive/40 p-4 text-sm text-destructive" role="alert">Lecture impossible : {erreur}</p>
{:else if !charge}
  <p class="text-sm text-muted-foreground" role="status">Lecture de la liste…</p>
{:else if films.length === 0}
  <p class="rounded-xl border p-4 text-sm text-muted-foreground">{vide}</p>
{:else}
  <ul class="flex flex-col divide-y overflow-hidden rounded-2xl border bg-card" aria-label="Films">
    {#each films as f (f.id)}
      <li class="flex min-w-0 flex-col gap-1.5 px-4 py-3">
        <div class="flex min-w-0 items-start justify-between gap-3">
          <div class="min-w-0">
            <p class="break-words font-medium">{f.titre}</p>
            <p class="truncate text-xs text-muted-foreground">{f.fichier}</p>
          </div>
          <EtatBadge etat={f.etat} libelle={f.etat_libelle} />
        </div>
        {#if dimensions(f) || f.profil || f.images}
          <p class="text-sm text-muted-foreground">
            {[dimensions(f), f.profil ? `DV ${f.profil}` : '', f.images ? `${nombre(f.images)} images` : '', go(f.taille) + ' Go'].filter(Boolean).join(' · ')}
          </p>
        {/if}
        {#if f.plages.length}
          <p class="min-w-0 break-words text-sm">
            <span class="text-muted-foreground">Zone utile L5, haut/bas :</span>
            <span class="tabular-nums">{plages(f).map((p) => p.libelle).join(' · ')}{reste(f) ? ` · +${reste(f)}` : ''}</span>
          </p>
        {/if}
        {#each f.raisons as r}
          <p class="min-w-0 break-words text-sm text-muted-foreground">{r}</p>
        {/each}
        <CorrectionFilm film={f} {occupe} onchange={lire} {ondeconnecte} />
      </li>
    {/each}
  </ul>
  <p class="mt-3 flex flex-wrap items-center justify-between gap-3 text-sm text-muted-foreground">
    <span>{films.length} sur {nombre(total)} film{total > 1 ? 's' : ''}</span>
    {#if films.length < total}
      <Button variant="outline" size="lg" class="h-11" onclick={() => (limite += PAS)}>Afficher plus</Button>
    {/if}
  </p>
{/if}
