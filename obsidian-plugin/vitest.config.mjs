import { defineConfig } from "vitest/config";

// The tests check the Dutch texts (src/locales/nl.json), as they did before the plugin got English.
export default defineConfig({
  test: {
    setupFiles: ["./src/test-setup.ts"],
  },
});
