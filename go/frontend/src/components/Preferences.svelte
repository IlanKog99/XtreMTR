<script>
  import { get } from "svelte/store";
  import { store, saveSettings, loadTheme, previewLayout, FORMATS, LAYOUT_OPTIONS } from "../lib/store.js";
  import NumberInput from "./NumberInput.svelte";

  let { onclose } = $props();

  const snapshot = get(store);
  const original = { ...snapshot.settings }; // for revert on cancel
  const themes = snapshot.themes;

  let draft = $state({ ...snapshot.settings });

  const TABS = [
    ["probe", "Probe"],
    ["appearance", "Appearance"],
    ["export", "Export"],
  ];
  let tab = $state("probe");

  // A timeout longer than the interval means a silent hop paces at the timeout.
  const timeoutWarn = $derived(draft.TimeoutMs / 1000 > draft.Interval);

  async function onTheme(e) {
    draft.Theme = e.currentTarget.value;
    await loadTheme(draft.Theme); // live preview
  }

  function onLayout(e) {
    draft.Layout = e.currentTarget.value;
    previewLayout(draft.Layout); // live preview via the store App reacts to
  }

  // An emptied number input binds to null/"" (and Number(null)===0 is finite), so
  // guard those explicitly and fall back to the value in force. MaxHops/PacketSize/
  // TimeoutMs bind to Go `int`: a fractional entry (e.g. 33.5) would fail
  // json.Unmarshal and be silently dropped, so truncate — clamp, never reject. The
  // range clamp itself happens backend-side in Clamped(). Interval stays float.
  const blank = (v) => v === null || v === "" || !Number.isFinite(Number(v));
  const numOr = (v, fallback) => (blank(v) ? fallback : Number(v));
  const intOr = (v, fallback) => (blank(v) ? fallback : Math.trunc(Number(v)));

  async function save() {
    await saveSettings({
      ...draft,
      Interval: numOr(draft.Interval, original.Interval),
      MaxHops: intOr(draft.MaxHops, original.MaxHops),
      PacketSize: intOr(draft.PacketSize, original.PacketSize),
      TimeoutMs: intOr(draft.TimeoutMs, original.TimeoutMs),
    });
    onclose?.();
  }

  async function cancel() {
    previewLayout(original.Layout);
    await loadTheme(original.Theme);
    onclose?.();
  }

  function onBackdrop(e) {
    if (e.target === e.currentTarget) cancel();
  }
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && cancel()} />

<!-- svelte-ignore a11y_click_events_have_key_events -->
<div class="modal-backdrop" role="presentation" onclick={onBackdrop}>
  <div class="dialog" role="dialog" aria-modal="true" aria-label="Preferences">
    <h2>Preferences</h2>

    <div class="tabs" role="tablist">
      {#each TABS as [key, label]}
        <button
          class="tab"
          class:selected={tab === key}
          role="tab"
          aria-selected={tab === key}
          onclick={() => (tab = key)}
        >
          {label}
        </button>
      {/each}
    </div>

    {#if tab === "probe"}
      <p class="dialog-sub">Probe settings apply at the start of the next trace.</p>
      <div class="field">
        <label for="pref-interval">Ping interval (s)</label>
        <NumberInput id="pref-interval" class="input" min="0.1" max="2" step="0.1" bind:value={draft.Interval} />
      </div>
      <div class="field">
        <label for="pref-hops">Max hops</label>
        <NumberInput id="pref-hops" class="input" min="1" max="64" step="1" bind:value={draft.MaxHops} />
      </div>
      <div class="field">
        <label for="pref-size">Packet size (B)</label>
        <NumberInput id="pref-size" class="input" min="32" max="1472" step="1" bind:value={draft.PacketSize} />
      </div>
      <div class="field">
        <label for="pref-timeout">Timeout (ms)</label>
        <NumberInput id="pref-timeout" class="input" min="100" max="5000" step="50" bind:value={draft.TimeoutMs} />
      </div>
      <div class="field row">
        <label for="pref-dns">Resolve DNS</label>
        <input id="pref-dns" type="checkbox" bind:checked={draft.ResolveDNS} />
      </div>
      {#if timeoutWarn}
        <p class="warn-line">Timeout is longer than the interval, so a silent hop paces at the timeout.</p>
      {/if}
    {:else if tab === "appearance"}
      <div class="field">
        <label for="pref-theme">Theme</label>
        <select id="pref-theme" class="input" value={draft.Theme} onchange={onTheme}>
          {#each themes as t}
            <option value={t.key}>{t.name}</option>
          {/each}
        </select>
      </div>
      <div class="field">
        <label for="pref-layout">Layout</label>
        <select id="pref-layout" class="input" value={draft.Layout} onchange={onLayout}>
          {#each LAYOUT_OPTIONS as [key, label]}
            <option value={key}>{label}</option>
          {/each}
        </select>
      </div>
    {:else}
      <div class="field">
        <label for="pref-format">Default export format</label>
        <select id="pref-format" class="input" bind:value={draft.DefaultFormat}>
          {#each FORMATS as [key, label]}
            <option value={key}>{label}</option>
          {/each}
        </select>
      </div>
      <p class="dialog-sub">Clicking Export uses this format. Right-click Export to pick another just once.</p>
    {/if}

    <div class="dialog-actions">
      <button class="btn" onclick={cancel}>Cancel</button>
      <button class="btn primary" onclick={save}>Save</button>
    </div>
  </div>
</div>
