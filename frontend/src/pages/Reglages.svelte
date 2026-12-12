<script>
  // « Réglages » : ce qui n'est pas un service. Version, versions des outils, mode lecture seule, « Relancer le parcours »,
  // « Restaurer les réglages » (motif commun, docs/format.md § 8 : l'Anneau garde une copie de nuit), déconnexion.
  // 0.2.0 : écriture (lecture seule, réarmement après un échec) et journal des corrections du palier 2.
  // Aucun réglage d'usage (le parcours et les règles sont fixes). 0.1.1 (audit du 12/12/2026) : le bloc
  // « Restaurer les réglages » ne s'affiche qu'à partir du premier réglage d'usage (format.md : pas de tuile « à venir ») ;
  // le code et l'API restent prêts.
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import { dateCourte, nombre } from '$lib/format.js'

  let { session, deconnecter } = $props()

  // Nom affiché de chaque réglage d'usage (aucun pour l'instant)
  const NOMS = {}
  const nom = (cle) => NOMS[cle] ?? cle
  const AVEC_REGLAGES = Object.keys(NOMS).length > 0

  // ------------------------------------------------------------ outils et parcours
  let resume = $state(null)
  let erreurResume = $state('')
  let messageParcours = $state('')
  let enParcours = $state(false)

  async function lireResume() {
    try { resume = await api.get('/api/resume'); erreurResume = '' } catch (err) { erreurResume = err.message }
    lireJournal()
  }

  // ------------------------------------------------------------ corrections (palier 2)
  let journal = $state(null)          // { corrections: [...], bloquees }
  let messageRearmer = $state('')
  async function lireJournal() {
    try { journal = await api.get('/api/corrections') } catch { journal = null }
  }
  async function rearmer() {
    try {
      await api.post('/api/corrections/rearmer')
      messageRearmer = 'Corrections réarmées.'
    } catch (err) {
      messageRearmer = err.message
    }
    lireResume()
  }
  const ISSUES = { fait: 'faite', echec: 'échec', a_verifier: 'à vérifier', en_cours: 'en cours', remplacement: 'remplacement' }

  async function relancer() {
    enParcours = true
    messageParcours = ''
    try {
      const r = await api.post('/api/parcours')
      messageParcours = `Parcours terminé : ${nombre(r.vus)} fichiers vus, ${nombre(r.nouveaux)} nouveau${r.nouveaux > 1 ? 'x' : ''}, `
        + `${nombre(r.modifies)} modifié${r.modifies > 1 ? 's' : ''}, ${nombre(r.retires)} retiré${r.retires > 1 ? 's' : ''}`
        + (r.relances ? `, ${nombre(r.relances)} échec${r.relances > 1 ? 's' : ''} remis en file` : '')
        + (r.incomplet ? '. Un dossier n\'a pas pu être lu : rien n\'a été retiré.' : '.')
    } catch (err) {
      messageParcours = err.message
    }
    enParcours = false
    lireResume()
  }

  const OUTILS = [['dovi_tool', 'dovi_tool'], ['mkvmerge', 'mkvmerge'], ['ffprobe', 'ffmpeg (ffprobe)']]

  // ------------------------------------------------------------ restaurer
  let dates = $state(null)          // null : pas encore lu
  let choisie = $state('')
  let apercu = $state(null)         // { le, version, differences }
  let confirmer = $state(false)
  let messageRestaurer = $state('')
  let attente = $state(false)

  async function lireDates() {
    messageRestaurer = ''
    try {
      dates = (await api.get('/api/restaurer')).dates
      if (dates.length && !choisie) choisir(dates[0])
    } catch (err) {
      dates = []
      messageRestaurer = err.message
    }
  }

  async function choisir(le) {
    choisie = le
    apercu = null
    confirmer = false
    messageRestaurer = ''
    if (!le) return
    try {
      apercu = await api.get('/api/restaurer?le=' + encodeURIComponent(le))
    } catch (err) {
      messageRestaurer = err.message
    }
  }

  async function restaurer() {
    attente = true
    try {
      const r = await api.post('/api/restaurer', { le: choisie })
      messageRestaurer = `${r.appliques.length} réglage${r.appliques.length > 1 ? 's' : ''} restauré${r.appliques.length > 1 ? 's' : ''}`
        + (r.ignores.length ? ` ; ignoré${r.ignores.length > 1 ? 's' : ''} (valeur d'une autre version) : ${r.ignores.map(nom).join(', ')}.` : '.')
      apercu = { ...apercu, differences: [] }
    } catch (err) {
      messageRestaurer = err.message
    }
    confirmer = false
    attente = false
  }

  function valeur(v) {
    if (v === true) return 'oui'
    if (v === false) return 'non'
    if (v === '' || v === null || v === undefined) return '(vide)'
    if (Array.isArray(v)) return v.length ? v.join(', ') : '(vide)'
    return String(v)
  }

  const jour = (le) => new Date(le + 'T12:00:00').toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })

  onMount(() => {
    lireResume()
    if (AVEC_REGLAGES) lireDates()
  })
</script>

<header class="mb-5">
  <p class="etiquette">Projectionniste</p>
  <h1 class="titre">Réglages</h1>
</header>

<div class="grid gap-3 md:grid-cols-2 md:gap-4">
  <section class="flex min-w-0 flex-col gap-4 rounded-2xl border bg-card p-5" aria-label="Parcours">
    <div>
      <h2 class="text-lg font-semibold">Parcours du dossier des films</h2>
      <p class="mt-1 text-sm text-muted-foreground">
        Au démarrage, puis une fois par jour. Un fichier inchangé n'est pas relu ; un fichier modifié l'est ; un fichier disparu est retiré.
        Les échecs d'analyse sont remis en file par ce bouton.
      </p>
    </div>
    {#if resume?.dernier_parcours}
      <p class="text-sm text-muted-foreground">
        Dernier parcours : {dateCourte(resume.dernier_parcours.le)}, {nombre(resume.dernier_parcours.vus)} fichiers vus.
      </p>
    {/if}
    <div class="flex flex-wrap items-center gap-3">
      <Button size="lg" class="h-11 px-4" onclick={relancer} disabled={enParcours}>{enParcours ? 'Parcours en cours…' : 'Relancer le parcours'}</Button>
      {#if messageParcours}<p class="min-w-0 text-sm" role="status">{messageParcours}</p>{/if}
    </div>
  </section>

  <section class="flex min-w-0 flex-col gap-3 rounded-2xl border bg-card p-5" aria-label="Écriture">
    <h2 class="text-lg font-semibold">Écriture</h2>
    <p class="text-sm">
      {#if session.lecture_seule}
        <span class="font-medium">Lecture seule</span> ({session.origine_lecture_seule}) : aucune correction.
      {:else}
        Corrections permises, sur ton bouton seulement.
      {/if}
    </p>
    <p class="text-sm text-muted-foreground">
      Une correction remplace le film par sa copie corrigée (sans réencodage) et met l'original dans la corbeille #recycle du dossier des films.
      Rien n'est jamais effacé : la corbeille se vide selon ses réglages. L'analyse, elle, ne touche jamais aux films.
    </p>
    {#if journal?.bloquees}
      <p class="text-sm text-destructive">Une correction a échoué : les corrections sont bloquées.</p>
      <div><Button size="lg" class="h-11 px-4" onclick={rearmer}>Réarmer les corrections</Button></div>
    {/if}
    {#if messageRearmer}<p class="text-sm" role="status">{messageRearmer}</p>{/if}
  </section>

  <section class="flex min-w-0 flex-col gap-3 rounded-2xl border bg-card p-5 md:col-span-2" aria-label="Journal des corrections">
    <h2 class="text-lg font-semibold">Journal des corrections</h2>
    {#if !journal || journal.corrections.length === 0}
      <p class="text-sm text-muted-foreground">Aucune correction pour l'instant.</p>
    {:else}
      <ul class="flex flex-col divide-y rounded-xl border" aria-label="Corrections">
        {#each journal.corrections as c (c.id)}
          <li class="flex min-w-0 flex-col gap-0.5 px-3 py-2 text-sm">
            <span class="break-words font-medium">{c.titre}</span>
            <span class="text-muted-foreground">
              {dateCourte(c.debut)} · {ISSUES[c.etat] ?? c.etat}{c.duree_s ? ` · ${Math.round(c.duree_s / 60)} min` : ''}
            </span>
            {#if c.message}<span class="min-w-0 break-words text-muted-foreground">{c.message}</span>{/if}
            {#if c.plex}<span class="min-w-0 break-words text-muted-foreground">{c.plex}</span>{/if}
          </li>
        {/each}
      </ul>
    {/if}
  </section>

  <section class="flex min-w-0 flex-col gap-3 rounded-2xl border bg-card p-5 md:col-span-2" aria-label="Outils">
    <div>
      <h2 class="text-lg font-semibold">Outils de l'image</h2>
      <p class="mt-1 text-sm text-muted-foreground">Versions figées dans l'image, lues au démarrage.</p>
    </div>
    {#if resume}
      <dl class="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-3">
        {#each OUTILS as [cle, libelle]}
          <div class="min-w-0">
            <dt class="text-sm text-muted-foreground">{libelle}</dt>
            <dd class="truncate font-medium tabular-nums">{resume.outils?.[cle] ?? 'absent'}</dd>
          </div>
        {/each}
      </dl>
    {:else}
      <p class="text-sm text-muted-foreground" role="status">{erreurResume || 'Lecture des versions…'}</p>
    {/if}
  </section>

  {#if AVEC_REGLAGES}
  <section class="flex min-w-0 flex-col gap-4 rounded-2xl border bg-card p-5 md:col-span-2" aria-label="Restaurer les réglages">
    <div>
      <h2 class="text-lg font-semibold">Restaurer les réglages</h2>
      <p class="mt-1 text-sm text-muted-foreground">Reprendre les réglages d'un jour gardé par l'Anneau.</p>
    </div>
    {#if dates === null}
      <p class="text-sm text-muted-foreground" role="status">Lecture des sauvegardes…</p>
    {:else if dates.length === 0}
      <p class="text-sm text-muted-foreground" role="status">{messageRestaurer || "L'Anneau n'a encore aucune sauvegarde de Projectionniste."}</p>
      <div><Button variant="outline" size="lg" class="h-11 px-4" onclick={lireDates}>Réessayer</Button></div>
    {:else}
      <label class="flex flex-col gap-1.5 text-sm">
        Sauvegarde du
        <select
          id="date-sauvegarde"
          value={choisie}
          onchange={(e) => choisir(e.currentTarget.value)}
          class="h-11 min-w-0 rounded-lg border border-input bg-card px-3 text-base outline-none focus:border-ring"
        >
          {#each dates as d}<option value={d}>{jour(d)}</option>{/each}
        </select>
      </label>
      {#if apercu}
        {#if apercu.differences.length === 0}
          <p class="text-sm text-muted-foreground">Rien ne diffère des réglages actuels.</p>
        {:else}
          <ul class="flex flex-col divide-y rounded-xl border" aria-label="Différences">
            {#each apercu.differences as d}
              <li class="flex min-w-0 flex-col gap-0.5 px-3 py-2 text-sm">
                <span class="font-medium">{nom(d.cle)}</span>
                <span class="min-w-0 break-words text-muted-foreground">
                  {valeur(d.actuel)} <span aria-hidden="true">→</span><span class="sr-only">devient</span> <span class="text-foreground">{valeur(d.sauve)}</span>
                </span>
              </li>
            {/each}
          </ul>
          {#if confirmer}
            <div class="flex flex-wrap items-center gap-2" role="group" aria-label="Confirmer la restauration">
              <span class="text-sm">Remplacer {apercu.differences.length} réglage{apercu.differences.length > 1 ? 's' : ''} ?</span>
              <Button size="lg" class="h-11 px-4" onclick={restaurer} disabled={attente}>Confirmer</Button>
              <Button variant="outline" size="lg" class="h-11 px-4" onclick={() => (confirmer = false)}>Annuler</Button>
            </div>
          {:else}
            <div><Button variant="outline" size="lg" class="h-11 px-4" onclick={() => (confirmer = true)}>Restaurer</Button></div>
          {/if}
        {/if}
      {/if}
      {#if messageRestaurer}<p class="text-sm" role="status">{messageRestaurer}</p>{/if}
    {/if}
  </section>
  {/if}
</div>

<p class="mt-6 flex items-center justify-between gap-3 text-sm text-muted-foreground">
  <span>Projectionniste {session.version}</span>
  <Button variant="outline" size="lg" class="h-11 px-4" onclick={deconnecter}>Se déconnecter</Button>
</p>
