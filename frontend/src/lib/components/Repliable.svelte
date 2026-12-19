<script>
  // Repliable (socle 0.15.0) : toute liste de l'appli vit dans un bloc qu'on peut replier, pour ne jamais avoir
  // trop à faire défiler (choix de Julien du 19/12/2026).
  // - En-tête toujours visible : titre, nombre d'éléments, flèche ; tout l'en-tête se touche (44 px de haut au moins).
  // - Ouvert au départ si la liste a `seuil` éléments ou moins (5 par défaut), replié au-delà.
  // - L'appli ne se souvient pas de ce qui a été ouvert ou fermé : on repart toujours de l'état de départ
  //   (choix de Julien du 19/12/2026 ; pas de localStorage).
  // - `ouvert` peut être forcé par l'appelant (ex. une liste « en erreur » toujours ouverte).
  // - `actions` : petits boutons à droite de l'en-tête (ex. « Chercher maintenant ») ; ils ne replient pas le bloc.
  // Basé sur <details>/<summary> : clavier, lecteur d'écran et iPhone sans code en plus.
  import ChevronDown from '@lucide/svelte/icons/chevron-down'
  import { cn } from '$lib/utils.js'

  let {
    titre,
    nombre = null,
    seuil = 5,
    ouvert = undefined,
    sousTitre = '',
    class: classe = '',
    actions,
    children,
  } = $props()

  // État de départ calculé une seule fois : un nombre qui change ensuite ne referme pas une liste ouverte à la main.
  const depart = ouvert ?? (nombre === null ? true : nombre <= seuil)
  let ouvre = $state(depart)
</script>

<details
  bind:open={ouvre}
  class={cn('group min-w-0 rounded-2xl border bg-card', classe)}
  data-repliable
>
  <summary
    class="flex min-h-11 cursor-pointer list-none items-center gap-3 rounded-2xl px-4 py-2 select-none hover:bg-muted/40 [&::-webkit-details-marker]:hidden"
  >
    <ChevronDown
      class="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180"
      aria-hidden="true"
    />
    <span class="min-w-0 flex-1">
      <span class="block truncate text-base font-medium">{titre}</span>
      {#if sousTitre}<span class="block truncate text-sm text-muted-foreground">{sousTitre}</span>{/if}
    </span>
    {#if nombre !== null}
      <span
        class="shrink-0 rounded-full bg-muted px-2.5 py-0.5 text-sm tabular-nums text-muted-foreground"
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
  </summary>
  <div class="min-w-0 border-t px-2 py-2">
    {@render children?.()}
  </div>
</details>
