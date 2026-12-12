<script>
  // Pastille d'état d'un film : le libellé est toujours écrit (jamais la seule couleur).
  let { etat, libelle } = $props()
  const styles = {
    a_corriger: 'border-transparent bg-primary text-primary-foreground',
    a_verifier: 'border-attention/50 text-attention',
    correct: 'border-valide/50 text-valide',
    echec: 'border-destructive/60 text-destructive',
    echec_correction: 'border-destructive/60 text-destructive',
    corrige: 'border-valide/50 text-valide',
    en_cours: 'border-foreground/40 text-foreground',
  }
</script>

<span class="inline-flex shrink-0 items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap {styles[etat] ?? 'text-muted-foreground'}">
  {libelle}
</span>
