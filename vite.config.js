import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [tailwindcss()],
  root: ".",
  base: "/static/",
  build: {
    outDir: "staticfiles",
    manifest: true,
    rollupOptions: { input: "frontend/main.js" },
  },
  server: { host: "localhost", port: 5173, strictPort: true, origin: "http://localhost:5173" },
});
