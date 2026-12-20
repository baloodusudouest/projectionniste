<script>
  // IconesLigne (socle 0.17.0, format.md §§ 1 et 12) : les gestes à droite d'une ligne de liste.
  //   actions : [{ id, nom, icone, onclick, href?, supprimer?: true, disabled? }]
  //   - Au plus 3 icônes ; ce qui dépasse va dans un menu « ⋯ » (lecteur d'écran : « Plus d'actions »).
  //   - Chaque icône a une zone de toucher de 44 px, l'icône est dessinée en 32 px. `nom` est son aria-label et son
  //     info-bulle (sauf la corbeille : jamais de nom par appui long).
  //   - Dépliement en bouton nommé : à la souris et au clavier SEULEMENT (@media (hover: hover) et :focus-visible).
  //     L'icône survolée s'élargit vers la gauche (la rangée est collée au bord droit de la ligne), PAR-DESSUS ses
  //     voisines, sans en déplacer aucune : la souris ne tombe jamais sur une autre icône. Au toucher, rien ne se déplie.
  //   - Le geste qui efface (`supprimer: true`) est TOUJOURS le dernier de la rangée et passe par BoutonMaintenu
  //     (appui maintenu 1,5 s à la souris, « Supprimer » puis « Valider » au toucher).
  //   - Sous 400 px de large : une icône au plus, puis « ⋯ » ; tout le reste, la suppression comprise, est dans le menu.
  // Ordre de la rangée : les icônes, puis « ⋯ » s'il y en a un, puis la corbeille.
  import { onMount, tick } from 'svelte'
  import Ellipsis from '@lucide/svelte/icons/ellipsis'
  import BoutonMaintenu from '$lib/components/BoutonMaintenu.svelte'
  import { cn } from '$lib/utils.js'

  let { actions = [], max = 3, class: classe = '', etiquette = 'Actions' } = $props()

  let etroit = $state(false)
  let menuOuvert = $state(false)
  let racine = $state(null)
  let declencheur = $state(null)
  let panneau = $state(null)

  onMount(() => {
    const m = window.matchMedia('(max-width: 399.98px)')
    const lire = () => { etroit = m.matches }
    lire()
    m.addEventListener('change', lire)
    const dehors = (e) => { if (menuOuvert && racine && !racine.contains(e.target)) menuOuvert = false }
    document.addEventListener('pointerdown', dehors)
    return () => { m.removeEventListener('change', lire); document.removeEventListener('pointerdown', dehors) }
  })

  const effacer = $derived(actions.find((a) => a.supprimer))
  const autres = $derived(actions.filter((a) => !a.supprimer))
  // Largeur normale : `max` icônes en tout (la corbeille compte), le surplus passe dans « ⋯ ».
  // Sous 400 px : une icône, puis « ⋯ » ; la corbeille y entre dès qu'il y a autre chose qu'elle.
  const total = $derived(autres.length + (effacer ? 1 : 0))
  const corbeilleDansMenu = $derived(!!effacer && etroit && total > 1)
  const corbeille = $derived(effacer && !corbeilleDansMenu ? effacer : null)
  const nbIcones = $derived.by(() => {
    if (etroit) return Math.min(1, autres.length)
    if (total <= max) return autres.length
    return Math.max(0, max - (effacer ? 1 : 0))
  })
  const icones = $derived(autres.slice(0, nbIcones))
  const dansMenu = $derived(autres.slice(nbIcones))
  const aMenu = $derived(dansMenu.length > 0 || corbeilleDansMenu)

  async function ouvrirMenu() {
    menuOuvert = !menuOuvert
    if (menuOuvert) { await tick(); panneau?.querySelector('[role=menuitem]')?.focus() }
  }
  function fermerMenu(rendreLeFocus = true) {
    menuOuvert = false
    if (rendreLeFocus) tick().then(() => declencheur?.focus())
  }
  function toucheMenu(e) {
    const items = [...(panneau?.querySelectorAll('[role=menuitem]') ?? [])]
    const i = items.indexOf(document.activeElement)
    if (e.key === 'Escape') { e.preventDefault(); fermerMenu() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length]?.focus() }
    else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length]?.focus() }
    else if (e.key === 'Home') { e.preventDefault(); items[0]?.focus() }
    else if (e.key === 'End') { e.preventDefault(); items[items.length - 1]?.focus() }
    else if (e.key === 'Tab') { menuOuvert = false; declencheur?.focus() }   // la tabulation repart du « ⋯ », sans perdre le focus
  }
  function lancer(a) {
    fermerMenu(false)
    a.onclick?.()
  }
</script>

<div bind:this={racine} class={cn('il relative inline-flex shrink-0 items-center', classe)} role="group" aria-label={etiquette}>
  {#each icones as a (a.id)}
    {@const Icone = a.icone}
    <span class="relative size-11 shrink-0">
      {#if a.href}
        <a
          href={a.href}
          class="il-icone absolute top-0 right-0 inline-flex h-11 min-w-11 items-center justify-end rounded-full border border-transparent px-1.5 text-foreground outline-none"
          aria-label={a.nom}
          title={a.nom}
          target={a.externe ? '_blank' : undefined}
          rel={a.externe ? 'noopener noreferrer' : undefined}
        >
          <span class="il-nom whitespace-nowrap text-secondaire font-medium" aria-hidden="true">{a.nom}</span>
          <span class="grid size-8 shrink-0 place-items-center rounded-full bg-muted"><Icone class="size-4" aria-hidden="true" /></span>
        </a>
      {:else}
        <button
          type="button"
          class="il-icone absolute top-0 right-0 inline-flex h-11 min-w-11 items-center justify-end rounded-full border border-transparent px-1.5 text-foreground outline-none disabled:opacity-50"
          aria-label={a.nom}
          title={a.nom}
          disabled={a.disabled}
          onclick={() => a.onclick?.()}
        >
          <span class="il-nom whitespace-nowrap text-secondaire font-medium" aria-hidden="true">{a.nom}</span>
          <span class="grid size-8 shrink-0 place-items-center rounded-full bg-muted"><Icone class="size-4" aria-hidden="true" /></span>
        </button>
      {/if}
    </span>
  {/each}

  {#if aMenu}
    <span class="relative size-11 shrink-0">
      <button
        bind:this={declencheur}
        type="button"
        class="il-icone absolute top-0 right-0 inline-flex h-11 min-w-11 items-center justify-end rounded-full border border-transparent px-1.5 text-foreground outline-none"
        aria-label="Plus d'actions"
        aria-haspopup="menu"
        aria-expanded={menuOuvert}
        onclick={ouvrirMenu}
      >
        <span class="il-nom whitespace-nowrap text-secondaire font-medium" aria-hidden="true">Plus d'actions</span>
        <span class="grid size-8 shrink-0 place-items-center rounded-full bg-muted"><Ellipsis class="size-4" aria-hidden="true" /></span>
      </button>
      {#if menuOuvert}
        <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
        <div
          bind:this={panneau}
          role="menu"
          aria-label="Plus d'actions"
          tabindex="-1"
          onkeydown={toucheMenu}
          class="absolute top-full right-0 z-30 mt-1 flex min-w-52 flex-col gap-0.5 rounded-xl border bg-popover p-1.5 shadow-lg"
        >
          {#each dansMenu as a (a.id)}
            {@const Icone = a.icone}
            {#if a.href}
              <a role="menuitem" tabindex="-1" href={a.href} onclick={() => fermerMenu(false)}
                 target={a.externe ? '_blank' : undefined} rel={a.externe ? 'noopener noreferrer' : undefined}
                 class="flex h-11 items-center gap-3 rounded-lg px-3 text-secondaire outline-none hover:bg-muted focus-visible:bg-muted">
                <Icone class="size-4" aria-hidden="true" />{a.nom}
              </a>
            {:else}
              <button role="menuitem" type="button" tabindex="-1" disabled={a.disabled} onclick={() => lancer(a)}
                      class="flex h-11 items-center gap-3 rounded-lg px-3 text-left text-secondaire outline-none hover:bg-muted focus-visible:bg-muted disabled:opacity-50">
                <Icone class="size-4" aria-hidden="true" />{a.nom}
              </button>
            {/if}
          {/each}
          {#if corbeilleDansMenu}
            <div role="none" class="px-1 pt-1.5 {dansMenu.length ? 'border-t' : ''}">
              <BoutonMaintenu forme="bouton" role="menuitem" tabindex="-1" nom={effacer.nom} disabled={effacer.disabled} onconfirme={() => { fermerMenu(false); effacer.onclick?.() }} class="w-full [&>button]:w-full" />
            </div>
          {/if}
        </div>
      {/if}
    </span>
  {/if}

  {#if corbeille}
    <BoutonMaintenu forme="icone" nom={corbeille.nom} disabled={corbeille.disabled} onconfirme={() => corbeille.onclick?.()} />
  {/if}
</div>

<style>
  /* Dépliement (F11) : souris et clavier seulement ; après 400 ms de survol (jamais en passant dessus), vers la gauche
     (la rangée est au bord droit), par-dessus les voisines sans en déplacer aucune. Le focus clavier déplie tout de suite. */
  .il-nom { display: inline-block; max-width: 0; overflow: hidden; opacity: 0; padding-right: 0; }
  .il-icone { transition: background-color 150ms, border-color 150ms; }
  @media (hover: hover) {
    .il-icone:hover { z-index: 10; background: var(--popover); border-color: var(--primary); transition-delay: 400ms; }
    .il-icone:hover .il-nom { max-width: 14rem; opacity: 1; padding-right: 0.5rem; transition: max-width 150ms 400ms, opacity 150ms 400ms, padding 150ms 400ms; }
  }
  .il-icone:focus-visible { z-index: 10; background: var(--popover); border-color: var(--primary); outline: 2px solid var(--ring); outline-offset: 2px; }
  .il-icone:focus-visible .il-nom { max-width: 14rem; opacity: 1; padding-right: 0.5rem; }
</style>
