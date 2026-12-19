<script>
  // « Réglages » : ce qui n'est pas un service. Version, versions des outils, mode lecture seule, « Relancer le parcours »,
  // « Restaurer les réglages » (motif commun, docs/format.md § 8 : l'Anneau garde une copie de nuit), déconnexion.
  // 0.2.0 : écriture (lecture seule, réarmement après un échec) et journal des corrections du palier 2.
  // 0.5.0 : premier réglage d'usage, « Corriger automatiquement les films trouvés » (interrupteur, éteint par défaut),
  // dans la tuile « Réglages » (format.md § 8 : un seul bouton plein « Enregistrer », inactif tant que rien n'a changé).
  // Le bloc « Restaurer les réglages » s'affiche donc désormais (0.1.1 : il attendait le premier réglage d'usage).
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import { dateCourte, nombre } from '$lib/format.js'
  import ToutAjouter from '$lib/ToutAjouter.svelte'
  import Repliable from '$lib/components/Repliable.svelte'

  let { session, deconnecter } = $props()

  // Nom affiché de chaque réglage d'usage
  const NOMS = { corriger_auto: 'Corriger automatiquement les films trouvés' }
  const nom = (cle) => NOMS[cle] ?? cle
  const AVEC_REGLAGES = Object.keys(NOMS).length > 0

  // ------------------------------------------------------------ réglages d'usage
  let reglages = $state(null)
  let brouillon = $state({ corriger_auto: false })
  let messageReglages = $state('')
  let enregistrement = $state(false)
  const modifie = $derived(reglages && JSON.stringify(brouillon) !== JSON.stringify(reglages))

  async function lireReglages() {
    try {
      reglages = (await api.get('/api/reglages')).reglages
      brouillon = { ...reglages }
    } catch (err) {
      messageReglages = err.message
    }
  }

  async function enregistrer(e) {
    e.preventDefault()
    enregistrement = true
    try {
      reglages = (await api.put('/api/reglages', brouillon)).reglages
      brouillon = { ...reglages }
      messageReglages = 'Réglages enregistrés.'
    } catch (err) {
      messageReglages = err.message
    }
    enregistrement = false
    lireResume()
  }
  const horsFile = $derived(resume?.corrections?.file?.hors_file ?? 0)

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
    lireReglages()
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

  <section class="flex min-w-0 flex-col gap-4 rounded-2xl border bg-card p-5 md:col-span-2" aria-label="Réglages">
    <div>
      <h2 class="text-lg font-semibold">Réglages</h2>
      <p class="mt-1 text-sm text-muted-foreground">Ils se changent ici. L'Anneau en garde une copie chaque nuit.</p>
    </div>
    {#if !reglages}
      <p class="text-sm text-muted-foreground" role="status">{messageReglages || 'Lecture des réglages…'}</p>
    {:else}
      <form class="flex flex-col gap-3" onsubmit={enregistrer}>
        <div class="flex items-center justify-between gap-3 text-sm">
          <span id="libelle-auto" class="min-w-0 font-medium">{nom('corriger_auto')}</span>
          <button
            type="button"
            role="switch"
            aria-checked={brouillon.corriger_auto}
            aria-labelledby="libelle-auto"
            onclick={() => (brouillon.corriger_auto = !brouillon.corriger_auto)}
            class="inline-flex h-11 w-14 shrink-0 items-center justify-center rounded-full"
          >
            <span class="relative inline-flex h-7 w-12 items-center rounded-full border transition-colors
                         {brouillon.corriger_auto ? 'border-transparent bg-primary' : 'bg-muted'}">
              <span class="inline-block size-5 rounded-full transition-transform
                           {brouillon.corriger_auto ? 'translate-x-6 bg-primary-foreground' : 'translate-x-1 bg-foreground'}"></span>
            </span>
          </button>
        </div>
        <p class="text-sm text-muted-foreground">
          Allumé : chaque film trouvé « à corriger » à la fin de son analyse entre dans la file, puis il est corrigé à son tour,
          un film à la fois. Éteint : rien ne part sans ton bouton.
        </p>
        {#if reglages.corriger_auto && horsFile > 0 && !resume?.corrections?.refus?.length}
          <p class="text-sm">Les films déjà « à corriger » n'y sont pas ajoutés d'office :</p>
          <ToutAjouter n={horsFile} relire={lireResume} />
        {/if}
        <div class="flex flex-wrap items-center gap-3">
          <Button type="submit" size="lg" class="h-11 px-4" disabled={!modifie || enregistrement}>{enregistrement ? 'Enregistrement…' : 'Enregistrer'}</Button>
          {#if messageReglages}<p class="text-sm" role="status">{messageReglages}</p>{/if}
        </div>
      </form>
    {/if}
  </section>

  <section class="flex min-w-0 flex-col gap-3 md:col-span-2" aria-label="Journal des corrections">
    {#if !journal || journal.corrections.length === 0}
      <div class="rounded-2xl border bg-card p-5">
        <h2 class="text-lg font-semibold">Journal des corrections</h2>
        <p class="mt-3 text-sm text-muted-foreground">Aucune correction pour l'instant.</p>
      </div>
    {:else}
      <Repliable titre="Journal des corrections" nombre={journal.corrections.length}>
      <ul class="flex flex-col divide-y" aria-label="Corrections">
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
      </Repliable>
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
          <Repliable titre="Différences" nombre={apercu.differences.length}>
          <ul class="flex flex-col divide-y" aria-label="Différences">
            {#each apercu.differences as d}
              <li class="flex min-w-0 flex-col gap-0.5 px-3 py-2 text-sm">
                <span class="font-medium">{nom(d.cle)}</span>
                <span class="min-w-0 break-words text-muted-foreground">
                  {valeur(d.actuel)} <span aria-hidden="true">→</span><span class="sr-only">devient</span> <span class="text-foreground">{valeur(d.sauve)}</span>
                </span>
              </li>
            {/each}
          </ul>
          </Repliable>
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
