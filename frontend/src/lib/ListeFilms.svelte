<script>
  // Liste de films (GET /api/films) : « Titre (année) » seul, l'état en pastille, une ligne qui ouvre la fiche du film
  // (`#/film/<id>`). L'identifiant IMDb et le nom du fichier ne sont que dans la fiche. « Ignoré » et « Bande visible » sont
  // des mentions. `etat` : code d'état (ou liste séparée par des virgules) ; `q` : texte cherché ; relue toutes les 20 s
  // et à chaque geste (rafraichir). `gestes` dit ce que la ligne propose, dans « À traiter » seulement :
  //   « aucun » (Salle) · « a-corriger » (Corriger…, Ajouter à la file) · « a-verifier » (Bon, Bande visible) ·
  //   « echec » (phrase lisible et gestes d'échec) · « echec-correction » (la raison).
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import EtatBadge from '$lib/EtatBadge.svelte'
  import CorrectionFilm from '$lib/CorrectionFilm.svelte'
  import VerdictFilm from '$lib/VerdictFilm.svelte'
  import GestesFilm from '$lib/GestesFilm.svelte'
  import Attente from '$lib/components/Attente.svelte'
  import Vide from '$lib/components/Vide.svelte'
  import { Button } from '$lib/components/ui/button/index.js'
  import { nombre, titreDe } from '$lib/format.js'
  import { maj } from '$lib/rafraichir.svelte.js'

  let { etat = '', q = '', ignores = '', vide = 'Aucun film.', gestes = 'aucun', lectureSeule = false, ondeconnecte = () => {} } = $props()
  // Dans « À traiter », un film ignoré ne compte plus et ne s'affiche plus (`ignores=non`) ; la Salle le montre avec « Ignoré »
  const masquer = $derived(gestes !== 'aucun')

  const PAS = 100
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
      const r = await api.get(`/api/films?etat=${encodeURIComponent(etat)}&q=${encodeURIComponent(q)}&limite=${limite}${masquer ? '&ignores=non' : ignores ? `&ignores=${ignores}` : ''}`)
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

  // Un changement de filtre repart de la première page ; un geste (maj.n) relit la liste
  let precedent = ''
  $effect(() => {
    const cle = etat + '|' + q + '|' + ignores
    if (cle !== precedent) { precedent = cle; limite = PAS }
    limite
    maj.n
    lire()
  })

  onMount(() => {
    const id = setInterval(lire, 20000)
    return () => clearInterval(id)
  })

  // La phrase d'un échec : lisible (« n'a pas pu lire le flux vidéo »), le texte brut est dans la fiche
  const phraseDe = (f) => f.echec?.phrase ?? f.raisons?.[0] ?? ''
</script>

{#if erreur}
  <p class="rounded-xl border border-destructive/40 p-4 text-secondaire text-destructive" role="alert">Lecture impossible : {erreur}</p>
{:else if !charge}
  <Attente forme="liste" nombre={4} libelle="Lecture de la liste…" />
{:else if films.length === 0}
  <Vide ton="calme" titre={vide} />
{:else}
  <ul class="flex flex-col divide-y overflow-hidden rounded-2xl border bg-card" aria-label="Films">
    {#each films as f (f.id)}
      <li class="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2" data-film={f.id}>
        <a
          href={'#/film/' + f.id}
          class="flex min-h-11 min-w-0 flex-1 basis-56 flex-col justify-center rounded-lg py-1 outline-none hover:text-app-texte focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <span class="break-words font-medium">{titreDe(f)}</span>
          {#if f.ignore || f.verdict === 'bande'}
            <span class="flex flex-wrap gap-x-3 text-secondaire text-muted-foreground">
              {#if f.ignore}<span>Ignoré</span>{/if}
              {#if f.verdict === 'bande'}<span>Bande visible</span>{/if}
            </span>
          {/if}
        </a>
        <EtatBadge etat={f.etat} libelle={f.etat_libelle} />

        {#if gestes === 'a-verifier' && f.etat === 'a_verifier'}
          <VerdictFilm film={f} compact {ondeconnecte} />
        {:else if gestes === 'echec' && f.etat === 'echec'}
          <GestesFilm film={f} {lectureSeule} {ondeconnecte} />
        {/if}

        {#if gestes === 'echec' && f.etat === 'echec' && phraseDe(f)}
          <p class="min-w-0 basis-full break-words text-secondaire text-muted-foreground">{phraseDe(f)}</p>
        {:else if gestes === 'echec-correction' && f.raisons?.length}
          <p class="min-w-0 basis-full break-words text-secondaire text-muted-foreground">{f.raisons[0]}</p>
        {:else if gestes === 'a-corriger' && f.etat === 'a_corriger'}
          <div class="min-w-0 basis-full"><CorrectionFilm film={f} {occupe} {ondeconnecte} /></div>
        {/if}
      </li>
    {/each}
  </ul>
  <p class="mt-3 flex flex-wrap items-center justify-between gap-3 text-secondaire text-muted-foreground">
    <span>{films.length} sur {nombre(total)} film{total > 1 ? 's' : ''}</span>
    {#if films.length < total}
      <Button variant="outline" onclick={() => (limite += PAS)}>Afficher plus</Button>
    {/if}
  </p>
{/if}
