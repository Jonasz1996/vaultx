import { defineConfig } from "vitest/config";

// Unittests van de browsercode: crypto (vectoren uit de Python-implementatie), markdown (XSS),
// taken en wachtwoordgezondheid. `npm test`.
export default defineConfig({
  test: {
    environment: "happy-dom",
    include: ["src/**/*.test.ts"],
    testTimeout: 30_000,
  },
});
