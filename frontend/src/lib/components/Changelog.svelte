<script>
  // Changelog (socle 0.17.0, format.md §§ 1 et 8) : panneau qui montre les 10 dernières versions de l'appli,
  // lues par GET /api/changelog (le CHANGELOG.md embarqué dans l'image). Ouvert par un clic sur la version, en bas du
  // rail (PC) ou en bas de Réglages (iPhone). Le texte passe par `lib/markdown.ts` : titres, listes, gras, code, liens ;
  // tout le reste est écrit comme du texte par Svelte (échappé), jamais par {@html}.
  // Accessibilité : fenêtre modale (role="dialog"), focus sur « Fermer » à l'ouverture, Tab reste dedans, Échap ferme,
  // le focus revient là où il était.
  import { tick } from 'svelte'
  import X from '@lucide/svelte/icons/x'
  import { api } from '$lib/api.js'
  import { blocs } from '$lib/markdown.ts'
  import { dateLisible } from '$lib/dates.ts'
  import { Button } from '$lib/components/ui/button/index.js'
  import Attente from '$lib/components/Attente.svelte'
  import Vide from '$lib/components/Vide.svelte'

  // retour : l'élément qui avait le focus avant l'ouverture (capturé AVANT que le fond devienne inerte, qui lui retire le focus)
  let { ouvert = false, onferme, retour = null } = $props()
  const uid = $props.id()
  let donnees = $state(null)
  let erreur = $state('')
  let panneau = $state(null)
  let fermer = $state(null)

  $effect(() => {
    if (!ouvert) return
    donnees = null
    erreur = ''
    api.get('/api/changelog').then((d) => (donnees = d), (e) => (erreur = e.message || 'Lecture impossible.'))
    tick().then(() => fermer?.focus())
    return () => { retour?.focus?.() }
  })

  function touche(e) {
    if (e.key === 'Escape') { e.preventDefault(); onferme?.(); return }
    if (e.key !== 'Tab' || !panneau) return
    const f = [...panneau.querySelectorAll('button, a[href], summary, [tabindex]:not([tabindex="-1"])')].filter((x) => !x.disabled)
    if (!f.length) return
    const premier = f[0], dernier = f[f.length - 1]
    if (e.shiftKey && document.activeElement === premier) { e.preventDefault(); dernier.focus() }
    else if (!e.shiftKey && document.activeElement === dernier) { e.preventDefault(); premier.focus() }
  }
</script>

{#snippet inline(ms)}
  {#each ms as m}
    {#if m.t === 'gras'}<strong class="font-semibold">{@render inline(m.enfants)}</strong>
    {:else if m.t === 'code'}<code class="rounded bg-muted px-1 py-0.5 font-mono text-petit [overflow-wrap:anywhere]">{m.v}</code>
    {:else if m.t === 'lien'}<a href={m.href} class="underline underline-offset-3" target={m.href.startsWith('http') ? '_blank' : undefined} rel="noopener noreferrer">{m.v}</a>
    {:else}{m.v}{/if}
  {/each}
{/snippet}

{#if ouvert}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="fixed inset-0 z-50 bg-black/60" onclick={() => onferme?.()} aria-hidden="true"></div>
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <div
    bind:this={panneau}
    role="dialog"
    aria-modal="true"
    aria-labelledby={'changelog-titre-' + uid}
    tabindex="-1"
    onkeydown={touche}
    class="fixed inset-y-0 right-0 z-50 flex w-full max-w-lg flex-col border-l bg-card shadow-2xl"
  >
    <header class="flex min-h-14 items-center justify-between gap-3 border-b px-4 pt-[env(safe-area-inset-top)]">
      <h2 id={'changelog-titre-' + uid} class="text-intertitre font-semibold">Nouveautés{donnees?.version ? ` · ${donnees.version}` : ''}</h2>
      <Button bind:ref={fermer} variant="outline" size="icon" aria-label="Fermer" onclick={() => onferme?.()}><X aria-hidden="true" /></Button>
    </header>
    <div class="min-h-0 flex-1 overflow-y-auto px-4 py-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
      {#if erreur}
        <Vide titre="Les nouveautés ne se lisent pas pour l'instant." texte={erreur} />
      {:else if !donnees}
        <Attente forme="liste" nombre={4} libelle="Lecture des nouveautés…" />
      {:else if !donnees.versions?.length}
        <Vide ton="calme" titre="Aucune nouveauté écrite." />
      {:else}
        <ol class="flex flex-col gap-6">
          {#each donnees.versions as v, i (v.version + '-' + i)}
            <li class="min-w-0">
              <h3 class="text-courant font-semibold">{v.version}{#if v.date}<span class="font-normal text-muted-foreground"> · {dateLisible(v.date)}</span>{/if}</h3>
              {#if v.titre}<p class="mt-0.5 text-secondaire text-muted-foreground">{v.titre}</p>{/if}
              <div class="mt-2 flex flex-col gap-2 text-secondaire">
                {#each blocs(v.texte) as b}
                  {#if b.t === 'titre'}
                    <p class="mt-1 font-medium">{@render inline(b.morceaux)}</p>
                  {:else if b.t === 'liste'}
                    <ul class="flex list-disc flex-col gap-1.5 pl-5 marker:text-muted-foreground">
                      {#each b.elements as el}<li style={el.niveau ? `margin-left: calc(var(--spacing) * ${el.niveau * 4})` : undefined}>{@render inline(el.morceaux)}</li>{/each}
                    </ul>
                  {:else if b.t === 'code'}
                    <pre class="overflow-x-auto rounded-lg bg-muted p-3 font-mono text-petit">{b.v}</pre>
                  {:else}
                    <p>{@render inline(b.morceaux)}</p>
                  {/if}
                {/each}
              </div>
            </li>
          {/each}
        </ol>
      {/if}
    </div>
  </div>
{/if}
