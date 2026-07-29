<script>
  import { get } from "svelte/store";
  import { store, saveSettings, loadTheme, previewLayout, FORMATS, LAYOUT_OPTIONS } from "../lib/store.js";

  let { onclose } = $props();

  const snapshot = get(store);
  const original = { ...snapshot.settings }; // for revert on cancel
  const themes = snapshot.themes;

  let draft = $state({ ...snapshot.settings });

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

  // An emptied number input binds to null; Go clamps ranges but must not get
  // null, so fall back to the value in force when the field was left blank.
  const numOr = (v, fallback) => (Number.isFinite(Number(v)) ? Number(v) : fallback);

  async function save() {
    await saveSettings({
      ...draft,
      Interval: numOr(draft.Interval, original.Interval),
      MaxHops: numOr(draft.MaxHops, original.MaxHops),
      PacketSize: numOr(draft.PacketSize, original.PacketSize),
      TimeoutMs: numOr(draft.TimeoutMs, original.TimeoutMs),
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
    <p class="dialog-sub">Probe settings apply at the start of the next trace.</p>

    <div class="field">
      <label for="pref-interval">Ping interval (s)</label>
      <input id="pref-interval" class="input" type="number" min="0.1" max="2" step="0.1" bind:value={draft.Interval} />
    </div>
    <div class="field">
      <label for="pref-hops">Max hops</label>
      <input id="pref-hops" class="input" type="number" min="1" max="64" step="1" bind:value={draft.MaxHops} />
    </div>
    <div class="field">
      <label for="pref-size">Packet size (B)</label>
      <input id="pref-size" class="input" type="number" min="32" max="1472" step="1" bind:value={draft.PacketSize} />
    </div>
    <div class="field">
      <label for="pref-timeout">Timeout (ms)</label>
      <input id="pref-timeout" class="input" type="number" min="100" max="5000" step="50" bind:value={draft.TimeoutMs} />
    </div>
    <div class="field row">
      <label for="pref-dns">Resolve DNS</label>
      <input id="pref-dns" type="checkbox" bind:checked={draft.ResolveDNS} />
    </div>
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
    <div class="field">
      <label for="pref-format">Default export format</label>
      <select id="pref-format" class="input" bind:value={draft.DefaultFormat}>
        {#each FORMATS as [key, label]}
          <option value={key}>{label}</option>
        {/each}
      </select>
    </div>

    {#if timeoutWarn}
      <p class="warn-line">Timeout is longer than the interval, so a silent hop paces at the timeout.</p>
    {/if}

    <div class="dialog-actions">
      <button class="btn" onclick={cancel}>Cancel</button>
      <button class="btn primary" onclick={save}>Save</button>
    </div>
  </div>
</div>
