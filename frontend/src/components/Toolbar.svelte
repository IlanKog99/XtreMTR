<script>
  import { store, FORMATS, toggleTrace, togglePause, exportAs, setTarget, openPrefs } from "../lib/store.js";
  import ContextMenu from "./ContextMenu.svelte";

  let menu = $state(null);

  const defaultFormat = $derived($store.settings?.DefaultFormat ?? "csv");

  function onTargetKey(e) {
    if (e.key === "Enter") toggleTrace();
  }

  function openExportMenu(x, y) {
    menu = {
      x,
      y,
      items: FORMATS.map(([key, label]) => ({
        label: `Export as ${label}`,
        onclick: () => exportAs(key),
      })),
    };
  }

  function onArrow(e) {
    const r = e.currentTarget.getBoundingClientRect();
    openExportMenu(r.left, r.bottom + 2);
  }

  function onExportContext(e) {
    e.preventDefault();
    openExportMenu(e.clientX, e.clientY);
  }
</script>

<header class="headerbar">
  <input
    class="input target"
    class:invalid={$store.invalidTarget}
    placeholder="Hostname or IP address"
    aria-label="Target host"
    value={$store.target}
    oninput={(e) => setTarget(e.currentTarget.value)}
    onkeydown={onTargetKey}
  />

  <button
    class="btn primary"
    class:running={$store.running}
    disabled={!$store.running && !$store.target.trim()}
    onclick={toggleTrace}
  >
    {$store.running ? "Stop" : "Start"}
  </button>

  <button
    class="btn pause"
    class:probing={$store.running && !$store.paused}
    class:held={$store.paused}
    disabled={!$store.running}
    onclick={togglePause}
  >
    {$store.paused ? "Continue" : "Pause"}
  </button>

  <div class="export-split">
    <button class="btn export-main" onclick={() => exportAs(defaultFormat)} oncontextmenu={onExportContext}>
      Export
    </button>
    <button class="btn export-arrow" aria-label="Export format menu" onclick={onArrow}>▾</button>
  </div>

  <button class="btn icon" aria-label="Preferences" title="Preferences" disabled={!$store.settings} onclick={openPrefs}>
    ⚙
  </button>
</header>

{#if menu}
  <ContextMenu {...menu} onclose={() => (menu = null)} />
{/if}
