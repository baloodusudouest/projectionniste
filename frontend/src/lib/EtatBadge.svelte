<script>
  // Pastille d'état d'un film (Badge du socle) : le libellé est toujours écrit, jamais la seule couleur.
  // Violet de l'appli pour « à corriger », ambre pour « à vérifier » (attention), vert pour ce qui est bon,
  // rouge seulement pour un échec (le rouge et l'orange sont réservés aux alertes).
  import { Badge } from '$lib/components/ui/badge/index.js'

  let { etat, libelle } = $props()
  const styles = {
    a_corriger: 'border-app-texte/60 text-app-texte',
    a_verifier: 'border-attention/50 text-attention',
    correct: 'border-valide/50 text-valide',
    corrige: 'border-valide/50 text-valide',
    echec: 'border-destructive/60 text-destructive',
    echec_correction: 'border-destructive/60 text-destructive',
    en_cours: 'border-foreground/40 text-foreground',
  }
</script>

<Badge variant="outline" class="h-6 px-2.5 {styles[etat] ?? 'text-muted-foreground'}">{libelle}</Badge>
