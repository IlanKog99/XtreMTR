import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// base "./" -> relative asset URLs, because the Wails asset server serves the
// embedded frontend/dist from root. outDir "dist" is what go:embed pulls in.
export default defineConfig({
  plugins: [svelte()],
  base: "./",
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
