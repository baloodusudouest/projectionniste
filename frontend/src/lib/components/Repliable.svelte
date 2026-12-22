<script>
  // Repliable (socle 0.15.0, revu en 0.17.0) : toute liste de l'appli vit dans un bloc, pour ne jamais avoir trop à
  // faire défiler (choix du propriétaire du 19/12/2026, précisé le 20/12/2026).
  // - Le TITRE, le NOMBRE d'éléments et les boutons d'en-tête (`actions`) sont TOUJOURS affichés.
  // - La FLÈCHE et le repli n'existent que s'il y a plus de `seuil` éléments (5) AU MONTAGE : le seuil est figé à
  //   l'ouverture de l'écran. Un ajout, une suppression ou un filtre ne fait donc ni apparaître ni disparaître la
  //   flèche, et ne referme jamais une liste que l'on a ouverte. (Si `nombre` n'est pas encore connu au montage,
  //   on fige au premier nombre reçu.)
  // - Au-delà du seuil, la liste est repliée au départ ; l'appli ne se souvient pas de ce qui a été ouvert.
  // - `ouvert` force l'état de départ (une liste « en erreur » reste ouverte), sans retirer la flèche.
  // - `pret` (vrai par défaut) : mettre `pret={!enLecture}` quand la liste se lit encore. Tant que `pret` est faux, `nombre`
  //   (même 0) veut dire « pas encore connu » : rien n'est figé. Le seuil se fige au PREMIER nombre reçu avec `pret` vrai ;
  //   sans cela, une liste qui part de 0 pendant la lecture ne se replierait jamais.
  // - Pas de défilement interne : la liste s'étend, c'est la page qui défile.
  // - `actions` : petits boutons à droite de l'en-tête (« Chercher maintenant ») ; ils ne replient pas le bloc.
  // Basé sur <details>/<summary> quand on peut replier : clavier, lecteur d'écran et iPhone sans code en plus.
  import { untrack } from 'svelte'
  import ChevronDown from '@lucide/svelte/icons/chevron-down'
  import { cn } from '$lib/utils.js'

  let {
    titre,
    nombre = null,
    seuil = 5,
    ouvert = undefined,
    pret = true,
    sousTitre = '',
    class: classe = '',
    actions,
    children,
  } = $props()

  // Seuil figé à l'ouverture : lu une seule fois (untrack), voulu.
  const connu = untrack(() => pret && nombre !== null)
  let repliable = $state(untrack(() => (connu ? nombre > seuil : null)))
  let ouvre = $state(untrack(() => ouvert ?? (connu ? nombre <= seuil : true)))

  $effect(() => {
    if (repliable === null && pret && nombre !== null) {
      repliable = nombre > seuil
      if (ouvert === undefined) ouvre = !repliable
    }
  })
</script>

{#snippet entete()}
  <span class="min-w-0 flex-1">
    <span class="block truncate text-courant font-medium">{titre}</span>
    {#if sousTitre}<span class="block truncate text-secondaire text-muted-foreground">{sousTitre}</span>{/if}
  </span>
  {#if nombre !== null}
    <span
      class="shrink-0 rounded-full bg-muted px-2.5 py-0.5 text-secondaire tabular-nums text-muted-foreground"
      aria-label={`${nombre} élément${nombre > 1 ? 's' : ''}`}>{nombre}</span
    >
  {/if}
  {#if actions}
    <!-- Un clic sur une action ne replie pas le bloc. -->
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
    <span class="flex shrink-0 items-center gap-2" onclick={(e) => e.preventDefault()}>
      {@render actions()}
    </span>
  {/if}
{/snippet}

{#if repliable}
  <details
    bind:open={ouvre}
    class={cn('group w-full max-w-full min-w-0 rounded-2xl border bg-card', classe)}
    data-repliable
    data-repliable-pliant
  >
    <summary
      class="flex min-h-11 cursor-pointer list-none items-center gap-3 rounded-2xl px-4 py-2 select-none hover:bg-muted/40 [&::-webkit-details-marker]:hidden"
    >
      <ChevronDown class="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" />
      {@render entete()}
    </summary>
    <div class="min-w-0 border-t px-2 py-2">
      {@render children?.()}
    </div>
  </details>
{:else}
  <!-- 5 éléments ou moins : ni flèche ni repli, mais le même en-tête (titre, nombre, boutons) -->
  <div class={cn('w-full max-w-full min-w-0 rounded-2xl border bg-card', classe)} data-repliable>
    <div class="flex min-h-11 items-center gap-3 px-4 py-2">
      {@render entete()}
    </div>
    <div class="min-w-0 border-t px-2 py-2">
      {@render children?.()}
    </div>
  </div>
{/if}
