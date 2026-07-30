import { writable, get } from "svelte/store";
import { call, on } from "./wails.js";
import { applyTheme } from "./theme.js";

// The nine table columns, in the order every renderer shares (matches the Go
// export package's COLUMNS).
export const COLUMNS = ["#", "Host", "Loss%", "Sent", "Recv", "Last", "Avg", "Best", "Worst"];

// Export formats, in menu order, with their human labels.
export const FORMATS = [
  ["csv", "CSV"],
  ["html", "HTML"],
  ["json", "JSON"],
  ["text", "Plain text"],
];

// Destination-probe protocols, in selector order, with their labels. tcp/udp
// probe the target on a port; icmp is the default per-hop echo.
export const PROTOCOLS = [
  ["icmp", "ICMP"],
  ["tcp", "TCP"],
  ["udp", "UDP"],
];

// Layout keys with their labels for the preferences picker.
export const LAYOUT_OPTIONS = [
  ["full-bleed", "Full-bleed table"],
  ["boxed-card", "Boxed card"],
  ["sidebar", "Settings sidebar"],
];

export const store = writable({
  hops: [],
  target: "",
  running: false,
  paused: false,
  selection: null, // the selected hop's ttl, or null
  startedAt: 0,
  status: "Idle",
  invalidTarget: false,
  settings: null, // capitalized keys, straight from Go's settings.Settings
  theme: null,
  themes: [],
  prefsOpen: false,
});

const set = (patch) => store.update((s) => ({ ...s, ...patch }));

// -- helpers shared with the table -------------------------------------------

// Reconstructs one hop's export Row() (tab-joined) for "Copy row". Null times
// render as "" here, matching the export renderer, not the display "—".
const fmtCell = (v) => (v == null ? "" : v.toFixed(1));
export function hopRow(hop) {
  // Fold the reason into the host cell, matching the Go export Row().
  const label = hop.note ? `${hop.label} (${hop.note})` : hop.label;
  if (hop.pending) {
    return ["", label, "", "", "", "", "", "", ""].join("\t");
  }
  return [
    String(hop.ttl),
    label,
    hop.loss_pct.toFixed(1),
    String(hop.sent),
    String(hop.recv),
    fmtCell(hop.last),
    fmtCell(hop.avg),
    fmtCell(hop.best),
    fmtCell(hop.worst),
  ].join("\t");
}

const totalSent = (hops) => hops.reduce((n, h) => n + h.sent, 0);
const elapsed = (startedAt) => {
  const s = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
  const mm = String(Math.floor(s / 60)).padStart(2, "0");
  const ss = String(s % 60).padStart(2, "0");
  return `${mm}:${ss}`;
};

// -- startup -----------------------------------------------------------------

export async function loadTheme(key) {
  const theme = await call("GetTheme", key);
  applyTheme(theme);
  set({ theme });
  return theme;
}

export async function initApp() {
  on("hops", (payload) => {
    store.update((s) => ({
      ...s,
      hops: payload.hops ?? [],
      target: payload.target || s.target,
      status: s.running
        ? `${s.paused ? "Paused" : "Running"} · ${totalSent(payload.hops ?? [])} sent · ${elapsed(s.startedAt)}`
        : s.status,
    }));
  });
  on("error", (message) => set({ status: message, invalidTarget: true, running: false }));

  const settings = await call("GetSettings");
  const themes = await call("ListThemes");
  set({ settings, themes });
  await loadTheme(settings.Theme);
}

export const setStatus = (status) => set({ status });

// Live layout preview: App renders off settings.Layout, so updating it in the
// store switches the layout without persisting. Preferences restores it on
// Cancel and persists it via saveSettings on Save.
export function previewLayout(layout) {
  store.update((s) => (s.settings ? { ...s, settings: { ...s.settings, Layout: layout } } : s));
}

// -- trace control -----------------------------------------------------------

export const setTarget = (value) => set({ target: value, invalidTarget: false });

export async function start() {
  const target = get(store).target.trim();
  set({ invalidTarget: false, status: `Resolving ${target}…` });
  try {
    await call("Start", target);
    set({ running: true, paused: false, startedAt: Date.now(), status: "Running" });
  } catch {
    // The backend also emits an "error" event, which sets the status line.
    set({ running: false });
  }
}

export async function stop() {
  try {
    await call("Stop");
  } finally {
    // Clear running even if Stop rejects, or the button sticks on "Stop".
    set({ running: false, paused: false, status: "Idle" });
  }
}

export function toggleTrace() {
  return get(store).running ? stop() : start();
}

export async function togglePause() {
  const paused = get(store).paused;
  try {
    await call(paused ? "Resume" : "Pause");
  } catch {
    return; // backend state unchanged — leave the UI as it was
  }
  const next = !paused;
  store.update((s) => ({
    ...s,
    paused: next,
    status: s.running ? `${next ? "Paused" : "Running"} · ${totalSent(s.hops)} sent · ${elapsed(s.startedAt)}` : s.status,
  }));
}

export async function setDestination(ip) {
  if (!ip || get(store).paused) return; // no retargeting while paused (also blocked backend-side)
  try {
    await call("SetTarget", ip);
  } catch {
    return; // don't move the target box if the backend didn't retarget
  }
  store.update((s) => ({
    ...s,
    target: ip,
    invalidTarget: false,
    startedAt: s.running ? Date.now() : s.startedAt,
  }));
}

// -- selection ---------------------------------------------------------------

export const select = (ttl) => set({ selection: ttl });
export const deselect = () => set({ selection: null });

// -- clipboard / export ------------------------------------------------------

export const copy = (text) => text && call("CopyToClipboard", text);
export async function copyTable() {
  copy(await call("RenderTable", "text"));
}
export const exportAs = (format) => call("ExportDialog", format);

// -- preferences -------------------------------------------------------------

export const openPrefs = () => set({ prefsOpen: true });
export const closePrefs = () => set({ prefsOpen: false });

export async function saveSettings(next) {
  await call("SaveSettings", next);
  set({ settings: next });
}

// Updates one settings field and persists it (used by the sidebar layout).
export function updateSetting(key, value) {
  const s = get(store);
  if (!s.settings) return;
  saveSettings({ ...s.settings, [key]: value });
}
