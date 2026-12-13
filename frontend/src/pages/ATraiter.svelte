<script>
  // « À traiter » : ce qui attend une décision. Une tuile par type avec son nombre ; une tuile ouvre sa liste.
  import { nombre } from '$lib/format.js'
  import ListeFilms from '$lib/ListeFilms.svelte'
  import LangueTraiter from '$lib/LangueTraiter.svelte'
  import AllerALaTuile from '$lib/services/AllerALaTuile.svelte'   // contrat 4 : « ?tuile=<id> »
  import ToutAjouter from '$lib/ToutAjouter.svelte'

  let { resume, erreur = '', ondeconnecte, relire = () => {} } = $props()

  const TUILES = [
    { etat: 'a_corriger', id: 'a-corriger', nom: 'À corriger', texte: 'La zone utile assombrit une partie de l\'image : « Corriger… » sur chaque film, ou « Tout ajouter à la file ».' },
    { etat: 'echec_correction', id: 'echec-correction', nom: 'Échecs de correction', texte: 'Rien n\'a été remplacé : lire la raison. La file a continué avec les films suivants.' },
    { etat: 'a_verifier', id: 'a-verifier', nom: 'À vérifier', texte: 'Profil 8 autre que 8.1, mesure des bandes impossible, ou avertissement au remultiplexage : à regarder à l\'image.' },
    { etat: 'echec', id: 'echec-analyse', nom: "Échecs d'analyse", texte: 'Un outil n\'a pas pu lire le film. « Relancer le parcours » (Réglages) les remet en file.' },
  ]
  // « #/a-traiter?tuile=<id> » ouvre aussi la liste de la tuile (id des tuiles : voir _tuiles_a_traiter, app/main.py)
  const voulue = new URLSearchParams(location.hash.split('?')[1] ?? '').get('tuile')
  let ouvert = $state(TUILES.find((t) => t.id === voulue)?.etat ?? 'a_corriger')
  const k = $derived(resume?.compteurs ?? {})
  const choisie = $derived(TUILES.find((t) => t.etat === ouvert))
</script>

<header class="mb-5">
  <p class="etiquette">Projectionniste</p>
  <h1 class="titre">À traiter</h1>
</header>

{#if erreur && !resume}
  <p class="rounded-xl border border-destructive/40 p-4 text-sm text-destructive" role="alert">
    Lecture impossible : {erreur} Nouvel essai dans quelques secondes.
  </p>
{:else if !resume}
  <p class="text-sm text-muted-foreground" role="status">Lecture…</p>
{:else}
  <div class="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4 md:gap-4" role="group" aria-label="Ce qui attend une décision">
    {#each TUILES as t}
      {@const n = k[t.etat] ?? 0}
      <button
        type="button"
        id={t.id}
        aria-pressed={ouvert === t.etat}
        aria-label="{t.nom} : {n}"
        onclick={() => (ouvert = t.etat)}
        class="flex min-w-0 flex-col gap-3 rounded-2xl border p-5 text-left transition-colors
               {t.etat === 'a_corriger' && n > 0 ? 'border-transparent bg-primary text-primary-foreground' : 'bg-card text-card-foreground hover:border-foreground/30'}
               aria-pressed:ring-2 aria-pressed:ring-ring"
      >
        <span class="flex items-baseline justify-between gap-3">
          <span class="text-base font-semibold">{t.nom}</span>
          <span class="chiffre text-4xl">{nombre(n)}</span>
        </span>
        <span class="text-sm {t.etat === 'a_corriger' && n > 0 ? 'text-primary-foreground/85' : 'text-muted-foreground'}">{t.texte}</span>
      </button>
    {/each}
  </div>

  <section class="mt-6" aria-label="Liste : {choisie.nom}">
    <h2 class="mb-3 text-lg font-semibold">{choisie.nom}</h2>
    {#if ouvert === 'a_corriger' && !resume.corrections?.refus?.length}
      <div class="mb-3"><ToutAjouter n={resume.corrections?.file?.hors_file ?? 0} {relire} {ondeconnecte} /></div>
    {/if}
    {#key ouvert}
      <ListeFilms etat={ouvert} vide="Rien à traiter ici." {ondeconnecte} />
    {/key}
  </section>

  <AllerALaTuile pret={resume != null} />

  <LangueTraiter lectureSeule={resume.lecture_seule} {ondeconnecte} />
{/if}
