// Thin wrappers over the Wails production bindings. Under `-tags production`
// the runtime injects window.go (bound methods) and window.runtime (events),
// so no generated wailsjs directory is needed.
export const call = (method, ...args) => window.go.main.App[method](...args);
export const on = (event, cb) => window.runtime.EventsOn(event, cb);
