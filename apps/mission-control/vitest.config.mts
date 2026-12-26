import { defineConfig } from "vitest/config";
import path from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "server-only": path.resolve(rootDir, "app/lib/test/server-only.ts"),
    },
  },
  test: {
    environment: "jsdom",
    include: ["app/**/*.test.{ts,tsx}", "electron/**/*.test.ts"],
    setupFiles: ["app/lib/test/setup.ts"],
    clearMocks: true,
    coverage: {
      provider: "v8",
      include: ["app/**/*.{ts,tsx}", "electron/**/*.ts"],
      exclude: [
        "**/*.test.{ts,tsx}",
        "app/lib/types.ts",
        "app/lib/types/**",
        "app/lib/test/**",
        "electron/test/**",
      ],
      thresholds: {
        lines: 90,
        statements: 90,
        functions: 90,
        branches: 85,
      },
      reporter: ["text", "json-summary"],
    },
  },
});
