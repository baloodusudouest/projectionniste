<script>
  // Interrupteur oui/non (rôle « switch »), au clavier et au lecteur d'écran. `libelleId` : id du texte qui le nomme.
  import { cn } from '$lib/utils.js'

  let { coche = $bindable(false), libelleId = undefined, label = undefined, disabled = false, onchange, class: classe = '' } = $props()
</script>

<button
  type="button"
  role="switch"
  aria-checked={coche}
  aria-labelledby={libelleId}
  aria-label={libelleId ? undefined : label}
  {disabled}
  onclick={() => { coche = !coche; onchange?.(coche) }}
  class={cn('relative inline-flex h-7 w-12 shrink-0 before:absolute before:inset-x-0 before:-inset-y-2 before:content-[\'\'] items-center rounded-full border border-primary transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50', coche ? 'bg-primary' : 'bg-muted', classe)}
>
  <span class="inline-block size-5 rounded-full transition-transform {coche ? 'translate-x-6 bg-primary-foreground' : 'translate-x-1 bg-foreground'}"></span>
</button>
