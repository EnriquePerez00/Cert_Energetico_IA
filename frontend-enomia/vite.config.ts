import { defineConfig } from "@lovable.dev/vite-tanstack-config";

export default defineConfig({
  tanstackStart: {
    server: { entry: "server" },
  },
  vite: {
    server: {
      port: 5174,
      host: "127.0.0.1",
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
        "/static": {
          target: process.env.BACKEND_URL || "http://localhost:8081",
          changeOrigin: true,
        },
      },
    },
  },
});

