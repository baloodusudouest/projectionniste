<script>
  // Contrat 4 (socle 0.12.0) : l'Anneau ouvre l'écran « À traiter » d'une appli sur une tuile, par
  // « #/a-traiter?tuile=<id> ». Placé dans cet écran avec pret={données chargées} : dès que l'élément id="<id>" existe,
  // il défile jusqu'à lui (au centre), le met en avant deux secondes et lui donne le focus clavier, une seule fois.
  // Fichier commun, recopié tel quel par tools/diffuser_maison.py : ne pas le modifier dans une appli.
  let { pret = false } = $props()
  let fait = $state(false)

  function voulue() {
    const h = window.location.hash || ''
    const i = h.indexOf('?')
    if (i < 0) return ''
    const v = new URLSearchParams(h.slice(i + 1)).get('tuile') || ''
    return /^[a-z0-9][a-z0-9-]{0,39}$/.test(v) ? v : ''
  }

  $effect(() => {
    if (!pret || fait) return
    const id = voulue()
    if (!id) { fait = true; return }
    let essais = 0
    const minuteur = setInterval(() => {
      const el = document.getElementById(id)
      essais += 1
      if (!el && essais < 40) return
      clearInterval(minuteur)
      fait = true
      if (!el) return
      const doux = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
      el.scrollIntoView({ behavior: doux ? 'smooth' : 'auto', block: 'center' })
      if (!el.hasAttribute('tabindex')) el.setAttribute('tabindex', '-1')
      el.focus({ preventScroll: true })
      el.classList.add('tuile-visee')
      setTimeout(() => el.classList.remove('tuile-visee'), 2200)
    }, 50)
    return () => clearInterval(minuteur)
  })
</script>

<style>
  :global(.tuile-visee) {
    outline: 2px solid var(--app, var(--ring));
    outline-offset: 4px;
    border-radius: 1rem;
    transition: outline-color 0.6s;
  }
</style>
<!-- empreinte: 10540b9b2c9ea665 -->
