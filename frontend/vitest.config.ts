import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    // Same "@/" alias as tsconfig.json, for tests that import route handlers.
    alias: { "@": fileURLToPath(new URL(".", import.meta.url)) },
  },
  test: {
    environment: "node",
    // CI gate (npm run test:coverage): the non-visual logic in lib/ must stay
    // tested. Thresholds sit just under the coverage measured when the gate
    // was added; raise them as tests grow, never lower them to merge a PR.
    coverage: {
      provider: "v8",
      include: ["lib/**/*.ts"],
      exclude: ["lib/**/*.test.ts", "lib/api-types.ts", "lib/types.ts"],
      reporter: ["text-summary", "text"],
      thresholds: { lines: 65, functions: 85, branches: 90, statements: 65 },
    },
  },
});
