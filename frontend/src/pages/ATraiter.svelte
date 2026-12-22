<script>
  // « À traiter » : tout ce qui attend une décision, en tuiles à nombre (format.md § 1) : À corriger, Échecs de correction,
  // À vérifier, Échecs d'analyse, puis la langue, puis les données si le dossier refuse l'écriture. Une tuile à 0 ne
  // s'affiche pas ; tout à 0 : « Rien à traiter. ». Les nombres sont ceux de l'Anneau (GET /api/maison/a-traiter : le même
  // calcul, sans les films ignorés). Une tuile ouvre sa liste ; chaque film s'ouvre sur sa fiche (#/film/<id>).
  // Deux tuiles « pour information » (VFQ écartés, VFQ du stock) n'attendent rien de toi : elles ne sont ni dans le
  // compteur du rail ni dans celui de l'Anneau, et n'apparaissent que s'il y en a.
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { nombre } from '$lib/format.js'
  import { maj } from '$lib/rafraichir.svelte.js'
  import ListeFilms from '$lib/ListeFilms.svelte'
  import LangueListe from '$lib/LangueListe.svelte'
  import ToutAjouter from '$lib/ToutAjouter.svelte'
  import Attente from '$lib/components/Attente.svelte'
  import Vide from '$lib/components/Vide.svelte'
  import { Button } from '$lib/components/ui/button/index.js'
  import AllerALaTuile from '$lib/services/AllerALaTuile.svelte'   // contrat 4 : « ?tuile=<id> »

  let { lectureSeule = false, onmaj = () => {}, ondeconnecte = () => {} } = $props()

  // Ce que dit chaque liste (une phrase, pas un nom technique) ; les ids sont ceux de _tuiles_a_traiter (app/main.py)
  const TEXTES = {
    'a-corriger': "La zone utile assombrit une partie de l'image : « Corriger… » sur chaque film, ou « Tout ajouter à la file ».",
    'echec-correction': "Rien n'a été remplacé : ouvre le film pour lire la raison. La file a continué avec les films suivants.",
    'a-verifier': "Lance le film au Valerion en Dolby Vision : une bande noire ou grise en haut ou en bas, ou une image décalée ? Puis note « Bon » ou « Bande visible ».",
    'echec-analyse': "Un outil n'a pas pu lire le film. Le geste qui convient à la cause est le premier de la rangée.",
    'langue-signale': 'Imports québécois non écartés (garde-fou, lecture seule, fichier introuvable) et échecs.',
    'langue-equipes': "Équipes prises 2 fois avec du québécois nommé « MULTi » : ton bouton les exclut dans Radarr.",
    'langue-ecarte': "Imports qui n'avaient que du québécois : sortie en liste noire chez Radarr, fichier dans sa corbeille.",
    'langue-stock': "Films déjà là qui n'ont que du québécois : signalés seulement, jamais supprimés.",
    'original-a-remettre': "Une reprise n'a pas pu remettre l'original depuis la corbeille #recycle : remets le fichier à la main, à son chemin d'origine. La tuile se vide d'elle-même quand c'est fait.",
    donnees: "Le dossier de données refuse l'écriture : les réglages, le journal et la file ne peuvent plus être gardés. À réparer dans la stack (droits du dossier).",
  }
  // État de la base derrière chaque tuile de films
  const ETATS = { 'a-corriger': 'a_corriger', 'echec-correction': 'echec_correction', 'a-verifier': 'a_verifier', 'echec-analyse': 'echec' }
  const GESTES = { 'a-corriger': 'a-corriger', 'echec-correction': 'echec-correction', 'a-verifier': 'a-verifier', 'echec-analyse': 'echec' }
  const LANGUE = { 'langue-signale': 'signale', 'langue-equipes': 'equipes', 'langue-ecarte': 'ecarte', 'langue-stock': 'stock' }

  let donnees = $state(null)        // GET /api/maison/a-traiter
  let langue = $state(null)         // GET /api/langue : pour les deux tuiles « pour information »
  let resume = $state(null)         // GET /api/resume : hors file, refus généraux
  let erreur = $state('')
  let lecture = $state(false)

  async function lire() {
    lecture = true
    try {
      donnees = await api.get('/api/maison/a-traiter')
      erreur = donnees.erreur || ''
      onmaj(donnees.total ?? 0)
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else erreur = err.message
    }
    try { langue = await api.get('/api/langue') } catch { /* les tuiles d'information se taisent */ }
    try { resume = await api.get('/api/resume') } catch { /* « Tout ajouter à la file » se tait */ }
    lecture = false
  }

  $effect(() => { maj.n; lire() })
  onMount(() => {
    const id = setInterval(lire, 30000)
    return () => clearInterval(id)
  })

  const RANG = ['a-corriger', 'echec-correction', 'a-verifier', 'echec-analyse', 'original-a-remettre', 'langue-signale', 'langue-equipes', 'donnees']
  const rang = (t) => { const i = RANG.indexOf(t.id); return i < 0 ? RANG.length - 1 : i }
  // Tuiles qui attendent une décision (celles de l'Anneau, dans l'ordre voulu : films, langue, données)
  const decisions = $derived((donnees?.tuiles ?? []).filter((t) => t.nombre > 0).sort((a, b) => rang(a) - rang(b)))
  // « Pour information » : n'attendent rien, ne comptent ni au rail ni à l'Anneau, jamais ouvertes d'office
  const infos = $derived.by(() => {
    const info = []
    const ecartes = langue?.controles?.ecarte ?? 0
    const stock = langue?.stock?.vfq ?? 0
    if (ecartes > 0) info.push({ id: 'langue-ecarte', nom: 'VFQ écartés', nombre: ecartes, info: true })
    if (stock > 0) info.push({ id: 'langue-stock', nom: 'VFQ dans le stock', nombre: stock, info: true })
    return info
  })
  const tuiles = $derived([...decisions, ...infos])

  // « #/a-traiter?tuile=<id> » (l'Anneau) ouvre la liste de la tuile ; sans elle, la première tuile
  const voulue = new URLSearchParams(location.hash.split('?')[1] ?? '').get('tuile')
  let choix = $state(voulue)
  const choisie = $derived(tuiles.find((t) => t.id === choix) ?? (voulue && choix === voulue ? null : decisions[0]))
  const horsFile = $derived(resume?.corrections?.file?.hors_file ?? 0)
  const refus = $derived(resume?.corrections?.refus ?? [])
</script>

<header class="mb-5">
  <h1 class="titre">À traiter</h1>
</header>

{#snippet tuile(t)}
  <Button
    id={t.id}
    variant="outline"
    aria-pressed={choisie?.id === t.id}
    aria-label="{t.nom} : {t.nombre}"
    onclick={() => (choix = t.id)}
    data-selection="propre"
    class="h-auto min-w-0 flex-col items-start justify-between gap-3 rounded-2xl border-border bg-card p-4 text-left whitespace-normal hover:bg-secondary aria-pressed:border-app-texte aria-pressed:bg-secondary md:p-5"
  >
    <span class="etiquette break-words">{t.nom}{#if t.info}<span class="sr-only"> (pour information)</span>{/if}</span>
    <span class="chiffre text-grand tabular-nums">{nombre(t.nombre)}</span>
  </Button>
{/snippet}

{#snippet liste()}
  <section class="mt-6" aria-label="Liste : {choisie.nom}">
    <h2 class="text-intertitre font-semibold">{choisie.nom}</h2>
    <p class="mt-1 mb-3 text-secondaire text-muted-foreground">{TEXTES[choisie.id] ?? ''}</p>
    {#if choisie.id === 'a-corriger' && !refus.length}
      <div class="mb-3"><ToutAjouter n={horsFile} relire={lire} {ondeconnecte} /></div>
    {/if}
    {#key choisie.id}
      {#if ETATS[choisie.id]}
        <ListeFilms etat={ETATS[choisie.id]} gestes={GESTES[choisie.id]} {lectureSeule} vide="Rien à traiter ici." {ondeconnecte} />
      {:else if LANGUE[choisie.id]}
        <LangueListe tuile={LANGUE[choisie.id]} nom={choisie.nom} {lectureSeule} {ondeconnecte} />
      {/if}
    {/key}
  </section>
{/snippet}

{#if erreur && !donnees?.tuiles?.length}
  <Vide titre="Le calcul ne s'est pas fait." texte={erreur} action={{ libelle: 'Vérifier', onclick: lire }} />
{:else if !donnees}
  <Attente nombre={4} libelle="Lecture de ce qui attend…" />
{:else}
  {#if decisions.length === 0 && !voulue}
    <Vide ton="calme" titre="Rien à traiter." />
  {/if}
  {#if decisions.length}
    <div class="grid grid-cols-2 gap-3 md:grid-cols-3 md:gap-4 lg:grid-cols-4" role="group" aria-label="Ce qui attend une décision">
      {#each decisions as t (t.id)}{@render tuile(t)}{/each}
    </div>
  {/if}

  {#if choisie && !choisie.info}
    {@render liste()}
  {:else if !choisie && voulue}
    <Vide ton="calme" titre="Plus rien ici." texte="Ce que l'Anneau te montrait n'attend plus rien." />
  {/if}

  {#if infos.length}
    <section class="mt-10" aria-label="Pour information">
      <h2 class="text-intertitre font-semibold">Pour information</h2>
      <p class="mt-1 mb-3 text-secondaire text-muted-foreground">Rien n'attend ici : ces nombres ne sont ni dans le compteur du rail ni dans celui de l'Anneau.</p>
      <div class="grid grid-cols-2 gap-3 md:grid-cols-3 md:gap-4 lg:grid-cols-4" role="group" aria-label="Pour information">
        {#each infos as t (t.id)}{@render tuile(t)}{/each}
      </div>
      {#if choisie?.info}{@render liste()}{/if}
    </section>
  {/if}
  {#if lecture}<p class="sr-only" role="status">Mise à jour…</p>{/if}
{/if}
<AllerALaTuile pret={!!donnees} />
