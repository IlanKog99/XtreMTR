<script>
  import { store, copy, copyTable, deselect, updateSetting, closePrefs, exportAs, FORMATS } from "./lib/store.js";
  import Toolbar from "./components/Toolbar.svelte";
  import HopTable from "./components/HopTable.svelte";
  import Preferences from "./components/Preferences.svelte";
  import NumberInput from "./components/NumberInput.svelte";
  import ContextMenu from "./components/ContextMenu.svelte";

  const layout = $derived($store.settings?.Layout ?? "full-bleed");
  const defaultFormat = $derived($store.settings?.DefaultFormat ?? "csv");

  // Export split-button menu (moved from the top bar to sit by "Copy table").
  let exportMenu = $state(null);

  function openExportMenu(x, y) {
    exportMenu = {
      x,
      y,
      items: FORMATS.map(([key, label]) => ({
        label: `Export as ${label}`,
        onclick: () => exportAs(key),
      })),
    };
  }

  function onExportArrow(e) {
    const r = e.currentTarget.getBoundingClientRect();
    openExportMenu(r.left, r.bottom + 2);
  }

  function onExportContext(e) {
    e.preventDefault();
    openExportMenu(e.clientX, e.clientY);
  }

  function onKeydown(e) {
    if (e.key === "Escape") {
      deselect();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && (e.key === "c" || e.key === "C")) {
      const tag = document.activeElement?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      const ttl = $store.selection;
      if (ttl == null) return;
      const hop = $store.hops.find((h) => h.ttl === ttl);
      if (hop?.ip) copy(hop.ip);
    }
  }

  const num = (e) => Number(e.currentTarget.value);
  // MaxHops/PacketSize bind to Go int: truncate so a fractional entry clamps
  // rather than failing json.Unmarshal at the SaveSettings boundary (Interval is float).
  const int = (e) => Math.trunc(Number(e.currentTarget.value));
</script>

<svelte:window onkeydown={onKeydown} />

<div class="app">
  <Toolbar />

  <div class="body">
    {#if layout === "sidebar" && $store.settings}
      <aside class="sidebar">
        <div class="section-label">Ping interval (s)</div>
        <NumberInput
          class="input"
          min="0.1"
          max="2"
          step="0.1"
          value={$store.settings.Interval}
          disabled={$store.running}
          onchange={(e) => updateSetting("Interval", num(e))}
        />
        <div class="section-label">Max hops</div>
        <NumberInput
          class="input"
          min="1"
          max="64"
          step="1"
          value={$store.settings.MaxHops}
          disabled={$store.running}
          onchange={(e) => updateSetting("MaxHops", int(e))}
        />
        <div class="section-label">Packet size (B)</div>
        <NumberInput
          class="input"
          min="32"
          max="1472"
          step="1"
          value={$store.settings.PacketSize}
          disabled={$store.running}
          onchange={(e) => updateSetting("PacketSize", int(e))}
        />
        <label class="dns-row">
          <input
            type="checkbox"
            checked={$store.settings.ResolveDNS}
            disabled={$store.running}
            onchange={(e) => updateSetting("ResolveDNS", e.currentTarget.checked)}
          />
          Resolve DNS
        </label>
        <span class="sidebar-note">Applies at the next trace.</span>
      </aside>
    {/if}

    <section class="view layout-{layout}">
      {#if layout === "boxed-card"}
        <div class="card"><HopTable /></div>
      {:else}
        <HopTable />
      {/if}
    </section>
  </div>

  <footer class="statusbar">
    <span class="status-dot" class:live={$store.running && !$store.paused}>●</span>
    <span class="status-text">{$store.status}</span>
    <span class="spacer"></span>
    <button class="btn" onclick={copyTable}>Copy table</button>
    <div class="export-split">
      <button class="btn export-main" onclick={() => exportAs(defaultFormat)} oncontextmenu={onExportContext}>
        Export
      </button>
      <button class="btn export-arrow" aria-label="Export format menu" onclick={onExportArrow}>▾</button>
    </div>
  </footer>
</div>

{#if exportMenu}
  <ContextMenu {...exportMenu} onclose={() => (exportMenu = null)} />
{/if}

{#if $store.prefsOpen}
  <Preferences onclose={closePrefs} />
{/if}
