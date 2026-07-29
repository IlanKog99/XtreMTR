import "./app.css";
import { mount } from "svelte";
import App from "./App.svelte";
import { initApp } from "./lib/store.js";

// Kick off backend wiring (settings, themes, live events). Fire-and-forget:
// the UI renders immediately and fills in as the promises resolve.
initApp();

export default mount(App, { target: document.getElementById("app") });
