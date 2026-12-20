<script>
  // File de corrections (0.5.0, dossier § H), sous la correction en cours dans la Salle : les films qui attendent leur
  // tour, dans l'ordre (« auto » : ajouté par la correction automatique), « Retirer » (geste qui retire : appui maintenu
  // ou deux temps), la pause et sa raison, les derniers films sortis sans correction. « Tout ajouter à la file » est dans
  // À traiter (0.7.0 : ce qui attend une décision n'est plus dans la Salle).
  import { api } from '$lib/api.js'
  import BoutonMaintenu from '$lib/components/BoutonMaintenu.svelte'
  import { nombre, pluriel, titreDe } from '$lib/format.js'
  import Repliable from '$lib/components/Repliable.svelte'
  import { rafraichir } from '$lib/rafraichir.svelte.js'

  let { corrections, relire = () => {}, ondeconnecte = () => {} } = $props()

  const file = $derived(corrections?.file)
  let message = $state('')
  let attente = $state(null)          // id du film qu'on retire

  async function retirer(f) {
    attente = f.film_id
    message = ''
    try {
      await api.post(`/api/file/${f.film_id}/retirer`)
      message = `« ${titreDe(f)} » retiré de la file.`
    } catch (err) {
      if (err.statut === 401) ondeconnecte()
      else message = err.message
    }
    attente = null
    rafraichir()
    relire()
  }
</script>

{#if file}
  {#if file.pause}
    <p class="rounded-xl border border-attention/50 px-3 py-2 text-secondaire text-attention" role="status">File en pause : {file.pause}</p>
  {/if}
  {#if file.films.length}
    <div class="flex min-w-0 flex-col gap-2">
      <Repliable titre="File d'attente" sousTitre="{nombre(file.films.length)} {pluriel(file.films.length, 'film', 'films')}, un par un dans l'ordre" nombre={file.films.length}>
        <ol class="flex flex-col divide-y" aria-label="File de corrections">
          {#each file.films as f (f.film_id)}
            <li class="flex min-w-0 items-center justify-between gap-3 py-1 pl-3 pr-1">
              <span class="flex min-w-0 items-baseline gap-2">
                <span class="shrink-0 tabular-nums text-muted-foreground">{f.position}.</span>
                <span class="min-w-0 break-words">
                  {titreDe(f)}
                  {#if f.origine === 'auto'}
                    <span class="ml-1 inline-block rounded-full border px-2 text-petit text-muted-foreground" title="Ajouté par la correction automatique">auto</span>
                  {/if}
                </span>
              </span>
              <BoutonMaintenu forme="icone" nom="Retirer {titreDe(f)} de la file" disabled={attente === f.film_id} onconfirme={() => retirer(f)} />
            </li>
          {/each}
        </ol>
      </Repliable>
    </div>
  {/if}
  {#if file.sortis?.length}
    <ul class="flex flex-col gap-1 text-secondaire text-muted-foreground" aria-label="Sortis de la file">
      {#each file.sortis.slice(0, 3) as s}
        <li class="min-w-0 break-words">Sorti de la file : « {titreDe(s)} », {s.raison}</li>
      {/each}
    </ul>
  {/if}
  {#if message}<p class="text-secondaire" role="status">{message}</p>{/if}
{/if}
