<script>
  // « À traiter » : ce qui attend une décision. Une tuile par type avec son nombre ; une tuile ouvre sa liste.
  import { nombre } from '$lib/format.js'
  import ListeFilms from '$lib/ListeFilms.svelte'
  import LangueTraiter from '$lib/LangueTraiter.svelte'

  let { resume, erreur = '', ondeconnecte } = $props()

  const TUILES = [
    { etat: 'a_corriger', nom: 'À corriger', texte: 'La zone utile assombrit une partie de l\'image : bouton « Corriger… » sur chaque film.' },
    { etat: 'echec_correction', nom: 'Échecs de correction', texte: 'Rien n\'a été remplacé. Lire la raison, puis « Réarmer les corrections » (Réglages).' },
    { etat: 'a_verifier', nom: 'À vérifier', texte: 'Profil 8 autre que 8.1, mesure des bandes impossible, ou avertissement au remultiplexage : à regarder à l\'image.' },
    { etat: 'echec', nom: "Échecs d'analyse", texte: 'Un outil n\'a pas pu lire le film. « Relancer le parcours » (Réglages) les remet en file.' },
  ]
  let ouvert = $state('a_corriger')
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
    {#key ouvert}
      <ListeFilms etat={ouvert} vide="Rien à traiter ici." {ondeconnecte} />
    {/key}
  </section>

  <LangueTraiter lectureSeule={resume.lecture_seule} {ondeconnecte} />
{/if}
