import "./app.css";
import { mount } from "svelte";
import App from "./App.svelte";
import { initApp, setStatus } from "./lib/store.js";

// Kick off backend wiring (settings, themes, live events). The UI renders
// immediately and fills in as the promises resolve; surface a rejection instead
// of leaving it an unhandled promise with settings stuck null.
initApp().catch((e) => setStatus(`Startup failed: ${e?.message ?? e}`));

export default mount(App, { target: document.getElementById("app") });
