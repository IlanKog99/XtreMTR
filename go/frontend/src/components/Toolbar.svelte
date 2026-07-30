<script>
  import { store, PROTOCOLS, toggleTrace, togglePause, setTarget, openPrefs, updateSetting } from "../lib/store.js";

  const protocol = $derived($store.settings?.Protocol ?? "icmp");

  function onTargetKey(e) {
    if (e.key === "Enter") toggleTrace();
  }

  // Persist the port, guarding against a blank/NaN/fractional field. Go binds
  // Port as int: a non-integer (e.g. "443.5") fails json.Unmarshal before
  // Clamped() runs, so truncate to an int here. Range is clamped backend-side.
  function onPort(e) {
    const v = Math.trunc(Number(e.currentTarget.value));
    updateSetting("Port", Number.isFinite(v) && v > 0 ? v : 443);
  }
</script>

<header class="headerbar">
  {#if $store.settings}
    <select
      class="input protocol"
      aria-label="Probe protocol"
      title="Destination probe: ICMP echo, or a TCP/UDP port check"
      value={protocol}
      onchange={(e) => updateSetting("Protocol", e.currentTarget.value)}
    >
      {#each PROTOCOLS as [key, label]}
        <option value={key}>{label}</option>
      {/each}
    </select>

    {#if protocol !== "icmp"}
      <input
        class="input port"
        type="number"
        min="1"
        max="65535"
        step="1"
        aria-label="Destination port"
        title="Destination port (1–65535)"
        value={$store.settings.Port ?? 443}
        onchange={onPort}
      />
    {/if}
  {/if}

  <input
    class="input target"
    class:invalid={$store.invalidTarget}
    placeholder="Hostname or IP address"
    aria-label="Target host"
    value={$store.target}
    disabled={$store.paused}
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

  <button class="btn icon" aria-label="Preferences" title="Preferences" disabled={!$store.settings} onclick={openPrefs}>
    ⚙
  </button>
</header>
