import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom"],
          supabase: ["@supabase/supabase-js"],
          tanstack: ["@tanstack/react-query"],
          markdown: ["react-markdown"],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/v1": {
        target: "http://127.0.0.1:8780",
        changeOrigin: true,
      },
      "/admin/v1": {
        target: "http://127.0.0.1:8790",
        changeOrigin: true,
      },
    },
  },
});
