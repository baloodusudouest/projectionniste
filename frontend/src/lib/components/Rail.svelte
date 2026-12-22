<script>
  // Rail de navigation commun (socle 0.17.0, format.md § 1). PC : rail à gauche ; iPhone : barre d'icônes collée au bord bas
  //  (0.17.5 : les entrées se partagent la largeur, `min-w-0 flex-1`, pour que 9 entrées tiennent sur 360 px ; PC inchangé).
  //  Haut du rail : l'icône de l'appli (/icone.svg, la même que sa tuile dans l'Anneau) puis son nom ; dessous, l'emplacement
  //  `contexte` (le bien, l'année de revenus, la soirée…) quand l'appli en a un. Aucun surtitre.
  //  Entrées : À traiter en premier (avec son compteur), les écrans de travail, puis Connexion et Réglages en dernier.
  //  Bas du rail : les liens secondaires (ce qui sert rarement), puis la version : un clic ouvre le changelog.
  //  entrees : [{ page, nom, icone, compteur? }]   liens : [{ page, nom, icone }]
  import { cn } from '$lib/utils.js'

  let { nom, icone, entrees = [], liens = [], page, version = '', onversion, contexte } = $props()
</script>

<nav
  aria-label="Sections"
  class="fixed inset-x-0 bottom-0 z-20 flex items-center justify-around gap-1 border-t bg-card/95 px-2 pt-1.5 pb-[calc(0.375rem+env(safe-area-inset-bottom))] backdrop-blur-md
         md:inset-y-0 md:left-0 md:right-auto md:justify-start md:w-52 md:translate-x-0 md:flex-col md:items-stretch md:gap-1 md:overflow-y-auto md:rounded-none md:border-0 md:border-r md:bg-transparent md:p-4 md:shadow-none md:backdrop-blur-none"
>
  <div class="mb-3 hidden items-center gap-2.5 px-2 md:flex">
    <img src={icone} alt="" width="32" height="32" class="size-8 shrink-0 rounded-lg" />
    <span class="min-w-0 truncate text-intertitre font-light tracking-tight">{nom}</span>
  </div>
  {#if contexte}
    <div class="mb-3 hidden px-1 md:block" data-contexte>{@render contexte()}</div>
  {/if}

  {#each entrees as e (e.page)}
    {@const Icone = e.icone}
    <a
      href={'#/' + e.page}
      aria-label={e.compteur ? `${e.nom}, ${e.compteur}` : e.nom}
      aria-current={page === e.page ? 'page' : undefined}
      class="relative flex h-11 min-w-0 items-center justify-center gap-2 rounded-full px-0 text-secondaire font-medium text-muted-foreground transition-colors
             hover:text-foreground aria-[current=page]:bg-primary aria-[current=page]:text-primary-foreground
             max-md:flex-1 md:h-10 md:justify-start md:rounded-lg md:px-3 md:aria-[current=page]:bg-secondary md:aria-[current=page]:text-foreground md:aria-[current=page]:ring-1 md:aria-[current=page]:ring-primary"
    >
      <Icone class="size-[1.15rem]" aria-hidden="true" />
      <span class="sr-only md:not-sr-only md:flex-1" aria-hidden={e.compteur ? 'true' : undefined}>{e.nom}</span>
      {#if e.compteur}
        <span class="absolute -top-1 right-0 grid min-w-5 place-items-center rounded-full bg-primary px-1 text-petit font-semibold text-primary-foreground tabular-nums md:static md:min-w-5 md:px-1.5" aria-hidden="true" data-compteur>{e.compteur}</span>
      {/if}
    </a>
  {/each}

  <!-- Bas du rail (PC seulement ; sur iPhone la version est en bas de Réglages) -->
  <div class="mt-auto hidden flex-col gap-1 pt-4 md:flex">
    {#if liens.length}
      <ul class="flex flex-col gap-0.5 border-t pt-3" aria-label="Autres écrans">
        {#each liens as l (l.page)}
          {@const Icone = l.icone}
          <li>
            <a href={'#/' + l.page} aria-current={page === l.page ? 'page' : undefined}
               class="flex h-9 items-center gap-2 rounded-lg px-3 text-secondaire text-muted-foreground hover:text-foreground aria-[current=page]:text-foreground">
              <Icone class="size-4" aria-hidden="true" />{l.nom}
            </a>
          </li>
        {/each}
      </ul>
    {/if}
    {#if version}
      <button type="button" onclick={onversion} aria-haspopup="dialog" aria-label={`Nouveautés de la version ${version}`}
              class={cn('flex h-9 items-center rounded-lg px-3 text-left text-petit text-muted-foreground tabular-nums outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50')}
              data-version>
        {nom} {version}
      </button>
    {/if}
  </div>
</nav>
