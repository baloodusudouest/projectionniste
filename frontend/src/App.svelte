<script>
  // Navigation commune aux applis (0.2.0, revue en 0.17.0) : rail à gauche sur PC (l'icône de l'appli, son nom, la version en
  // bas), barre d'icônes collée en bas sur iPhone (lib/components/Rail.svelte). Entrées, dans cet ordre (format.md § 1) :
  // « À traiter » en premier (avec son nombre), « Salle » (l'écran de travail), puis « Connexion » et « Réglages » en dernier.
  // L'appli s'ouvre sur sa Salle (ECRAN_PRINCIPAL, lib/config.js) quand l'adresse est vide ; une adresse précise ouvre
  // toujours l'écran demandé (« #/a-traiter?tuile=… » : contrat 4, l'Anneau).
  // La fiche d'un film (« #/film/<id> ») est un panneau posé sur l'écran d'où l'on vient : Échap ou « Fermer » y revient.
  import { onMount } from 'svelte'
  import { fly } from 'svelte/transition'
  import ListTodo from '@lucide/svelte/icons/list-todo'
  import Projector from '@lucide/svelte/icons/projector'
  import Network from '@lucide/svelte/icons/network'
  import SlidersHorizontal from '@lucide/svelte/icons/sliders-horizontal'
  import { api } from '$lib/api.js'
  import { NOM_APPLI, ICONE_APPLI, ECRAN_PRINCIPAL } from '$lib/config.js'
  import { maj } from '$lib/rafraichir.svelte.js'
  import { annonce } from '$lib/annonce.svelte.js'
  import Rail from '$lib/components/Rail.svelte'
  import Changelog from '$lib/components/Changelog.svelte'
  import FicheFilm from '$lib/FicheFilm.svelte'
  import Connexion from './pages/Connexion.svelte'
  import Salle from './pages/Salle.svelte'
  import ATraiter from './pages/ATraiter.svelte'
  import Services from '$lib/services/Services.svelte'   // 0.10.0 : écran commun (contrat 3)
  import Reglages from './pages/Reglages.svelte'

  // Menu : À traiter, puis le travail de l'appli, puis Connexion et Réglages
  const onglets = [
    { page: 'a-traiter', nom: 'À traiter', icone: ListTodo },
    { page: 'salle', nom: 'Salle', icone: Projector },
    { page: 'connexion', nom: 'Connexion', icone: Network },
    { page: 'reglages', nom: 'Réglages', icone: SlidersHorizontal },
  ]
  const connues = onglets.map((o) => o.page)

  let connecte = $state(null) // null : on ne sait pas encore
  let session = $state({ version: '', lecture_seule: true, origine_lecture_seule: '' })
  let aTraiter = $state(0)
  let changelog = $state(false)
  let retourFocus = $state(null)
  function ouvrirChangelog() { retourFocus = document.activeElement; changelog = true }

  // Adresse -> { page, film } : « #/film/12 » ouvre la fiche posée sur l'écran d'où l'on vient (`page` ne change pas).
  // Adresse vide : écran principal. Adresse inconnue : réécrite vers l'écran principal (l'adresse affichée dit vrai).
  let page = $state(ECRAN_PRINCIPAL)
  let filmId = $state(null)
  let origine = '#/' + ECRAN_PRINCIPAL          // l'adresse de l'écran d'où l'on vient (retour de la fiche)
  let entreDansLAppli = false                   // la fiche a été ouverte depuis l'appli : « Fermer » peut remonter l'historique
  function lireAdresse() {
    const p = location.hash.replace(/^#\/?/, '').split('?')[0]
    const m = /^film\/(\d+)$/.exec(p)
    if (m) {
      filmId = Number(m[1])
      return
    }
    filmId = null
    if (!p) { page = ECRAN_PRINCIPAL; origine = '#/' + page; return }
    if (connues.includes(p)) { page = p; origine = location.hash; return }
    history.replaceState(null, '', '#/' + ECRAN_PRINCIPAL)
    page = ECRAN_PRINCIPAL
    origine = '#/' + page
  }
  lireAdresse()

  function surChangement() {
    const avant = filmId
    lireAdresse()
    if (avant === null && filmId !== null) entreDansLAppli = true
  }
  function fermerFiche() {
    if (entreDansLAppli) { entreDansLAppli = false; history.back() }
    else { history.replaceState(null, '', origine); lireAdresse() }
  }

  const entrees = $derived(onglets.map((o) => (o.page === 'a-traiter' && aTraiter > 0 ? { ...o, compteur: aTraiter } : o)))

  async function verifier() {
    try {
      const s = await api.get('/api/session')
      session = s
      connecte = s.connecte
      if (connecte) lireATraiter()
    } catch {
      connecte = false
    }
  }

  async function lireATraiter() {
    try { aTraiter = (await api.get('/api/maison/a-traiter')).total ?? 0 } catch { /* le compteur se tait */ }
  }

  async function deconnecter() {
    try { await api.post('/api/deconnexion') } catch { /* déjà déconnecté */ }
    connecte = false
  }

  onMount(() => {
    verifier()
    const id = setInterval(() => { if (connecte) lireATraiter() }, 60000)
    return () => clearInterval(id)
  })
  // Un geste (verdict, relance, ajout à la file…) change le nombre du rail
  $effect(() => { maj.n; if (connecte) lireATraiter() })
</script>

<svelte:window onhashchange={surChangement} />

{#if connecte === false}
  <Connexion onconnecte={verifier} />
{:else if connecte}
  <!-- Modale ouverte : tout le reste est inerte (ni focus, ni lecteur d'écran, ni clic derrière le panneau) -->
  <div class="md:pl-52" inert={changelog || filmId !== null}>
    <Rail nom={NOM_APPLI} icone={ICONE_APPLI} {entrees} liens={[]} {page} version={session.version} onversion={ouvrirChangelog} />

    <main
      class="mx-auto max-w-5xl px-[max(1rem,env(safe-area-inset-left))] pt-[calc(1.25rem+env(safe-area-inset-top))] pb-[calc(6rem+env(safe-area-inset-bottom))] md:px-8 md:pt-8 md:pb-10"
    >
      {#key page}
        <div in:fly={{ y: 6, duration: 180 }}>
          {#if page === 'connexion'}
            <Services lectureSeule={session.lecture_seule} ondeconnecte={() => (connecte = false)} />
          {:else if page === 'reglages'}
            <Reglages {session} {deconnecter} onversion={ouvrirChangelog} />
          {:else if page === 'a-traiter'}
            <ATraiter lectureSeule={session.lecture_seule} onmaj={(n) => (aTraiter = n)} ondeconnecte={() => (connecte = false)} />
          {:else}
            <Salle ondeconnecte={() => (connecte = false)} />
          {/if}
        </div>
      {/key}
    </main>
  </div>
  {#if filmId !== null}
    {#key filmId}
      <FicheFilm id={filmId} lectureSeule={session.lecture_seule} onferme={fermerFiche} ondeconnecte={() => (connecte = false)} />
    {/key}
  {/if}
  {#if annonce.texte}
    <p class="fixed inset-x-4 bottom-[calc(5.5rem+env(safe-area-inset-bottom))] z-[60] mx-auto max-w-md rounded-xl border bg-popover px-4 py-3 text-secondaire shadow-lg md:inset-x-auto md:right-6 md:bottom-6 md:mx-0" role="status">{annonce.texte}</p>
  {/if}
  <Changelog ouvert={changelog} retour={retourFocus} onferme={() => (changelog = false)} />
{/if}
