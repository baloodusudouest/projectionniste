<script>
  // Attente (socle 0.13.0) : la forme de l'écran pendant la lecture, au lieu d'une ligne « Lecture… » suivie d'un saut.
  // forme : « tuiles » (grille de tuiles, `nombre` tuiles) ou « liste » (`nombre` lignes). Le texte `libelle` est lu
  // par les lecteurs d'écran (role="status"), les blocs gris sont cachés pour eux. Rien ne bouge si l'appareil demande
  // de réduire les animations (app.css).
  import { cn } from '$lib/utils.js'

  let { forme = 'tuiles', nombre = 3, libelle = 'Lecture…', class: classe = '' } = $props()
  const blocs = $derived(Array.from({ length: Math.max(1, nombre) }, (_, i) => i))
  const largeurs = ['w-3/5', 'w-2/5', 'w-1/2', 'w-2/3', 'w-1/3']
</script>

<div role="status" aria-live="polite" aria-busy="true" class={cn('min-w-0', classe)}>
  <span class="sr-only">{libelle}</span>
  {#if forme === 'liste'}
    <ul class="flex flex-col divide-y rounded-2xl border bg-card" aria-hidden="true">
      {#each blocs as i}
        <li class="flex items-center justify-between gap-3 px-4 py-3">
          <span class={cn('attente h-4 rounded-md', largeurs[i % largeurs.length])}></span>
          <span class="attente h-4 w-12 rounded-md"></span>
        </li>
      {/each}
    </ul>
  {:else}
    <div class="grid grid-cols-2 gap-3 md:grid-cols-3 md:gap-4" aria-hidden="true">
      {#each blocs as i}
        <div class="flex h-28 flex-col justify-between rounded-2xl border bg-card p-5">
          <span class="attente h-3 w-1/3 rounded-md"></span>
          <span class="attente h-8 w-1/2 rounded-md"></span>
        </div>
      {/each}
    </div>
  {/if}
</div>
