<script>
  // A triangle pointing the way a hop's loss is moving. It carries the trend
  // colour independently of the loss number beside it: red up, green down, and
  // nothing at all while steady. On a selected row it takes --accent_text like
  // the rest of the row, so the shape still reads against the accent fill.
  let { trend = 0, selected = false } = $props();

  const color = $derived(
    selected ? "var(--accent_text)" : trend > 0 ? "var(--sem-bad)" : "var(--sem-good)",
  );
</script>

{#if trend !== 0}
  <svg class="trend" width="9" height="9" viewBox="0 0 8 8" aria-hidden="true">
    {#if trend > 0}
      <polygon points="4,0 0,7 8,7" fill={color} />
    {:else}
      <polygon points="0,1 8,1 4,8" fill={color} />
    {/if}
  </svg>
{/if}
