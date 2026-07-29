<script>
  import {
    store,
    COLUMNS,
    select,
    deselect,
    copy,
    copyTable,
    setDestination,
    hopRow,
  } from "../lib/store.js";
  import TrendTriangle from "./TrendTriangle.svelte";
  import ContextMenu from "./ContextMenu.svelte";

  let menu = $state(null);

  const NUMERIC = new Set(["#", "Loss%", "Sent", "Recv", "Last", "Avg", "Best", "Worst"]);

  // Display formatting: null times show an em dash (unlike the export "").
  const fmt = (v) => (v == null ? "—" : v.toFixed(1));

  // The number's colour is severity only; direction lives in the triangle.
  function lossColor(pct, selected) {
    if (selected) return "var(--accent_text)";
    if (pct >= 50) return "var(--sem-bad)";
    if (pct >= 1) return "var(--sem-warn)";
    return "var(--text)";
  }

  function hostColor(hop, selected) {
    if (selected) return "var(--accent_text)";
    return hop.ip ? "var(--text)" : "var(--text_dim)";
  }

  // Click on empty space (below the rows) deselects.
  function onScrollClick(e) {
    if (e.target.closest("tr[data-hop]")) return;
    deselect();
  }

  function openRowMenu(e, hop) {
    e.preventDefault();
    select(hop.ttl);
    menu = {
      x: e.clientX,
      y: e.clientY,
      items: [
        { label: "Copy IP", disabled: !hop.ip, onclick: () => copy(hop.ip) },
        { label: "Copy hostname", disabled: !hop.ip, onclick: () => copy(hop.label) },
        { label: "Copy row", onclick: () => copy(hopRow(hop)) },
        { label: "Copy table", onclick: copyTable },
        { separator: true },
        { label: "Set as destination", disabled: !hop.ip, onclick: () => setDestination(hop.ip) },
      ],
    };
  }
</script>

<!-- Deselect on empty-space click mirrors the desktop app; the keyboard path is
     Escape, handled globally in App. -->
<!-- svelte-ignore a11y_click_events_have_key_events -->
<div class="table-scroll" role="presentation" onclick={onScrollClick} oncontextmenu={(e) => e.preventDefault()}>
  <table class="hops">
    <thead>
      <tr>
        {#each COLUMNS as col}
          <th class:host={col === "Host"} class:num={NUMERIC.has(col)}>{col}</th>
        {/each}
      </tr>
    </thead>
    <tbody>
      {#each $store.hops as hop (hop.ttl)}
        {@const selected = $store.selection === hop.ttl}
        <tr
          data-hop
          class:selected
          onclick={() => select(hop.ttl)}
          oncontextmenu={(e) => openRowMenu(e, hop)}
        >
          <td class="num">{hop.ttl}</td>
          <td class="host" style="color:{hostColor(hop, selected)}">{hop.label}</td>
          <td class="num">
            <span class="loss">
              <span style="color:{lossColor(hop.loss_pct, selected)}">{hop.loss_pct.toFixed(1)}</span>
              <span class="loss-trend"><TrendTriangle trend={hop.trend} {selected} /></span>
            </span>
          </td>
          <td class="num">{hop.sent}</td>
          <td class="num">{hop.recv}</td>
          <td class="num">{fmt(hop.last)}</td>
          <td class="num">{fmt(hop.avg)}</td>
          <td class="num">{fmt(hop.best)}</td>
          <td class="num">{fmt(hop.worst)}</td>
        </tr>
      {/each}
    </tbody>
  </table>

  {#if $store.hops.length === 0}
    <p class="empty">Enter a host above and press Start to begin tracing.</p>
  {/if}
</div>

{#if menu}
  <ContextMenu {...menu} onclose={() => (menu = null)} />
{/if}
