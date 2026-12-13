<script>
  // Navigation commune aux applis (0.2.0) : rail à gauche sur PC, barre d'icônes collée en bas sur iPhone.
  // Entrées : « Salle » (l'écran de travail : le stock et son état), « À traiter » (tuiles avec nombre),
  // « Connexion » (le dossier des films, écran commun) et « Réglages ». Voir docs/format.md.
  import { onMount } from 'svelte'
  import { fly } from 'svelte/transition'
  import Projector from '@lucide/svelte/icons/projector'
  import ListChecks from '@lucide/svelte/icons/list-checks'
  import Network from '@lucide/svelte/icons/network'
  import SlidersHorizontal from '@lucide/svelte/icons/sliders-horizontal'
  import { api } from '$lib/api.js'
  import Connexion from './pages/Connexion.svelte'
  import Salle from './pages/Salle.svelte'
  import ATraiter from './pages/ATraiter.svelte'
  import Services from '$lib/services/Services.svelte'   // 0.10.0 : écran commun (contrat 3)
  import Reglages from './pages/Reglages.svelte'

  const onglets = [
    { page: 'salle', nom: 'Salle', icone: Projector },
    { page: 'a-traiter', nom: 'À traiter', icone: ListChecks },
    { page: 'connexion', nom: 'Connexion', icone: Network },
    { page: 'reglages', nom: 'Réglages', icone: SlidersHorizontal },
  ]

  let connecte = $state(null) // null : on ne sait pas encore
  let session = $state({ version: '', lecture_seule: true, origine_lecture_seule: '' })
  let page = $state(lirePage())
  let resume = $state(null)   // GET /api/resume, relu toutes les 10 s : compteurs, film en cours, estimation
  let erreurResume = $state('')

  // Ce qui attend une décision : à corriger, à vérifier, échecs d'analyse
  const aTraiter = $derived(resume ? (resume.compteurs.a_corriger ?? 0) + (resume.compteurs.echec_correction ?? 0) + (resume.compteurs.a_verifier ?? 0) + (resume.compteurs.echec ?? 0) + (resume.langue?.equipes ?? 0) : 0)

  function lirePage() {
    const p = location.hash.replace('#/', '').split('?')[0]   // contrat 4 : « #/a-traiter?tuile=… » ouvre l'écran
    return onglets.some((o) => o.page === p) ? p : 'salle'
  }

  async function verifier() {
    try {
      const s = await api.get('/api/session')
      session = s
      connecte = s.connecte
    } catch {
      connecte = false
    }
  }

  async function lireResume() {
    if (!connecte) return
    try {
      resume = await api.get('/api/resume')
      erreurResume = ''
    } catch (err) {
      if (err.statut === 401) connecte = false
      else erreurResume = err.message
    }
  }

  async function deconnecter() {
    try { await api.post('/api/deconnexion') } catch { /* déjà déconnecté */ }
    connecte = false
    resume = null
  }

  onMount(() => {
    verifier()
    const id = setInterval(lireResume, 10000)
    return () => clearInterval(id)
  })

  $effect(() => { if (connecte) lireResume() })
</script>

<svelte:window onhashchange={() => (page = lirePage())} />

{#if connecte === false}
  <Connexion onconnecte={verifier} />
{:else if connecte}
  <div class="md:pl-52">
    <!-- iPhone : barre d'onglets collée au bord bas (22/11/2026), icônes seules (le nom de la section est le titre de l'écran).
         PC : rail à gauche, avec les noms. Mêmes entrées, même ordre. -->
    <nav
      aria-label="Sections"
      class="fixed inset-x-0 bottom-0 z-20 flex items-center justify-around gap-1 border-t bg-card/95 px-2 pt-1.5 pb-[calc(0.375rem+env(safe-area-inset-bottom))] backdrop-blur-md
             md:inset-y-0 md:left-0 md:right-auto md:justify-start md:w-52 md:translate-x-0 md:flex-col md:items-stretch md:gap-1 md:rounded-none md:border-0 md:border-r md:bg-transparent md:p-4 md:shadow-none md:backdrop-blur-none"
    >
      <span class="mb-4 hidden px-2 text-xl font-light tracking-tight md:block">Projectionniste</span>
      {#each onglets as o}
        {@const Icone = o.icone}
        {@const compte = o.page === 'a-traiter' ? aTraiter : 0}
        <a
          href={'#/' + o.page}
          aria-label={compte ? `${o.nom}, ${compte} en attente de décision` : o.nom}
          aria-current={page === o.page ? 'page' : undefined}
          class="relative flex h-11 items-center gap-2 rounded-full px-4 text-sm font-medium text-muted-foreground transition-colors
                 hover:text-foreground aria-[current=page]:bg-foreground aria-[current=page]:text-background
                 md:h-10 md:rounded-lg md:px-3 md:aria-[current=page]:bg-secondary md:aria-[current=page]:text-foreground"
        >
          <Icone class="size-[1.15rem]" aria-hidden="true" />
          <span class="sr-only md:not-sr-only">{o.nom}</span>
          {#if compte}
            <span class="absolute right-1 top-0.5 min-w-5 rounded-full bg-primary px-1.5 text-center text-[0.7rem] font-semibold leading-5 text-primary-foreground md:static md:ml-auto" aria-hidden="true">{compte}</span>
          {/if}
        </a>
      {/each}
    </nav>

    <main
      class="mx-auto max-w-5xl px-[max(1rem,env(safe-area-inset-left))] pt-[calc(1.25rem+env(safe-area-inset-top))] pb-[calc(6rem+env(safe-area-inset-bottom))] md:px-8 md:pt-8 md:pb-10"
    >
      {#if session.lecture_seule}
        <p class="mb-4 rounded-xl border border-primary/50 px-4 py-2 text-sm" role="status">
          Lecture seule ({session.origine_lecture_seule === 'appli' ? 'PROJECTIONNISTE_LECTURE_SEULE' : session.origine_lecture_seule === 'maison' ? 'MAISON_LECTURE_SEULE' : session.origine_lecture_seule}) : aucune correction, l'appli lit les films sans jamais y écrire.
        </p>
      {/if}
      {#key page}
        <div in:fly={{ y: 6, duration: 180 }}>
          {#if page === 'connexion'}
            <Services etiquette="Projectionniste" lectureSeule={session.lecture_seule} ondeconnecte={() => (connecte = false)} />
          {:else if page === 'reglages'}
            <Reglages {session} {deconnecter} />
          {:else if page === 'a-traiter'}
            <ATraiter {resume} erreur={erreurResume} ondeconnecte={() => (connecte = false)} relire={lireResume} />
          {:else}
            <Salle {resume} erreur={erreurResume} ondeconnecte={() => (connecte = false)} relire={lireResume} />
          {/if}
        </div>
      {/key}
    </main>
  </div>
{/if}
