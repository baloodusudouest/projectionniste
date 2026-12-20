<script>
  // BoutonLong (socle 0.17.0, format.md § 12 « Geste long ») : la nuit, une analyse, un envoi.
  // Une pilule dont le fond se remplit de gauche à droite (couleur de l'appli) ; l'icône devient une roue puis une
  // coche « Fait » ; le bouton revient à son état de repos 3 s après.
  //   etat         : 'repos' | 'encours' | 'fait' | 'echec'   (c'est l'appli qui le fait vivre ; le serveur dit où il en est)
  //   progression  : 0 à 1 quand le serveur la connaît ; null : la barre défile, SANS chiffre (jamais de faux pourcentage)
  //   etape        : « Lecture des albums », écrite en mots du quotidien
  //   reste_s      : secondes restantes si on les connaît (affichées « environ 12 s »)
  //   raison       : phrase affichée sous le bouton en cas d'échec ; « Relancer » apparaît à côté
  // Sombre toujours, jetons du socle, couleur --app. prefers-reduced-motion : rien ne glisse, la barre indéterminée
  // devient un bloc fixe, la roue ne tourne pas ; le texte dit tout (« En cours… »).
  // Lecteur d'écran : un message poli annonce l'étape, chaque dizaine de pour cent, « Fait » et la raison d'un échec.
  import { onDestroy } from 'svelte'
  import Play from '@lucide/svelte/icons/play'
  import Check from '@lucide/svelte/icons/check'
  import LoaderCircle from '@lucide/svelte/icons/loader-circle'
  import RotateCcw from '@lucide/svelte/icons/rotate-ccw'
  import { cn } from '$lib/utils.js'

  let {
    libelle,
    etat = 'repos',
    progression = null,
    etape = '',
    reste_s = null,
    raison = '',
    icone: Icone = Play,
    disabled = false,
    onclick,
    onrelancer,
    onrepos,
    class: classe = '',
  } = $props()

  // « Fait » reste 3 s, puis le bouton retrouve son repos (l'appli peut aussi remettre `etat` à « repos » elle-même)
  let retourne = $state(false)
  let minuterie = null
  $effect(() => {
    clearTimeout(minuterie)
    retourne = false
    if (etat === 'fait') {
      minuterie = setTimeout(() => { retourne = true; onrepos?.() }, 3000)
    }
  })
  onDestroy(() => clearTimeout(minuterie))

  const affiche = $derived(etat === 'fait' && retourne ? 'repos' : etat)
  const connue = $derived(typeof progression === 'number' && !Number.isNaN(progression))
  const part = $derived(connue ? Math.min(1, Math.max(0, progression)) : null)
  const pourcent = $derived(part === null ? null : Math.round(part * 100))
  const resteTexte = $derived.by(() => {
    if (typeof reste_s !== 'number' || reste_s <= 0) return ''
    if (reste_s < 90) return `environ ${Math.round(reste_s)} s`
    if (reste_s < 5400) return `environ ${Math.round(reste_s / 60)} min`
    return `environ ${Math.round(reste_s / 3600)} h`
  })

  // Texte du bouton selon l'état
  const texte = $derived.by(() => {
    if (affiche === 'encours') return etape || 'En cours…'
    if (affiche === 'fait') return 'Fait'
    if (affiche === 'echec') return libelle
    return libelle
  })
  const detail = $derived(affiche === 'encours' ? [pourcent === null ? '' : `${pourcent} %`, resteTexte].filter(Boolean).join(' · ') : '')

  // Annonce pour le lecteur d'écran : peu de messages (étape, dizaines de %, fin)
  const annonce = $derived.by(() => {
    if (affiche === 'encours') {
      const dizaine = pourcent === null ? '' : ` ${Math.floor(pourcent / 10) * 10} %`
      return `${etape || 'En cours'}${dizaine}`
    }
    if (affiche === 'fait') return `${libelle} : fait.`
    if (affiche === 'echec') return `${libelle} : échec. ${raison}`
    return ''
  })

  function clic(e) {
    if (affiche === 'encours' || disabled) { e.preventDefault(); return }
    onclick?.(e)
  }
</script>

<div class={cn('bl flex min-w-0 flex-col items-start gap-2', classe)}>
  <div class="flex flex-wrap items-center gap-2">
    <button
      type="button"
      class={cn(
        'bl-bouton relative inline-flex h-(--hauteur-bouton) min-w-44 max-w-full items-center gap-3 overflow-hidden rounded-full border bg-card pr-5 pl-1.5 text-secondaire font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50',
        affiche === 'echec' ? 'border-destructive text-destructive' : 'border-primary',
        affiche === 'fait' ? 'border-valide' : '',
        affiche === 'encours' ? 'cursor-progress' : '',
      )}
      aria-busy={affiche === 'encours'}
      aria-disabled={affiche === 'encours' || disabled ? true : undefined}
      disabled={disabled && affiche !== 'encours'}
      onclick={clic}
    >
      <!-- Remplissage : de gauche à droite, à la couleur de l'appli ; indéterminé : une bande qui défile -->
      {#if affiche === 'encours'}
        {#if part !== null}
          <span class="bl-remplissage absolute inset-0 origin-left bg-primary" aria-hidden="true" style={`transform: scaleX(${part})`}></span>
        {:else}
          <span class="bl-defile absolute inset-y-0 left-0 w-2/5 bg-primary/55" aria-hidden="true"></span>
        {/if}
      {:else if affiche === 'fait'}
        <span class="absolute inset-0 bg-valide" aria-hidden="true"></span>
      {/if}

      <span class={cn(
        'relative grid size-8 shrink-0 place-items-center rounded-full',
        affiche === 'fait' ? 'bg-background text-valide' : affiche === 'echec' ? 'bg-destructive/15' : 'bg-primary/15 text-primary',
        affiche === 'encours' ? 'bg-background text-primary' : '',
      )}>
        {#if affiche === 'encours'}
          <LoaderCircle class="size-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
        {:else if affiche === 'fait'}
          <Check class="size-4" aria-hidden="true" />
        {:else}
          <Icone class="size-4" aria-hidden="true" />
        {/if}
      </span>

      <span class={cn('relative grid min-w-0 flex-1 text-left', affiche === 'fait' ? 'text-valide-foreground' : '')}>
        <span class="bl-base col-start-1 row-start-1 truncate">{texte}{#if detail} · {detail}{/if}</span>
      </span>

      <!-- Deuxième couche du texte, claire, rognée à la part remplie de TOUT le bouton : le texte reste lisible
           des deux côtés du bord de la barre (même mise en page que la première couche : icône 32 px, écart, marge) -->
      {#if affiche === 'encours' && part !== null}
        <span class="bl-contraste pointer-events-none absolute inset-0 flex items-center pr-5 pl-[calc(var(--spacing)*1.5+2rem+var(--spacing)*3)] text-primary-foreground"
              aria-hidden="true" style={`clip-path: inset(0 ${(1 - part) * 100}% 0 0)`}>
          <span class="truncate">{texte}{#if detail} · {detail}{/if}</span>
        </span>
      {/if}
    </button>

    {#if affiche === 'echec' && onrelancer}
      <button type="button" class="bl-relancer inline-flex h-(--hauteur-bouton) items-center gap-1.5 rounded-lg border border-primary bg-relancer/15 px-4 text-secondaire font-medium text-relancer outline-none hover:bg-relancer/25 focus-visible:ring-3 focus-visible:ring-relancer/30" onclick={onrelancer}>
        <RotateCcw class="size-4" aria-hidden="true" />Relancer
      </button>
    {/if}
  </div>

  {#if affiche === 'echec' && raison}
    <p class="max-w-prose text-secondaire text-destructive" role="alert">{raison}</p>
  {/if}
  <span class="sr-only" role="status" aria-live="polite">{annonce}</span>
</div>

<style>
  /* Barre indéterminée : une bande qui va et vient ; immobile (et à moitié) si l'appareil réduit les animations */
  .bl-defile { animation: bl-defile 1.4s ease-in-out infinite alternate; }
  @keyframes bl-defile { from { transform: translateX(0); } to { transform: translateX(150%); } }
  .bl-remplissage { transition: transform 400ms linear; }
  @media (prefers-reduced-motion: reduce) {
    .bl-defile { animation: none; width: 40%; }
    .bl-remplissage { transition: none; }
  }
</style>
