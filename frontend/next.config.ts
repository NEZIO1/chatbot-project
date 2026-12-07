import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Standalone output: the Dockerfile copies only .next/standalone (a
  // pruned node_modules + server.js) into the runtime image, instead of
  // the full node_modules (frontend/CLAUDE.md, "Deploy").
  output: "standalone",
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
};

export default nextConfig;
