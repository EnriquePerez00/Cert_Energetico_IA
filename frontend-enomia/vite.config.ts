import { defineConfig } from "@lovable.dev/vite-tanstack-config";

export default defineConfig({
  tanstackStart: {
    server: { entry: "server" },
  },
  vite: {
    server: {
      proxy: {
        "/api": {
          target: process.env.BACKEND_URL || "http://localhost:8081",
          changeOrigin: true,
        },
        "/auth": {
          target: process.env.BACKEND_URL || "http://localhost:8081",
          changeOrigin: true,
        },
        "/embed": {
          target: process.env.BACKEND_URL || "http://localhost:8081",
          changeOrigin: true,
        },
      },
    },
  },
});
