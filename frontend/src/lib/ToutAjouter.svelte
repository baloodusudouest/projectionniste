<script>
  // « Tout ajouter à la file » (0.5.0), dans « À traiter › À corriger » : chaque film « à corriger » pas encore dans la file,
  // dans l'ordre de la liste. Les échecs de correction n'y vont pas (ils ne sont pas « à corriger »). Utile avec ou sans la
  // correction automatique. Écrit chez l'appli seulement (sa file) : permis en lecture seule, la correction elle-même est refusée.
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import { nombre, pluriel } from '$lib/format.js'
  import { rafraichir } from '$lib/rafraichir.svelte.js'

  let { n = 0, plein = true, relire = () => {}, ondeconnecte = () => {} } = $props()

  let message = $state('')
  let attente = $state(false)

  async function ajouter() {
    attente = true
    message = ''
    try {
      const r = await api.post('/api/file/tout')
      message = r.ajoutes
        ? `${nombre(r.ajoutes)} ${pluriel(r.ajoutes, 'film ajouté', 'films ajoutés')} à la file.`
        : 'Rien à ajouter : tous les films à corriger sont déjà dans la file.'
      rafraichir()
      relire()
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
    attente = false
  }
</script>

{#if n > 0 || message}
  <div class="flex min-w-0 flex-wrap items-center gap-3">
    {#if n > 0}
      <Button variant={plein ? 'default' : 'outline'} onclick={ajouter} disabled={attente}>Tout ajouter à la file</Button>
      <span class="text-secondaire text-muted-foreground">{nombre(n)} {pluriel(n, 'film à corriger hors de la file', 'films à corriger hors de la file')}</span>
    {/if}
    {#if message}<p class="min-w-0 text-secondaire" role="status">{message}</p>{/if}
  </div>
{/if}
