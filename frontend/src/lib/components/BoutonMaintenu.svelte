<script>
  // BoutonMaintenu (socle 0.17.0, format.md § 12) : tout geste qui efface (Supprimer, Vider, Retirer, Remettre à zéro).
  // Composant commun, signé avec le bouton : une appli ne dessine pas son propre bouton de suppression.
  //
  // Trois façons de confirmer, selon l'appareil :
  //  1. PC, souris ou stylet (@media (hover: hover) and (pointer: fine)) : APPUI MAINTENU `duree` ms (1,5 s).
  //     Un anneau rouge se remplit autour de l'icône (ou le fond du bouton se remplit) ; relâché trop tôt, rien n'est
  //     supprimé. Au clavier : Espace ou Entrée maintenus (la répétition automatique de la touche est ignorée).
  //     Le clic natif est ignoré : un clic court ne fait jamais rien.
  //  2. Écran tactile : un bouton « Supprimer », puis un bouton « Valider » qui le remplace pendant 5 s.
  //  3. Lecteur d'écran, ou prefers-reduced-motion : toujours ces deux temps. Un lecteur d'écran n'appuie pas
  //     « longtemps » : il active le bouton, ce qui arrive ici comme un clic sans appui préalable → deux temps.
  //
  // Jamais d'info-bulle par appui long (title absent) : sur iPhone, l'appui long ouvrirait le menu du navigateur
  // (user-select: none, -webkit-touch-callout: none, contextmenu bloqué).
  //
  // forme : « icone » (corbeille dans un rond de 32 px, zone de 44 px, se déplie en bouton nommé au survol) ou
  // « bouton » (bouton rouge avec son nom). onconfirme : appelé une fois, quand le geste est confirmé.
  import { onMount, tick } from 'svelte'
  import Trash2 from '@lucide/svelte/icons/trash-2'
  import Check from '@lucide/svelte/icons/check'
  import { cn } from '$lib/utils.js'

  let {
    nom = 'Supprimer',          // nom du geste : « Supprimer », « Vider », « Retirer »…
    forme = 'icone',
    duree = 1500,
    delai = 5000,               // durée du « Valider » sur écran tactile
    disabled = false,
    onconfirme,
    role = undefined,           // « menuitem » quand le bouton vit dans un menu (IconesLigne)
    tabindex = undefined,
    class: classe = '',
  } = $props()

  const id = $props.id()
  let fin = $state(false)               // souris ou stylet précis
  let reduit = $state(false)            // prefers-reduced-motion : deux temps
  let tenu = $state(false)              // l'anneau se remplit
  let deuxTemps = $state(false)         // le « Valider » est affiché
  let annonce = $state('')
  let minuterie = null
  let retour = null
  let geste = false                     // un appui (souris ou touche) a eu lieu : le clic qui suit est le sien
  let oubli = null                      // 0.18.0 : minuterie qui oublie ce geste (une seule à la fois)
  let bouton = $state(null)
  let valider = $state(null)
  let racine = $state(null)
  let armeLe = 0                        // instant où « Valider » est apparu (garde contre le double toucher)
  const GARDE_MS = 600

  onMount(() => {
    const a = window.matchMedia('(hover: hover) and (pointer: fine)')
    const b = window.matchMedia('(prefers-reduced-motion: reduce)')
    const lire = () => { fin = a.matches; reduit = b.matches }
    lire()
    a.addEventListener('change', lire)
    b.addEventListener('change', lire)
    return () => {
      a.removeEventListener('change', lire)
      b.removeEventListener('change', lire)
      clearTimeout(minuterie)
      clearTimeout(retour)
      clearTimeout(oubli)
    }
  })

  const maintien = $derived(fin && !reduit)

  function commencer() {
    clearTimeout(oubli)                  // 0.18.0 : l'oubli d'un appui précédent ne doit pas tomber pendant celui-ci
    if (disabled || tenu || deuxTemps) return
    tenu = true
    annonce = ''
    clearTimeout(minuterie)
    minuterie = setTimeout(() => {
      tenu = false
      annonce = `${nom} : fait.`
      onconfirme?.()
    }, duree)
  }

  function arreter() {
    if (!tenu) return
    clearTimeout(minuterie)
    tenu = false
    annonce = `Maintiens appuyé ${(duree / 1000).toLocaleString('fr-FR')} seconde pour confirmer.`
  }

  // --- souris et stylet
  function appui(e) {
    if (e.button !== 0 || e.pointerType === 'touch') return    // le tactile passe par les deux temps (clic)
    if (!maintien) return                                       // deux temps : le clic qui suit compte
    geste = true
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* sans capture : pointerleave prend le relais */ }
    commencer()
  }
  // Le clic qui suit un appui est le sien : on l'ignore (600 ms après le relâchement, au plus)
  function oublierGeste() { clearTimeout(oubli); oubli = setTimeout(() => { geste = false }, 600) }
  function relache() { arreter(); oublierGeste() }
  // Sortir du bouton pendant l'appui annule (le doigt ou la souris glisse ailleurs : on ne supprime rien)
  function deplace(e) {
    if (!tenu || !bouton) return
    const r = bouton.getBoundingClientRect()
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) relache()
  }

  // --- clavier : Espace ou Entrée maintenus
  function touche(e) {
    if (e.key !== ' ' && e.key !== 'Enter') return
    e.preventDefault()                      // pas de clic natif : il viendrait avant la fin du maintien
    if (e.repeat) return                    // la répétition automatique ne recommence rien
    if (!maintien) {                                  // tactile, lecteur d'écran, animations réduites : deux temps
      if (!disabled) { deuxTemps = true; armer() }
      return
    }
    geste = true
    commencer()
  }
  function toucheRelachee(e) {
    if (e.key !== ' ' && e.key !== 'Enter') return
    e.preventDefault()
    arreter()
    oublierGeste()
  }

  // --- clic : ignoré s'il suit un appui (souris, touche) ; sinon c'est un toucher ou un lecteur d'écran : deux temps
  function clic(e) {
    e.preventDefault()
    if (geste) { geste = false; return }
    if (disabled) return
    deuxTemps = true
    armer()
  }

  function armer() {
    armeLe = performance.now()
    annonce = `Confirmer : ${nom}. Active le bouton Valider dans ${Math.round(delai / 1000)} secondes.`
    clearTimeout(retour)
    retour = setTimeout(() => { deuxTemps = false; annonce = '' }, delai)
    tick().then(() => valider?.focus())
  }

  function confirmer(e) {
    // F1/F3 : le « Valider » arrive sous le doigt qui vient d'appuyer sur « Supprimer » ; un double toucher, un double clic
    // ou une touche qui se répète ne doivent rien confirmer pendant GARDE_MS.
    if (e?.detail > 1 || performance.now() - armeLe < GARDE_MS) return
    clearTimeout(retour)
    deuxTemps = false
    annonce = `${nom} : fait.`
    onconfirme?.()
  }
  function annuler(refocaliser = true) {
    clearTimeout(retour)
    deuxTemps = false
    annonce = ''
    if (refocaliser) tick().then(() => bouton?.focus())
  }
  function toucheValider(e) {
    if (e.key === 'Escape') { e.preventDefault(); annuler() }
    else if (e.repeat) e.preventDefault()          // F3 : la répétition automatique d'Entrée ou d'Espace ne confirme pas
  }
  // F4 : on n'annule le deuxième temps que si le focus sort VRAIMENT du composant
  function focusSorti(e) {
    // seulement quand c'est « Valider » qui perd le focus (le geste d'origine, lui, disparaît du DOM en le passant à Valider)
    if (deuxTemps && e.target === valider && !racine?.contains(e.relatedTarget)) annuler(false)
  }

  const circonference = 2 * Math.PI * 15
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<span bind:this={racine} onfocusout={focusSorti} class={cn('bm relative inline-flex', forme === 'icone' ? 'size-11 shrink-0' : '', classe)} data-forme={forme} data-tenu={tenu || undefined}>
  {#if deuxTemps}
    <!-- Deuxième temps : « Valider » prend la place du geste pendant quelques secondes -->
    <button
      bind:this={valider}
      type="button"
      onclick={confirmer}
      onkeydown={toucheValider}
      tabindex="0"
      {role}
      class="bm-valider inline-flex h-(--hauteur-bouton) items-center gap-1.5 rounded-lg border border-primary bg-valide px-4 text-secondaire font-medium whitespace-nowrap text-valide-foreground outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      class:absolute={forme === 'icone'}
      class:right-0={forme === 'icone'}
      class:z-10={forme === 'icone'}
    >
      <Check class="size-4" aria-hidden="true" />Valider
      <span class="sr-only"> : {nom}</span>
    </button>
  {:else if forme === 'icone'}
    <button
      bind:this={bouton}
      type="button"
      {disabled}
      aria-label={nom}
      aria-describedby={'bm-aide-' + id}
      onpointerdown={appui}
      onpointerup={relache}
      onpointercancel={relache}
      onlostpointercapture={relache}
      onpointerleave={relache}
      onpointermove={deplace}
      {role}
      {tabindex}
      onkeydown={touche}
      onkeyup={toucheRelachee}
      onblur={arreter}
      onclick={clic}
      oncontextmenu={(e) => e.preventDefault()}
      class="bm-icone group/bm absolute top-0 right-0 inline-flex h-11 min-w-11 items-center justify-end rounded-full border border-transparent px-1.5 text-destructive outline-none focus-visible:z-10 disabled:pointer-events-none disabled:opacity-40"
    >
      <span class="bm-nom whitespace-nowrap text-secondaire font-medium" aria-hidden="true">{nom}</span>
      <span class="relative grid size-8 shrink-0 place-items-center rounded-full bg-destructive/15">
        <Trash2 class="size-4" aria-hidden="true" />
        {#if maintien}
          <svg class="pointer-events-none absolute -inset-px size-[calc(2rem+2px)] -rotate-90" viewBox="0 0 34 34" aria-hidden="true">
            <circle class="bm-anneau" cx="17" cy="17" r="15" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"
                    stroke-dasharray={circonference} stroke-dashoffset={tenu ? 0 : circonference}
                    style={`transition: stroke-dashoffset ${tenu ? duree : 180}ms ${tenu ? 'linear' : 'ease-out'}`} />
          </svg>
        {/if}
      </span>
    </button>
  {:else}
    <button
      bind:this={bouton}
      type="button"
      {disabled}
      aria-describedby={'bm-aide-' + id}
      onpointerdown={appui}
      onpointerup={relache}
      onpointercancel={relache}
      onlostpointercapture={relache}
      onpointerleave={relache}
      onpointermove={deplace}
      {role}
      {tabindex}
      onkeydown={touche}
      onkeyup={toucheRelachee}
      onblur={arreter}
      onclick={clic}
      oncontextmenu={(e) => e.preventDefault()}
      class="bm-bouton relative inline-flex h-(--hauteur-bouton) items-center justify-center gap-1.5 overflow-hidden rounded-lg border border-primary bg-destructive/10 px-4 text-secondaire font-medium whitespace-nowrap text-destructive outline-none hover:bg-destructive/20 focus-visible:ring-3 focus-visible:ring-destructive/30 disabled:pointer-events-none disabled:opacity-50"
    >
      {#if maintien}
        <span class="bm-remplissage absolute inset-0 origin-left bg-destructive/35" aria-hidden="true"
              style={`transform: scaleX(${tenu ? 1 : 0}); transition: transform ${tenu ? duree : 180}ms ${tenu ? 'linear' : 'ease-out'}`}></span>
      {/if}
      <Trash2 class="relative size-4" aria-hidden="true" />
      <span class="relative">{nom}</span>
    </button>
  {/if}
  <span id={'bm-aide-' + id} class="sr-only">
    Pour confirmer : maintiens appuyé {(duree / 1000).toLocaleString('fr-FR')} seconde, ou active puis valide.
  </span>
  <span class="sr-only" role="status" aria-live="polite">{annonce}</span>
</span>

<style>
  /* Pas de sélection ni de menu par appui long sur iPhone */
  .bm button { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; -webkit-tap-highlight-color: transparent; touch-action: manipulation; }
  /* Dépliement en bouton nommé (F11) : souris et clavier seulement, après 400 ms de survol (jamais en passant), vers la gauche,
     par-dessus les voisines sans les déplacer. Le focus clavier déplie tout de suite. */
  .bm-nom { display: inline-block; max-width: 0; overflow: hidden; opacity: 0; padding-right: 0; }
  .bm-icone { transition: background-color 150ms, border-color 150ms; }
  @media (hover: hover) {
    .bm-icone:hover { z-index: 10; background: var(--popover); border-color: var(--primary); transition-delay: 400ms; }
    .bm-icone:hover .bm-nom { max-width: 12rem; opacity: 1; padding-right: 0.5rem; transition: max-width 150ms 400ms, opacity 150ms 400ms, padding 150ms 400ms; }
  }
  .bm-icone:focus-visible { z-index: 10; background: var(--popover); border-color: var(--primary); outline: 2px solid var(--ring); outline-offset: 2px; }
  .bm-icone:focus-visible .bm-nom { max-width: 12rem; opacity: 1; padding-right: 0.5rem; }
</style>
