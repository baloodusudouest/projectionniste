<script>
  // « Salle » : l'écran d'ouverture. Le geste répété est de regarder où en est le stock : compteurs par état en tuiles
  // (une tuile filtre la liste), film en cours d'analyse, corrections (en cours, file d'attente 0.5.0, estimation,
  // vus au projecteur), puis la liste filtrable (à traiter d'abord avec « Tous les états »).
  import { dureeMinutes, nombre, pluriel } from '$lib/format.js'
  import ListeFilms from '$lib/ListeFilms.svelte'
  import FileCorrections from '$lib/FileCorrections.svelte'

  let { resume, erreur = '', ondeconnecte, relire = () => {} } = $props()

  // Les états qui comptent, dans l'ordre de ce qu'on veut voir d'abord
  const TUILES = [
    { etat: 'a_corriger', nom: 'À corriger', accent: true },
    { etat: 'a_verifier', nom: 'À vérifier' },
    { etat: 'corrige', nom: 'Corrigés' },
    { etat: 'correct', nom: 'DV correct' },
    { etat: 'sans_dv', nom: 'Sans DV' },
    { etat: 'non_pris_en_charge', nom: 'Non pris en charge' },
    { etat: 'echec', nom: "Échecs d'analyse" },
  ]

  let filtre = $state('')            // code d'état ; vide : tous
  let recherche = $state('')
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
</script>

<header class="mb-5">
  <p class="etiquette">Projectionniste</p>
  <h1 class="titre">Salle</h1>
</header>

{#if erreur && !resume}
  <p class="rounded-xl border border-destructive/40 p-4 text-sm text-destructive" role="alert">
    Lecture impossible : {erreur} Nouvel essai dans quelques secondes.
  </p>
{:else if !resume}
  <p class="text-sm text-muted-foreground" role="status">Lecture de la salle…</p>
{:else}
  <div class="grid grid-cols-3 gap-3 md:grid-cols-4 lg:grid-cols-7 md:gap-4" role="group" aria-label="Films par état">
    {#each TUILES as t}
      {@const n = k[t.etat] ?? 0}
      <button
        type="button"
        aria-pressed={filtre === t.etat}
        aria-label="{t.nom} : {n}"
        onclick={() => basculer(t.etat)}
        class="flex min-w-0 flex-col items-start justify-between gap-3 rounded-2xl border p-3 text-left transition-colors md:p-4
               {t.accent && n > 0 ? 'border-transparent bg-primary text-primary-foreground' : 'bg-card text-card-foreground hover:border-foreground/30'}
               aria-pressed:ring-2 aria-pressed:ring-ring"
      >
        <span class="chiffre text-3xl md:text-4xl">{nombre(n)}</span>
        <span class="break-words text-xs leading-tight {t.accent && n > 0 ? 'text-primary-foreground/85' : 'text-muted-foreground'}">{t.nom}</span>
      </button>
    {/each}
  </div>

  <div class="mt-3 grid gap-3 md:mt-4 md:grid-cols-2 md:gap-4">
    <section class="flex min-w-0 flex-col gap-2 rounded-2xl border bg-card p-5" aria-label="Analyse en cours">
      <h2 class="etiquette">Analyse en cours</h2>
      {#if resume.en_cours}
        <p class="break-words text-lg font-medium">{resume.en_cours.titre}</p>
        <p class="text-sm text-muted-foreground">
          {attente - 1 > 0 ? `${nombre(attente - 1)} ${pluriel(attente - 1, 'autre', 'autres')} en attente. ` : ''}Un film à la fois, à priorité basse : la lecture complète d'un gros fichier prend quelques minutes.
        </p>
      {:else if attente > 0}
        <p class="text-lg font-medium">{nombre(attente)} en attente</p>
        <p class="text-sm text-muted-foreground">L'analyse démarre dans un instant.</p>
      {:else}
        <p class="text-lg font-medium">Rien en cours</p>
        <p class="text-sm text-muted-foreground">
          {resume.total ? 'Tous les films sont analysés.' : 'Aucun film dans la liste : le parcours du dossier se fait au démarrage, puis une fois par jour.'}
        </p>
      {/if}
    </section>

    <section class="flex min-w-0 flex-col gap-2 rounded-2xl border bg-card p-5" aria-label="Corrections">
      <h2 class="etiquette">Corrections</h2>
      {#if corrections?.en_cours}
        <p class="break-words text-lg font-medium">{corrections.en_cours.titre}</p>
        <p class="text-sm text-muted-foreground">En cours : {corrections.en_cours.etape}. L'analyse attend la fin des corrections.</p>
      {:else if estimation && estimation.a_corriger > 0}
        <p class="text-lg font-medium">
          {nombre(estimation.a_corriger)} {pluriel(estimation.a_corriger, 'film', 'films')} à corriger, {nombre(estimation.go)} Go
        </p>
        <p class="text-sm text-muted-foreground">
          Environ {dureeMinutes(estimation.minutes)} de travail en tout, à 45 min pour 13 Go, un film à la fois : « Corriger… » sur chaque film, ou tout dans la file.
        </p>
      {:else}
        <p class="text-lg font-medium">Rien à corriger</p>
      {/if}
      {#if corrections}
        <FileCorrections {corrections} {relire} {ondeconnecte} />
        <p class="text-sm text-muted-foreground">
          Vus au projecteur : {nombre(corrections.vus_projecteur)} / {corrections.objectif_vus} (condition du passage en continu).
        </p>
        {#if !corrections.en_cours && corrections.refus?.length && !corrections.file?.pause}
          <p class="text-sm text-attention">{corrections.refus[0]}</p>
        {/if}
      {/if}
    </section>
  </div>

  <section class="mt-6" aria-label="Liste des films">
    <div class="mb-3 flex flex-col gap-2 md:flex-row md:items-center">
      <label class="flex min-w-0 flex-1 flex-col gap-1.5 text-sm">
        <span class="sr-only">Chercher un film</span>
        <input
          id="recherche"
          type="search"
          placeholder="Chercher un titre"
          value={texte}
          oninput={(e) => chercher(e.currentTarget.value)}
          class="h-11 min-w-0 rounded-lg border border-input bg-transparent px-3 text-base outline-none focus:border-ring"
        />
      </label>
      <label class="flex flex-col gap-1.5 text-sm md:w-56">
        <span class="sr-only">Filtrer par état</span>
        <select
          id="filtre-etat"
          bind:value={filtre}
          class="h-11 min-w-0 rounded-lg border border-input bg-card px-3 text-base outline-none focus:border-ring"
        >
          <option value="">Tous les états</option>
          {#each TUILES as t}<option value={t.etat}>{t.nom}</option>{/each}
          <option value="en_attente,en_cours">En attente d'analyse</option>
        </select>
      </label>
    </div>
    <ListeFilms etat={filtre} q={recherche} vide="Aucun film ne correspond." {ondeconnecte} />
  </section>
{/if}
