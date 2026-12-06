import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Relative base: the page is loaded from a file on disk by pywebview.
export default defineConfig({
  base: "./",
  plugins: [react()],
  build: { outDir: "dist", emptyOutDir: true },
});
