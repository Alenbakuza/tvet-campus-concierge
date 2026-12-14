import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { VitePWA } from "vite-plugin-pwa";

declare const process: { env: Record<string, string | undefined> };

const api = process.env.CONCIERGE_API ?? "http://localhost:8000";
const API = "/api/v1/concierge";

/**
 * Service worker (section 9.3): app shell precached; reference data stale-while-revalidate (24 hours);
 * personal data network-first with a short timeout and the cached copy as fallback; mutations and streams never cached.
 */
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: "prompt",
      includeAssets: ["icon.svg"],
      manifest: {
        name: "Campus Concierge",
        short_name: "Concierge",
        description: "Your College help desk: status, requests, bookings and documents.",
        theme_color: "#0f766e",
        background_color: "#f6f8fa",
        display: "standalone",
        start_url: "/",
        icons: [
          { src: "icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
          { src: "icon.svg", sizes: "any", type: "image/svg+xml", purpose: "maskable" },
        ],
      },
      workbox: {
        navigateFallback: "/index.html",
        // Self-hosted fonts are precached so the app keeps its look offline.
        globPatterns: ["**/*.{js,css,html,svg,woff2}"],
        navigateFallbackDenylist: [/^\/api\//, /^\/webhooks\//],
        runtimeCaching: [
          {
            urlPattern: ({ url, request }) =>
              request.method === "GET" && url.pathname.startsWith(`${API}/knowledge/`),
            handler: "StaleWhileRevalidate",
            options: { cacheName: "reference", expiration: { maxAgeSeconds: 86400, maxEntries: 60 } },
          },
          {
            urlPattern: ({ url, request }) =>
              request.method === "GET" &&
              url.pathname.startsWith(`${API}/`) &&
              !url.pathname.endsWith("/stream") &&
              !url.pathname.includes("/download") &&
              !url.pathname.includes("/dev/"),
            handler: "NetworkFirst",
            options: {
              cacheName: "personal",
              networkTimeoutSeconds: 4,
              expiration: { maxAgeSeconds: 7 * 86400, maxEntries: 200 },
              cacheableResponse: { statuses: [200] },
            },
          },
        ],
      },
    }),
  ],
  server: { port: 5174, proxy: { "/api": api, "/health": api } },
  preview: { port: 5174, proxy: { "/api": api, "/health": api } },
});
