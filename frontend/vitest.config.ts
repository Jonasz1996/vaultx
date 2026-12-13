import { defineConfig } from "vitest/config";

// Unittests van de browsercode: crypto (vectoren uit de Python-implementatie), markdown (XSS),
// taken en wachtwoordgezondheid, en de scripts naast de build (bundelgrens). `npm test`.
export default defineConfig({
  test: {
    environment: "happy-dom",
    include: ["src/**/*.test.ts", "scripts/**/*.test.mjs"],
    testTimeout: 30_000,
    setupFiles: ["src/test-setup.ts"],
  },
});
