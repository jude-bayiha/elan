<script>
  let title = $state("Accueil");
</script>

<button onclick={async () => { title = await window.nextView(); }}>{title}</button>
