<script>
  // « Salle » : l'écran d'ouverture (format.md § 2). Le geste répété est de regarder où en est le stock : une ligne discrète
  // du stock (chaque nombre filtre la liste), le film en cours d'analyse, les corrections (en cours, file, estimation, vus
  // au projecteur), puis la liste filtrable. Plus de grandes tuiles, et plus rien de ce qui attend une décision : tout cela
  // est dans « À traiter » (décision du 20/12/2026).
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { dureeMinutes, nombre, pluriel, titreDe } from '$lib/format.js'
  import { maj } from '$lib/rafraichir.svelte.js'
  import ListeFilms from '$lib/ListeFilms.svelte'
  import FileCorrections from '$lib/FileCorrections.svelte'
  import Attente from '$lib/components/Attente.svelte'
  import Vide from '$lib/components/Vide.svelte'
  import { Button } from '$lib/components/ui/button/index.js'

  let { ondeconnecte = () => {} } = $props()

  let resume = $state(null)           // GET /api/resume, relu toutes les 10 s
  let erreur = $state('')

  async function lireResume() {
    try {
      resume = await api.get('/api/resume')
      erreur = ''
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else erreur = err.message
    }
  }
  $effect(() => { maj.n; lireResume() })
  onMount(() => {
    const id = setInterval(lireResume, 10000)
    return () => clearInterval(id)
  })

  // Le stock : ce qui ne demande rien. Chaque nombre filtre la liste.
  const STOCK = [
    { etat: 'correct', nom: 'DV correct' },
    { etat: 'sans_dv', nom: 'sans DV' },
    { etat: 'corrige', nom: ({ n }) => pluriel(n, 'corrigé', 'corrigés') },
    { etat: 'non_pris_en_charge', nom: 'non pris en charge' },
  ]
  // Le filtre de la liste garde tous les états : on retrouve aussi un film qui attend dans « À traiter »
  const ETATS = [
    ['a_corriger', 'À corriger'], ['a_verifier', 'À vérifier'], ['corrige', 'Corrigés'], ['correct', 'DV correct'],
    ['sans_dv', 'Sans DV'], ['non_pris_en_charge', 'Non pris en charge'], ['echec_correction', 'Échecs de correction'],
    ['echec', "Échecs d'analyse"],
  ]

  let filtre = $state('')            // code d'état ; vide : tous
  let recherche = $state('')
  let seulIgnores = $state(false)    // « N ignorés » : la liste ne montre que les films ignorés (/api/films?ignores=oui)
  let texte = $state('')             // ce que tape l'utilisateur ; la recherche part après une courte pause
  let minuteur
  function chercher(valeur) {
    texte = valeur
    clearTimeout(minuteur)
    minuteur = setTimeout(() => (recherche = valeur), 250)
  }
  const basculer = (etat) => (filtre = filtre === etat ? '' : etat)

  const k = $derived(resume?.compteurs ?? {})
  const attente = $derived((k.en_attente ?? 0) + (k.en_cours ?? 0))
  const estimation = $derived(resume?.estimation)
  const corrections = $derived(resume?.corrections)
  // La phrase prête du serveur ; à défaut, la même, écrite ici
  const phraseVus = $derived(
    corrections?.vus_phrase ??
      (corrections
        ? `Films corrigés vérifiés au projecteur : ${nombre(corrections.vus_projecteur)} sur ${corrections.objectif_vus}. À ${corrections.objectif_vus}, la correction en continu (palier 3) pourra être essayée.`
        : ''),
  )
</script>

<header class="mb-5">
  <h1 class="titre">Salle</h1>
</header>

{#if erreur && !resume}
  <Vide titre="La salle ne se lit pas pour l'instant." texte={erreur} action={{ libelle: 'Vérifier', onclick: lireResume }} />
{:else if !resume}
  <Attente forme="liste" nombre={3} libelle="Lecture de la salle…" />
{:else}
  <p class="flex flex-wrap items-center gap-x-1 text-secondaire text-muted-foreground" aria-label="Le stock" data-stock>
    <span><span class="tabular-nums">{nombre(resume.total)}</span> {pluriel(resume.total, 'film', 'films')} :</span>
    {#each STOCK as s, i}
      {@const n = k[s.etat] ?? 0}
      {@const libelle = typeof s.nom === 'function' ? s.nom({ n }) : s.nom}
      <Button
        variant="link"
        aria-pressed={filtre === s.etat}
        aria-label="{libelle} : {n}"
        onclick={() => basculer(s.etat)}
        data-selection="propre"
        class="h-auto min-h-11 border-transparent px-1.5 py-1 text-secondaire aria-pressed:underline aria-pressed:decoration-2"
      ><span class="tabular-nums">{nombre(n)}</span>&nbsp;{libelle}</Button>{#if i < STOCK.length - 1}<span aria-hidden="true">·</span>{/if}
    {/each}
    {#if (resume.a_traiter?.ignores ?? 0) > 0}
      <span aria-hidden="true">·</span>
      <Button
        variant="link"
        aria-pressed={seulIgnores}
        aria-label="{pluriel(resume.a_traiter.ignores, 'ignoré', 'ignorés')} : {resume.a_traiter.ignores}"
        onclick={() => (seulIgnores = !seulIgnores)}
        data-selection="propre"
        class="h-auto min-h-11 border-transparent px-1.5 py-1 text-secondaire aria-pressed:underline aria-pressed:decoration-2"
      ><span class="tabular-nums">{nombre(resume.a_traiter.ignores)}</span>&nbsp;{pluriel(resume.a_traiter.ignores, 'ignoré', 'ignorés')}</Button>
    {/if}
  </p>

  <div class="mt-3 grid gap-3 md:mt-4 md:grid-cols-2 md:gap-4">
    <section class="flex min-w-0 flex-col gap-2 rounded-2xl border bg-card p-5" aria-label="Analyse en cours">
      <h2 class="etiquette">Analyse en cours</h2>
      {#if resume.en_cours}
        <p class="break-words text-intertitre font-medium">{titreDe(resume.en_cours)}</p>
        <p class="text-secondaire text-muted-foreground">
          {attente - 1 > 0 ? `${nombre(attente - 1)} ${pluriel(attente - 1, 'autre', 'autres')} en attente. ` : ''}Un film à la fois, à priorité basse : la lecture complète d'un gros fichier prend quelques minutes.
        </p>
      {:else if attente > 0}
        <p class="text-intertitre font-medium">{nombre(attente)} en attente</p>
        <p class="text-secondaire text-muted-foreground">L'analyse démarre dans un instant.</p>
      {:else}
        <p class="text-intertitre font-medium">Rien en cours</p>
        <p class="text-secondaire text-muted-foreground">
          {resume.total ? 'Tous les films sont analysés.' : 'Aucun film dans la liste : le parcours du dossier se fait au démarrage, puis une fois par jour.'}
        </p>
      {/if}
    </section>

    <section class="flex min-w-0 flex-col gap-2 rounded-2xl border bg-card p-5" aria-label="Corrections">
      <h2 class="etiquette">Corrections</h2>
      {#if corrections?.en_cours}
        <p class="break-words text-intertitre font-medium">{titreDe(corrections.en_cours)}</p>
        <p class="text-secondaire text-muted-foreground">En cours : {corrections.en_cours.etape}. L'analyse attend la fin des corrections.</p>
      {:else if estimation && estimation.a_corriger > 0}
        <p class="text-intertitre font-medium">
          {nombre(estimation.a_corriger)} {pluriel(estimation.a_corriger, 'film', 'films')} à corriger, {nombre(estimation.go)} Go
        </p>
        <p class="text-secondaire text-muted-foreground">
          Environ {dureeMinutes(estimation.minutes)} de travail en tout, à 45 min pour 13 Go, un film à la fois. Les gestes sont dans À traiter.
        </p>
      {:else}
        <p class="text-intertitre font-medium">Rien à corriger</p>
      {/if}
      {#if corrections}
        <FileCorrections {corrections} relire={lireResume} {ondeconnecte} />
        <p class="text-secondaire text-muted-foreground" data-vus>{phraseVus}</p>
        {#if !corrections.en_cours && corrections.refus?.length && !corrections.file?.pause}
          <p class="text-secondaire text-attention">{corrections.refus[0]}</p>
        {/if}
      {/if}
    </section>
  </div>

  <section class="mt-6" aria-label="Liste des films">
    <div class="mb-3 flex flex-col gap-2 md:flex-row md:items-center">
      <label class="flex min-w-0 flex-1 flex-col gap-1.5 text-secondaire">
        <span class="sr-only">Chercher un film</span>
        <input
          id="recherche"
          type="search"
          placeholder="Chercher un titre"
          value={texte}
          oninput={(e) => chercher(e.currentTarget.value)}
          class="h-11 min-w-0 rounded-lg border border-input bg-transparent px-3 text-courant outline-none focus:border-ring md:h-10"
        />
      </label>
      <label class="flex flex-col gap-1.5 text-secondaire md:w-56">
        <span class="sr-only">Filtrer par état</span>
        <select
          id="filtre-etat"
          bind:value={filtre}
          class="h-11 min-w-0 rounded-lg border border-input bg-card px-3 text-courant outline-none focus:border-ring md:h-10"
        >
          <option value="">Tous les états</option>
          {#each ETATS as [etat, nom]}<option value={etat}>{nom}</option>{/each}
          <option value="en_attente,en_cours">En attente d'analyse</option>
        </select>
      </label>
    </div>
    <ListeFilms etat={filtre} q={recherche} ignores={seulIgnores ? 'oui' : ''} vide="Aucun film ne correspond." {ondeconnecte} />
  </section>
{/if}
