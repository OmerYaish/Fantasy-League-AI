import type { NextConfig } from "next";

// The browser only ever talks to this app's origin: /api/* is proxied to FastAPI, so the session cookie
// set by the Google sign-in callback belongs to the application origin. API_PROXY_TARGET is read on the
// server only (never inlined into the browser bundle).
const API_PROXY_TARGET = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_PROXY_TARGET}/api/:path*` }];
  },
};

export default nextConfig;
