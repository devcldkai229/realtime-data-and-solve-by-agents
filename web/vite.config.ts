import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: false,
    proxy: {
      "/health": "http://127.0.0.1:8000",
      "/ops": "http://127.0.0.1:8000",
      "/entities": "http://127.0.0.1:8000",
      "/incidents": "http://127.0.0.1:8000",
      "/actions": "http://127.0.0.1:8000",
      "/ai": "http://127.0.0.1:8000",
      "/requests": "http://127.0.0.1:8000",
      "/evidence": "http://127.0.0.1:8000",
      "/devices": "http://127.0.0.1:8000",
      "/mqtt": "http://127.0.0.1:8000",
      "/demo": "http://127.0.0.1:8000",
      "/ws": { target: "ws://127.0.0.1:8000", ws: true },
    },
  },
});
