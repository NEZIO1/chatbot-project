import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Standalone output: the Dockerfile copies only .next/standalone (a
  // pruned node_modules + server.js) into the runtime image, instead of
  // the full node_modules (frontend/CLAUDE.md, "Deploy").
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  // Allow-list Google's avatar host so `next/image` can optimize the
  // profile photo on the logged-in header (UserMenu). `image` is a public
  // Google avatar URL, not a secret — safe to use client-side.
  images: {
    remotePatterns: [{ protocol: "https", hostname: "lh3.googleusercontent.com" }],
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
