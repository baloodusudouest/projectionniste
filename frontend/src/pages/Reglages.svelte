<script>
  // « Réglages » (socle 0.17.0, format.md § 8) : seulement ce qui est propre à l'appli, regroupé par fonction ; puis le
  // commun, toujours dans cet ordre : Restaurer les réglages, Journal, lignes d'état, version et déconnexion.
  //  - « La correction » : l'interrupteur de la correction automatique (un seul « Enregistrer », en pourtour seul tant que
  //    rien n'a changé), « Réarmer » si une correction a échoué, « Relancer le parcours » du dossier des films.
  //  - Projectionniste n'a aucun réglage secret (seul `corriger_auto`).
  //  - Le Journal remplace le « Journal des corrections » : les corrections y sont reprises, sans perte (0.7.0).
  //  - Aucun nom de variable, d'identifiant ni de date au format machine à l'écran.
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { NOM_APPLI } from '$lib/config.js'
  import { dateCourte, dateHeure } from '$lib/dates.ts'
  import { nombre, pluriel } from '$lib/format.js'
  import { maj, rafraichir } from '$lib/rafraichir.svelte.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import Champ from '$lib/components/Champ.svelte'
  import Interrupteur from '$lib/components/Interrupteur.svelte'
  import Journal from '$lib/components/Journal.svelte'
  import ToutAjouter from '$lib/ToutAjouter.svelte'

  let { session, deconnecter, onversion = () => {} } = $props()

  // Noms affichés des réglages : la table du serveur (`noms`, la même que celle du Journal) ; à défaut, celle d'ici.
  // Jamais le nom technique d'une clé inconnue.
  const NOMS_LOCAUX = { corriger_auto: 'Corriger automatiquement les films trouvés' }
  let noms = $state({})
  const nom = (cle) => noms[cle] ?? NOMS_LOCAUX[cle] ?? 'Un autre réglage'

  // ------------------------------------------------------------ réglages d'usage
  let reglages = $state(null)
  let brouillon = $state({ corriger_auto: false })
  let messageReglages = $state('')
  let enregistrement = $state(false)
  let journal = $state(null)           // le Journal est rechargé par journal.lire(), jamais recréé
  const modifie = $derived(!!reglages && brouillon.corriger_auto !== reglages.corriger_auto)

  function prendre(r, tableau) {
    if (tableau) noms = tableau
    reglages = { corriger_auto: !!r.corriger_auto }
    brouillon = { ...reglages }
  }

  async function lireReglages() {
    try {
      const rep = await api.get('/api/reglages')
      prendre(rep.reglages, rep.noms)
    } catch (err) {
      messageReglages = err.message
    }
  }

  async function enregistrer(e) {
    e.preventDefault()
    enregistrement = true
    try {
      prendre((await api.put('/api/reglages', { ...brouillon })).reglages)
      messageReglages = 'Réglage enregistré.'
      journal?.lire()
      rafraichir()
    } catch (err) {
      messageReglages = err.message
    }
    enregistrement = false
  }

  // ------------------------------------------------------------ parcours et réarmement
  let resume = $state(null)
  let messageParcours = $state('')
  let enParcours = $state(false)
  let messageRearmer = $state('')
  let bloquees = $state(false)

  async function lireResume() {
    try { resume = await api.get('/api/resume') } catch { /* le bloc se tait */ }
    try { bloquees = !!(await api.get('/api/corrections')).bloquees } catch { /* idem */ }
  }
  $effect(() => { maj.n; lireResume() })
  const horsFile = $derived(resume?.corrections?.file?.hors_file ?? 0)

  async function rearmer() {
    try {
      await api.post('/api/corrections/rearmer')
      messageRearmer = 'Corrections réarmées.'
      journal?.lire()
    } catch (err) {
      messageRearmer = err.message
    }
    rafraichir()
  }

  async function relancer() {
    enParcours = true
    messageParcours = ''
    try {
      const r = await api.post('/api/parcours')
      messageParcours = `Parcours terminé : ${nombre(r.vus)} fichiers vus, ${nombre(r.nouveaux)} nouveau${r.nouveaux > 1 ? 'x' : ''}, `
        + `${nombre(r.modifies)} modifié${r.modifies > 1 ? 's' : ''}, ${nombre(r.retires)} retiré${r.retires > 1 ? 's' : ''}`
        + (r.relances ? `, ${nombre(r.relances)} ${pluriel(r.relances, 'échec remis', 'échecs remis')} en file` : '')
        + (r.incomplet ? '. Un dossier n\'a pas pu être lu : rien n\'a été retiré.' : '.')
    } catch (err) {
      messageParcours = err.message
    }
    enParcours = false
    rafraichir()
  }

  const OUTILS = [['dovi_tool', 'dovi_tool'], ['mkvmerge', 'mkvmerge'], ['ffprobe', 'ffmpeg']]

  // ------------------------------------------------------------ restaurer
  let dates = $state(null)          // null : pas encore demandé
  let choisie = $state('')
  let apercu = $state(null)         // { le, version, differences }
  let confirmer = $state(false)
  let messageRestaurer = $state('')
  let attente = $state(false)
  let lectureDates = $state(false)

  async function lireDates() {
    messageRestaurer = ''
    lectureDates = true
    try {
      dates = (await api.get('/api/restaurer')).dates
      if (dates.length && !choisie) await choisir(dates[0])
    } catch (err) {
      dates = []
      messageRestaurer = err.message
    }
    lectureDates = false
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
      prendre(r.reglages)
      messageRestaurer = `${r.appliques.length} réglage${r.appliques.length > 1 ? 's' : ''} restauré${r.appliques.length > 1 ? 's' : ''}`
        + (r.ignores.length ? ` ; ignoré${r.ignores.length > 1 ? 's' : ''} (valeur d'une autre version) : ${r.ignores.map(nom).join(', ')}.` : '.')
      apercu = { ...apercu, differences: [] }
      journal?.lire()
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

  // ------------------------------------------------------------ lignes d'état (GET /api/etat)
  let etat = $state(null)
  let erreurEtat = $state(false)
  async function lireEtat() {
    try { etat = await api.get('/api/etat') } catch { erreurEtat = true }
  }
  const lectureSeule = $derived(etat ? etat.lecture_seule : session.lecture_seule)

  onMount(() => {
    lireReglages()
    lireEtat()
  })
</script>

<header class="mb-5">
  <h1 class="titre">Réglages</h1>
</header>

<div class="grid gap-3 md:grid-cols-2 md:gap-4">
  <section class="flex min-w-0 flex-col gap-4 rounded-2xl border bg-card p-5 md:col-span-2" aria-label="La correction">
    <div>
      <h2 class="text-intertitre font-semibold">La correction</h2>
      <p class="mt-1 text-secondaire text-muted-foreground">
        Une correction remplace le film par sa copie corrigée (sans réencodage) et met l'original dans la corbeille du dossier des films.
        Rien n'est jamais effacé. L'analyse, elle, ne touche jamais aux films.
      </p>
    </div>

    {#if !reglages}
      <p class="text-secondaire text-muted-foreground" role="status">{messageReglages || 'Lecture des réglages…'}</p>
    {:else}
      <form class="flex flex-col gap-3" onsubmit={enregistrer}>
        <div class="flex items-center justify-between gap-3 text-secondaire">
          <span id="libelle-auto" class="min-w-0 font-medium">{nom('corriger_auto')}</span>
          <Interrupteur bind:coche={brouillon.corriger_auto} libelleId="libelle-auto" />
        </div>
        <p class="text-secondaire text-muted-foreground">
          Allumé : chaque film trouvé « à corriger » à la fin de son analyse entre dans la file, puis il est corrigé à son tour,
          un film à la fois. Éteint : rien ne part sans ton bouton.
        </p>
        {#if reglages.corriger_auto && horsFile > 0 && !resume?.corrections?.refus?.length}
          <p class="text-secondaire">Les films déjà « à corriger » n'y sont pas ajoutés d'office :</p>
          <ToutAjouter n={horsFile} plein={false} relire={lireResume} />
        {/if}
        <div class="flex flex-wrap items-center gap-3">
          <Button type="submit" attente={!modifie} disabled={enregistrement}>{enregistrement ? 'Enregistrement…' : 'Enregistrer'}</Button>
          {#if messageReglages}<p class="text-secondaire" role="status">{messageReglages}</p>{/if}
        </div>
      </form>
    {/if}

    {#if bloquees}
      <div class="flex flex-col items-start gap-2 border-t pt-4">
        <p class="text-secondaire text-destructive">Une correction a échoué : les corrections sont bloquées.</p>
        <Button variant="relancer" onclick={rearmer}>Réarmer les corrections</Button>
      </div>
    {/if}
    {#if messageRearmer}<p class="text-secondaire" role="status">{messageRearmer}</p>{/if}

    <div class="flex flex-col items-start gap-2 border-t pt-4">
      <p class="text-secondaire text-muted-foreground">
        Le dossier des films est parcouru au démarrage, puis une fois par jour : un fichier inchangé n'est pas relu, un fichier modifié l'est,
        un fichier disparu est retiré. « Relancer le parcours » remet aussi en file les échecs d'analyse.
        {#if resume?.dernier_parcours}Dernier parcours : {dateHeure(resume.dernier_parcours.le)}, {nombre(resume.dernier_parcours.vus)} fichiers vus.{/if}
      </p>
      <div class="flex flex-wrap items-center gap-3">
        <Button variant="relancer" onclick={relancer} disabled={enParcours}>{enParcours ? 'Parcours en cours…' : 'Relancer le parcours'}</Button>
        {#if messageParcours}<p class="min-w-0 text-secondaire" role="status">{messageParcours}</p>{/if}
      </div>
    </div>
  </section>

  <section class="flex min-w-0 flex-col gap-4 rounded-2xl border bg-card p-5 md:col-span-2" aria-label="Restaurer les réglages">
    <div>
      <h2 class="text-intertitre font-semibold">Restaurer les réglages</h2>
      <p class="mt-1 text-secondaire text-muted-foreground">Reprendre les réglages d'un jour gardé par l'Anneau. Seuls les réglages de l'appli changent.</p>
    </div>
    {#if dates === null}
      <div><Button variant="outline" onclick={lireDates} disabled={lectureDates}>{lectureDates ? 'Lecture…' : 'Voir les sauvegardes'}</Button></div>
    {:else if dates.length === 0}
      <p class="text-secondaire text-muted-foreground" role="status">{messageRestaurer || "L'Anneau n'a encore aucune sauvegarde de cette appli."}</p>
      <div><Button variant="outline" onclick={lireDates} disabled={lectureDates}>Vérifier</Button></div>
    {:else}
      <Champ label="Sauvegarde du">
        <select
          id="date-sauvegarde"
          value={choisie}
          onchange={(e) => choisir(e.currentTarget.value)}
          class="h-11 min-w-0 rounded-lg border border-input bg-card px-3 text-courant outline-none focus:border-ring md:h-10"
        >
          {#each dates as d}<option value={d}>{dateCourte(d)}</option>{/each}
        </select>
      </Champ>
      {#if apercu}
        {#if apercu.differences.length === 0}
          <p class="text-secondaire text-muted-foreground">Rien ne diffère des réglages actuels.</p>
        {:else}
          <ul class="flex flex-col divide-y rounded-xl border" aria-label="Différences">
            {#each apercu.differences as d}
              <li class="flex min-w-0 flex-col gap-0.5 px-3 py-2 text-secondaire">
                <span class="font-medium">{nom(d.cle)}</span>
                <span class="min-w-0 break-words text-muted-foreground">
                  {valeur(d.actuel)} <span aria-hidden="true">→</span><span class="sr-only">devient</span> <span class="text-foreground">{valeur(d.sauve)}</span>
                </span>
              </li>
            {/each}
          </ul>
          {#if confirmer}
            <div class="flex flex-wrap items-center gap-2" role="group" aria-label="Confirmer la restauration">
              <span class="text-secondaire">Remplacer {apercu.differences.length} réglage{apercu.differences.length > 1 ? 's' : ''} ?</span>
              <Button variant="valider" onclick={restaurer} disabled={attente}>Confirmer</Button>
              <Button variant="outline" onclick={() => (confirmer = false)}>Annuler</Button>
            </div>
          {:else}
            <div><Button onclick={() => (confirmer = true)}>Restaurer</Button></div>
          {/if}
        {/if}
      {/if}
      {#if messageRestaurer}<p class="text-secondaire" role="status">{messageRestaurer}</p>{/if}
    {/if}
  </section>

  <div class="min-w-0 md:col-span-2"><Journal bind:this={journal} onchange={() => { lireReglages(); rafraichir() }} /></div>

  <section class="rounded-2xl border bg-card p-5 md:col-span-2" aria-label="État">
    <h2 class="text-intertitre font-semibold">État</h2>
    <dl class="mt-3 grid gap-x-6 gap-y-2 text-secondaire sm:grid-cols-[auto_1fr]">
      <dt class="text-muted-foreground">Données</dt>
      <dd>{#if etat}{etat.donnees_ecriture ? 'écriture possible' : 'écriture refusée'}{:else if erreurEtat}état indisponible{:else}lecture…{/if}</dd>
      <dt class="text-muted-foreground">Écriture</dt>
      <dd>{lectureSeule ? 'lecture seule' : 'permise'}</dd>
      <dt class="text-muted-foreground">Outils de l'image</dt>
      <dd class="min-w-0 break-words tabular-nums">{#if resume}{OUTILS.map(([cle, libelle]) => `${libelle} ${resume.outils?.[cle] ?? 'absent'}`).join(' · ')}{:else}lecture…{/if}</dd>
    </dl>
    {#if lectureSeule}
      <p class="mt-2 text-secondaire text-muted-foreground">L'appli lit tout mais n'écrit nulle part hors de chez elle : aucune correction. Les réglages restent modifiables : ils sont à l'appli.</p>
    {/if}
  </section>
</div>

<p class="mt-6 flex items-center justify-between gap-3 text-secondaire text-muted-foreground">
  <Button variant="ghost" onclick={onversion} aria-haspopup="dialog" aria-label={`Nouveautés de la version ${session.version}`}>{NOM_APPLI} {session.version}</Button>
  <Button variant="outline" onclick={deconnecter}>Se déconnecter</Button>
</p>
