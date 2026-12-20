<script>
  // Vide (socle 0.13.0) : ce qu'une liste montre quand elle n'a rien. Une phrase qui dit pourquoi, une précision
  // facultative, et au plus UNE action sur place (bouton plein, ou lien) : jamais « va chercher le bouton plus haut ».
  // « Rien à traiter » est une bonne nouvelle : pas d'action, seulement la phrase (et `ton="calme"`).
  // action : { libelle, onclick } ou { libelle, href }.
  import { Button } from '$lib/components/ui/button/index.js'
  import { cn } from '$lib/utils.js'

  let { titre, texte = '', action = null, ton = 'appel', class: classe = '', children } = $props()
</script>

<div
  class={cn(
    'flex min-w-0 flex-col items-center gap-3 rounded-2xl px-5 py-8 text-center',
    ton === 'calme' ? 'border bg-card' : 'border border-dashed',
    classe,
  )}
>
  {@render children?.()}
  <p class="max-w-prose text-courant">{titre}</p>
  {#if texte}<p class="max-w-prose text-secondaire text-muted-foreground">{texte}</p>{/if}
  {#if action}
    {#if action.href}
      <Button href={action.href} size="lg">{action.libelle}</Button>
    {:else}
      <Button onclick={action.onclick} size="lg">{action.libelle}</Button>
    {/if}
  {/if}
</div>
