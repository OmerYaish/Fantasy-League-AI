import type { NextConfig } from "next";

// The browser only ever talks to this app's origin, so the session cookie set by the Google sign-in callback
// belongs to the application origin.
//
// - On Vercel (VERCEL=1 during the build), the project's root vercel.json routes /api/* to the private FastAPI
//   service on the same domain, so Next.js must not proxy anything: an empty rewrite list guarantees no request
//   is ever sent to a build-time default such as localhost:8000.
// - Elsewhere (local development, `next start`), /api/* is proxied to API_PROXY_TARGET. The value is fixed when
//   the app is built (it is written into the build's routes manifest), and it is never sent to the browser.
const ON_VERCEL = process.env.VERCEL === "1";
const API_PROXY_TARGET = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

// The FastAPI service sends the same headers on API responses (backend/app/main.py).
const SECURITY_HEADERS = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  // A temporary, unlisted evaluation site: never indexed (robots.ts and the page metadata say the same).
  { key: "X-Robots-Tag", value: "noindex, nofollow" },
];

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async headers() {
    return [{ source: "/:path*", headers: SECURITY_HEADERS }];
  },
  async rewrites() {
    return ON_VERCEL ? [] : [{ source: "/api/:path*", destination: `${API_PROXY_TARGET}/api/:path*` }];
  },
};

export default nextConfig;
