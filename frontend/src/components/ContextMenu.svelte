<script>
  // A floating menu at (x, y). Generic: reused for the table's right-click menu
  // and the toolbar's export-format menu. Closes on outside pointerdown,
  // Escape, resize, or after an item is chosen.
  let { x = 0, y = 0, items = [], onclose } = $props();

  let el = $state(null);
  let pos = $state(null); // clamped position, filled once the size is known

  // Nudge the menu back inside the viewport once its size is known.
  $effect(() => {
    if (!el) return;
    const r = el.getBoundingClientRect();
    let nx = x;
    let ny = y;
    if (nx + r.width > window.innerWidth - 6) nx = window.innerWidth - r.width - 6;
    if (ny + r.height > window.innerHeight - 6) ny = window.innerHeight - r.height - 6;
    pos = { x: Math.max(6, nx), y: Math.max(6, ny) };
  });

  function pick(item) {
    if (item.disabled || item.separator) return;
    item.onclick?.();
    onclose?.();
  }

  function outside(e) {
    if (el && !el.contains(e.target)) onclose?.();
  }
</script>

<svelte:window
  onpointerdown={outside}
  onkeydown={(e) => e.key === "Escape" && onclose?.()}
  onresize={() => onclose?.()}
/>

<div class="menu" bind:this={el} style="left:{pos?.x ?? x}px; top:{pos?.y ?? y}px" role="menu">
  {#each items as item}
    {#if item.separator}
      <div class="menu-sep"></div>
    {:else}
      <button class="menu-item" role="menuitem" disabled={item.disabled} onclick={() => pick(item)}>
        {item.label}
      </button>
    {/if}
  {/each}
</div>
