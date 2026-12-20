<script>
  // Champ de formulaire (socle 0.13.0, repris de Bastide 1.11) : libellé au-dessus, aide ou erreur en dessous, le contrôle
  // (input, select, textarea) en enfant. Le libellé est relié au contrôle par for/id.
  // `erreur` : message écrit sous le champ, en rouge ; le contrôle reçoit aria-invalid et aria-describedby, le lecteur
  // d'écran le lit avec le champ. Une erreur rendue par le serveur avec `champ` (voir api.js) vient se poser ici.
  // Audit du 12/12/2026 : avant, l'erreur partait dans un bandeau commun, loin du champ en cause.
  import { onMount } from 'svelte'
  import { cn } from '$lib/utils.js'

  let { label, aide = '', erreur = '', class: classe = '', children } = $props()
  const uid = $props.id()
  const idControle = 'champ-' + uid
  const idAide = 'aide-' + uid
  const idErreur = 'erreur-' + uid
  let racine = $state(null)

  // Relie le libellé, l'aide et l'erreur au premier contrôle ; refait la liaison si le contrôle change ({#if} dans l'enfant).
  function relier() {
    const controle = racine?.querySelector('input, select, textarea')
    if (!controle) return
    if (!controle.id) controle.id = idControle
    racine.querySelector('label')?.setAttribute('for', controle.id)
    const decrit = [erreur && idErreur, aide && idAide].filter(Boolean).join(' ')
    if (decrit) controle.setAttribute('aria-describedby', decrit)
    else controle.removeAttribute('aria-describedby')
    if (erreur) controle.setAttribute('aria-invalid', 'true')
    else controle.removeAttribute('aria-invalid')
  }
  onMount(() => {
    const observateur = new MutationObserver(relier)
    observateur.observe(racine, { childList: true, subtree: true })
    return () => observateur.disconnect()
  })
  $effect(() => {
    erreur
    aide
    relier()
  })
</script>

<div bind:this={racine} class={cn('flex min-w-0 flex-col gap-1.5 text-secondaire', classe)}>
  <label for={idControle} class="min-w-0">{label}</label>
  {@render children?.()}
  {#if erreur}
    <span id={idErreur} class="text-petit text-destructive">{erreur}</span>
  {/if}
  {#if aide}
    <span id={idAide} class="text-petit text-muted-foreground">{aide}</span>
  {/if}
</div>
