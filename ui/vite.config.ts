import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The agent serves the built dashboard from aircopy/web/dist.
// `npm run dev` proxies API calls to a running agent on 127.0.0.1:47801.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: { outDir: "../aircopy/web/dist", emptyOutDir: true },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:47801", changeOrigin: true, ws: true },
    },
  },
});
