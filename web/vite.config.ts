import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("node_modules/zrender")) return "zrender";
          if (id.includes("node_modules/echarts")) return "echarts";
          if (id.includes("node_modules/lucide-react")) return "lucide";
          if (id.includes("node_modules/react")) return "react-vendor";
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8088",
      "/health": "http://127.0.0.1:8088",
    },
  },
});
