<script>
  // Fiche d'un film (décision du 20/12/2026) : un panneau à droite sur PC, plein écran sur iPhone, ouvert par
  // « #/film/<id> » ; Échap ou « Fermer » revient à l'écran d'où l'on vient (`retour`, géré par l'appli).
  // GET /api/films/{id} : titre, année, IMDb, état, consigne (si à vérifier), raisons, mesures, fichier et dossier,
  // liens « Ouvrir dans Plex / Radarr » (seulement s'ils existent), historique (le journal de ce film), gestes.
  // Seule la fiche montre l'identifiant IMDb et le nom du fichier (format.md § 11, exception décidée avec le propriétaire).
  import { tick } from 'svelte'
  import X from '@lucide/svelte/icons/x'
  import ExternalLink from '@lucide/svelte/icons/external-link'
  import { api } from '$lib/api.js'
  import { dateHeure } from '$lib/dates.ts'
  import { go, nombre, dureeMinutes, titreAffiche } from '$lib/format.js'
  import { maj } from '$lib/rafraichir.svelte.js'
  import { Button } from '$lib/components/ui/button/index.js'
  import Attente from '$lib/components/Attente.svelte'
  import Vide from '$lib/components/Vide.svelte'
  import Repliable from '$lib/components/Repliable.svelte'
  import EtatBadge from '$lib/EtatBadge.svelte'
  import VerdictFilm from '$lib/VerdictFilm.svelte'
  import GestesFilm from '$lib/GestesFilm.svelte'
  import CorrectionFilm from '$lib/CorrectionFilm.svelte'

  let { id, lectureSeule = false, onferme, ondeconnecte = () => {} } = $props()
  const uid = $props.id()

  let film = $state(null)
  let erreur = $state('')
  let occupe = $state(false)        // une correction tourne ou la file n'est pas vide (le bouton dit « Ajouter à la file »)
  let panneau = $state(null)
  let fermer = $state(null)
  let numero = 0

  async function lire() {
    const mien = ++numero
    try {
      const f = await api.get(`/api/films/${id}`)
      if (mien !== numero) return
      film = f
      erreur = ''
      if (f.etat === 'a_corriger') {
        try {
          const r = await api.get('/api/resume')
          occupe = !!(r.corrections?.en_cours || r.corrections?.file?.films?.length)
        } catch { /* le bouton garde « Corriger… » */ }
      }
    } catch (err) {
      if (mien !== numero) return
      if (err.statut === 401) ondeconnecte()
      else erreur = err.statut === 404 ? "Ce film n'est plus dans la salle." : err.message
    }
  }

  // Un autre film, ou un geste (maj.n) : on relit
  $effect(() => {
    id
    maj.n
    lire()
  })
  $effect(() => { tick().then(() => fermer?.focus()) })

  function touche(e) {
    if (e.defaultPrevented) return           // le menu « ⋯ » a déjà pris la touche Échap : la fiche reste ouverte
    if (e.key === 'Escape') { e.preventDefault(); onferme?.(); return }
    if (e.key !== 'Tab' || !panneau) return
    const f = [...panneau.querySelectorAll('button, a[href], summary, [tabindex]:not([tabindex="-1"])')].filter((x) => !x.disabled)
    if (!f.length) return
    const premier = f[0], dernier = f[f.length - 1]
    if (e.shiftKey && document.activeElement === premier) { e.preventDefault(); dernier.focus() }
    else if (!e.shiftKey && document.activeElement === dernier) { e.preventDefault(); premier.focus() }
  }

  // Zones utiles (L5) : le serveur donne un résumé lisible (liste de phrases ou texte)
  const zones = $derived((film?.zones_l5 ?? []).map((z) => z.libelle ?? ''))
  const dimensions = $derived(film?.largeur && film?.hauteur ? `${film.largeur} × ${film.hauteur}` : '')
  // L'échec : phrase lisible, et le texte brut de l'outil replié dans « Détail »
  const echec = $derived(film?.etat === 'echec' ? film.echec ?? { phrase: film.raisons?.[0] ?? '', detail: '' } : null)
  const mesures = $derived(
    film
      ? [
          ['Profil Dolby Vision', film.profil ? `DV ${film.profil}` : ''],
          ['Dimensions', dimensions],
          ['Codec', film.codec ?? ''],
          ['Images', film.images ? nombre(film.images) : ''],
          ['Durée', film.duree_s ? dureeMinutes(Math.round(film.duree_s / 60)) : ''],
        ].filter(([, v]) => v)
      : [],
  )
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="fixed inset-0 z-40 bg-black/60" onclick={() => onferme?.()} aria-hidden="true"></div>
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div
  bind:this={panneau}
  role="dialog"
  aria-modal="true"
  aria-labelledby={'film-titre-' + uid}
  tabindex="-1"
  onkeydown={touche}
  data-fiche-film
  class="fixed inset-y-0 right-0 z-40 flex w-full max-w-xl flex-col border-l bg-card shadow-2xl"
>
  <header class="flex min-h-14 items-center justify-between gap-3 border-b px-4 pt-[env(safe-area-inset-top)]">
    <h2 id={'film-titre-' + uid} class="min-w-0 break-words text-intertitre font-semibold">
      {film ? titreAffiche(film.titre) : 'Fiche du film'}{#if film?.annee}<span class="font-normal text-muted-foreground">{" "}({film.annee})</span>{/if}
    </h2>
    <Button bind:ref={fermer} variant="outline" onclick={() => onferme?.()}>Fermer</Button>
  </header>

  <div class="min-h-0 flex-1 overflow-y-auto px-4 py-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
    {#if erreur}
      <Vide titre={erreur} action={{ libelle: 'Revenir à la liste', onclick: () => onferme?.() }} />
    {:else if !film}
      <Attente forme="liste" nombre={5} libelle="Lecture de la fiche…" />
    {:else}
      <div class="flex min-w-0 flex-col gap-5">
        <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
          <EtatBadge etat={film.etat} libelle={film.libelle ?? film.etat_libelle} />
          {#if film.ignore}<span class="text-secondaire text-muted-foreground">Ignoré</span>{/if}
          {#if film.verdict === 'bande'}<span class="text-secondaire text-muted-foreground">Bande visible, non corrigeable par l'appli</span>{/if}
          {#if film.imdb}<span class="text-secondaire text-muted-foreground">IMDb {film.imdb}</span>{/if}
        </div>

        {#if film.consigne}
          <section class="flex flex-col gap-1 rounded-xl border border-attention/40 p-4" aria-label="Quoi vérifier">
            <h3 class="font-medium">À vérifier au projecteur</h3>
            <p class="text-secondaire">{film.consigne}</p>
          </section>
        {/if}

        {#if film.etat === 'a_verifier'}
          <VerdictFilm {film} onchange={lire} {ondeconnecte} />
          <GestesFilm {film} {lectureSeule} onchange={lire} {ondeconnecte} />
        {:else if film.etat === 'echec'}
          <section class="flex flex-col gap-2" aria-label="L'analyse a échoué">
            {#if echec?.phrase}<p class="break-words">{echec.phrase}</p>{/if}
            <GestesFilm {film} {lectureSeule} onchange={lire} {ondeconnecte} />
            {#if echec?.detail}
              <details class="text-secondaire text-muted-foreground">
                <summary class="min-h-11 cursor-pointer py-2.5 select-none">Détail</summary>
                <p class="mt-1 rounded-lg bg-muted px-3 py-2 font-mono text-petit [overflow-wrap:anywhere] whitespace-pre-wrap">{echec.detail}</p>
              </details>
            {/if}
          </section>
        {:else if film.etat === 'a_corriger' || film.etat === 'corrige'}
          <CorrectionFilm {film} {occupe} onchange={lire} {ondeconnecte} />
        {/if}

        {#if film.raisons?.length && film.etat !== 'echec'}
          <section class="flex flex-col gap-1.5" aria-label="Raisons">
            <h3 class="etiquette">Pourquoi</h3>
            <ul class="flex flex-col gap-1 text-secondaire">
              {#each film.raisons as r}<li class="min-w-0 break-words">{r}</li>{/each}
            </ul>
          </section>
        {/if}

        {#if mesures.length || zones.length}
          <section class="flex flex-col gap-1.5" aria-label="Mesures">
            <h3 class="etiquette">Mesures</h3>
            <dl class="grid gap-x-6 gap-y-1.5 text-secondaire sm:grid-cols-[auto_1fr]">
              {#each mesures as [nom, valeur]}
                <dt class="text-muted-foreground">{nom}</dt><dd class="tabular-nums">{valeur}</dd>
              {/each}
              {#if zones.length}
                <dt class="text-muted-foreground">Zone utile (L5)</dt>
                <dd class="min-w-0">
                  <ul class="flex flex-col gap-0.5 tabular-nums">{#each zones as z}<li class="break-words">{z}</li>{/each}</ul>
                </dd>
              {/if}
            </dl>
          </section>
        {/if}

        <section class="flex flex-col gap-1.5" aria-label="Fichier">
          <h3 class="etiquette">Fichier</h3>
          <dl class="grid gap-x-6 gap-y-1.5 text-secondaire sm:grid-cols-[auto_1fr]">
            <dt class="text-muted-foreground">Nom</dt><dd class="min-w-0 break-all">{film.fichier}</dd>
            {#if film.dossier}<dt class="text-muted-foreground">Dossier</dt><dd class="min-w-0 break-all">{film.dossier}</dd>{/if}
            <dt class="text-muted-foreground">Taille</dt><dd class="tabular-nums">{go(film.taille)} Go</dd>
            {#if film.analyse_le}<dt class="text-muted-foreground">Analysé le</dt><dd>{dateHeure(film.analyse_le)}</dd>{/if}
          </dl>
        </section>

        {#if film.liens?.plex || film.liens?.radarr}
          <div class="flex flex-wrap gap-2" role="group" aria-label="Ouvrir ailleurs">
            {#if film.liens?.plex}
              <Button variant="outline" href={film.liens.plex} target="_blank" rel="noopener noreferrer"><ExternalLink aria-hidden="true" />Ouvrir dans Plex</Button>
            {/if}
            {#if film.liens?.radarr}
              <Button variant="outline" href={film.liens.radarr} target="_blank" rel="noopener noreferrer"><ExternalLink aria-hidden="true" />Ouvrir dans Radarr</Button>
            {/if}
          </div>
        {/if}

        <section aria-label="Historique du film">
          {#if film.historique?.length}
            <Repliable titre="Historique" nombre={film.historique.length}>
              <ul class="divide-y">
                {#each film.historique as h, i (h.id ?? i)}
                  <li class="flex min-w-0 flex-col gap-0.5 px-2 py-2 text-secondaire">
                    <span class="min-w-0 break-words">{h.phrase}</span>
                    <span class="text-muted-foreground"><time datetime={h.le}>{dateHeure(h.le)}</time></span>
                  </li>
                {/each}
              </ul>
            </Repliable>
          {:else}
            <h3 class="etiquette">Historique</h3>
            <p class="mt-1 text-secondaire text-muted-foreground">Rien n'a encore été fait sur ce film.</p>
          {/if}
        </section>
      </div>
    {/if}
  </div>
</div>
