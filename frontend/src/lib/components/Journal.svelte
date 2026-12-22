<script>
  // Journal (socle 0.17.0, format.md § 11) : l'historique unique de l'appli, dans Réglages, lu sur GET /api/journal.
  // Pages de 50 lignes (la plus récente en haut), filtre par origine (Écran, Automatique, Autre appli), « Annuler » sur
  // chaque ligne qui peut s'annuler (le serveur refuse si la valeur a changé depuis, et dit pourquoi en une phrase),
  // « Annuler tout » quand plusieurs lignes viennent d'un même geste (lot de nuit), « Détail » replié (le texte technique
  // n'est jamais montré d'emblée). Dates par dates.ts, jamais au format machine.
  // 0.18.0 : quand annuler EFFACE une donnée (ligne `maintenir`, ou geste `geste_maintenir`), le bouton est un BoutonMaintenu.
  import { onMount } from 'svelte'
  import { api } from '$lib/api.js'
  import { dateHeure } from '$lib/dates.ts'
  import { Button } from '$lib/components/ui/button/index.js'
  import Repliable from '$lib/components/Repliable.svelte'
  import BoutonMaintenu from '$lib/components/BoutonMaintenu.svelte'
  import Attente from '$lib/components/Attente.svelte'
  import Vide from '$lib/components/Vide.svelte'

  let { onchange = () => {} } = $props()
  // Lecture seule : « Annuler » n'est PAS grisé ; le serveur répond (409 avec une phrase) et l'écran la montre.
  // Le parent recharge le journal par `bind:this` puis `journal.lire()` (F16 : jamais en le recréant).

  const ORIGINES = [
    { cle: '', nom: 'Tout' },
    { cle: 'ecran', nom: 'Écran' },
    { cle: 'automatique', nom: 'Automatique' },
    { cle: 'externe', nom: 'Autre appli' },
  ]
  const NOM_ORIGINE = { ecran: 'Écran', automatique: 'Automatique', externe: 'Autre appli' }

  let origine = $state('')
  let page = $state(1)
  let donnees = $state(null)          // { lignes, total, page, pages }
  let erreur = $state('')
  let messages = $state({})           // phrase de refus ou de réussite, par ligne
  let enCours = $state({})
  let lecture = $state(false)

  // Dernier filtre et dernière page qui ont réussi : on y revient si le suivant échoue
  let origineOk = ''
  let pageOk = 1
  let numero = 0                      // F6 : numéro de requête ; une réponse d'une requête périmée est ignorée
  export async function lire() {
    const mien = ++numero
    lecture = true
    try {
      const q = new URLSearchParams({ page: String(page) })
      if (origine) q.set('origine', origine)
      const recu = await api.get('/api/journal?' + q)
      if (mien !== numero) return
      donnees = recu
      erreur = ''
      origineOk = origine
      pageOk = page
    } catch (err) {
      if (mien !== numero) return
      erreur = err.message
      // un filtre ou une page qui échoue ne laisse pas l'écran montrer une liste qui n'est plus celle des boutons
      if (donnees) { origine = origineOk; page = pageOk }
    }
    if (mien === numero) lecture = false
  }

  function filtrer(cle) {
    origine = cle
    page = 1
    messages = {}
    lire()
  }
  function aller(p) {
    page = p
    lire()
  }

  async function annuler(ligne) {
    enCours = { ...enCours, [ligne.id]: true }
    try {
      await api.post(`/api/journal/${encodeURIComponent(ligne.id)}/annuler`, { le: ligne.le, phrase: ligne.phrase })
      messages = { ...messages, [ligne.id]: 'Annulé.' }
      await lire()
      onchange()
    } catch (err) {
      messages = { ...messages, [ligne.id]: err.message }
    }
    enCours = { ...enCours, [ligne.id]: false }
  }

  async function annulerGeste(ligne) {
    enCours = { ...enCours, [ligne.id]: true }
    try {
      await api.post(`/api/journal/geste/${encodeURIComponent(ligne.geste)}/annuler`)
      messages = { ...messages, [ligne.id]: 'Tout le geste est annulé.' }
      await lire()
      onchange()
    } catch (err) {
      messages = { ...messages, [ligne.id]: err.message }
    }
    enCours = { ...enCours, [ligne.id]: false }
  }

  // « Annuler les N lignes » n'est proposé qu'une fois par geste, sur la ligne la plus récente de la page ; N vient du serveur
  // (`geste_annulables`, toutes pages comprises : un geste de nuit peut déborder sur la page suivante)
  const premiereDuGeste = $derived.by(() => {
    const vus = new Set(), sortie = {}
    for (const l of donnees?.lignes ?? []) if (l.geste && !vus.has(l.geste)) { vus.add(l.geste); sortie[l.id] = true }
    return sortie
  })

  onMount(lire)
</script>

<section class="flex min-w-0 flex-col gap-4 rounded-2xl border bg-card p-5" aria-label="Journal">
  <div>
    <h2 class="text-intertitre font-semibold">Journal</h2>
    <p class="mt-1 text-secondaire text-muted-foreground">Tout ce que l'appli a changé, par toi, seule la nuit ou à la demande d'une autre appli. « Annuler » remet l'ancienne valeur, tant que rien n'a changé depuis.</p>
  </div>

  <div class="flex flex-wrap gap-2" role="group" aria-label="Filtrer par origine">
    {#each ORIGINES as o}
      <Button size="sm" variant={origine === o.cle ? 'default' : 'outline'} aria-pressed={origine === o.cle} onclick={() => filtrer(o.cle)}>{o.nom}</Button>
    {/each}
  </div>

  {#if erreur && donnees}
    <p class="rounded-xl border border-destructive/40 px-4 py-3 text-secondaire text-destructive" role="alert">{erreur}</p>
  {/if}
  {#if erreur && !donnees}
    <Vide titre="Le journal ne se lit pas pour l'instant." texte={erreur} action={{ libelle: 'Vérifier', onclick: lire }} />
  {:else if !donnees}
    <Attente forme="liste" nombre={4} libelle="Lecture du journal…" />
  {:else if donnees.lignes.length === 0}
    <Vide ton="calme" titre={origine ? 'Rien dans le journal pour cette origine.' : 'Le journal est vide.'} />
  {:else}
    <Repliable titre="Dernières lignes" nombre={donnees.total} pret={!!donnees} sousTitre={`Page ${donnees.page} sur ${donnees.pages}`}>
      <ul class="divide-y" aria-busy={lecture}>
        {#each donnees.lignes as l (l.id)}
          <li class="flex min-w-0 flex-col gap-2 px-2 py-3">
            <div class="flex min-w-0 flex-wrap items-start justify-between gap-x-3 gap-y-2">
              <div class="min-w-0 flex-1">
                <p class="text-courant [overflow-wrap:anywhere] {l.annulee ? 'text-muted-foreground line-through' : ''}">{l.phrase}</p>
                <p class="mt-0.5 text-secondaire text-muted-foreground">
                  <time datetime={l.le}>{dateHeure(l.le)}</time> · {NOM_ORIGINE[l.origine] ?? 'Autre'}{#if l.annulee} · annulée{/if}
                </p>
              </div>
              {#if l.annulable && !l.annulee}
                <div class="flex shrink-0 flex-wrap gap-2">
                  {#if l.maintenir}
                    <BoutonMaintenu nom="Annuler" forme="bouton" disabled={enCours[l.id]} onconfirme={() => annuler(l)} />
                  {:else}
                    <Button variant="outline" size="sm" disabled={enCours[l.id]} onclick={() => annuler(l)}>Annuler</Button>
                  {/if}
                  {#if l.geste && l.geste_annulables > 1 && premiereDuGeste[l.id]}
                    {#if l.geste_maintenir}
                      <BoutonMaintenu nom={`Annuler les ${l.geste_annulables} lignes`} forme="bouton" disabled={enCours[l.id]} onconfirme={() => annulerGeste(l)} />
                    {:else}
                      <Button variant="outline" size="sm" disabled={enCours[l.id]} onclick={() => annulerGeste(l)}>Annuler les {l.geste_annulables} lignes</Button>
                    {/if}
                  {/if}
                </div>
              {/if}
            </div>
            {#if messages[l.id]}<p class="text-secondaire" role="status">{messages[l.id]}</p>{/if}
            {#if l.detail}
              <details class="text-secondaire text-muted-foreground">
                <summary class="min-h-11 cursor-pointer py-2.5 select-none">Détail</summary>
                <p class="mt-1 rounded-lg bg-muted px-3 py-2 font-mono text-petit [overflow-wrap:anywhere] whitespace-pre-wrap">{l.detail}</p>
              </details>
            {/if}
          </li>
        {/each}
      </ul>
      {#if donnees.pages > 1}
        <div class="flex items-center justify-between gap-2 border-t px-2 pt-3">
          <Button variant="outline" size="sm" disabled={page <= 1 || lecture} onclick={() => aller(page - 1)}>Plus récentes</Button>
          <span class="text-secondaire text-muted-foreground">Page {donnees.page} sur {donnees.pages}</span>
          <Button variant="outline" size="sm" disabled={page >= donnees.pages || lecture} onclick={() => aller(page + 1)}>Plus anciennes</Button>
        </div>
      {/if}
    </Repliable>
  {/if}
</section>
