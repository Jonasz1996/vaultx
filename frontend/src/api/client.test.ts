import { afterEach, describe, expect, it } from "vitest";
import { currentKeyGeneration, mutationHeaders, setKeyGeneration } from "./client";

describe("sleutelgeneratie bij wijzigende requests (backlog 203)", () => {
  afterEach(() => setKeyGeneration(null));

  // De taal gaat altijd mee (X-VaultX-Locale, sinds de vertaling); in de tests is dat en.
  it("stuurt enkel de CSRF-header zolang de kluis niet ontgrendeld is", () => {
    expect(mutationHeaders()).toEqual({ "X-VaultX-CSRF": "1", "X-VaultX-Locale": "en" });
    expect(currentKeyGeneration()).toBeNull();
  });

  it("stuurt na ontgrendelen de generatie mee, na vergrendelen niet meer", () => {
    setKeyGeneration(2);
    expect(mutationHeaders()).toEqual({ "X-VaultX-CSRF": "1", "X-VaultX-Key-Generation": "2", "X-VaultX-Locale": "en" });
    expect(currentKeyGeneration()).toBe(2);
    setKeyGeneration(null);
    expect(mutationHeaders()).toEqual({ "X-VaultX-CSRF": "1", "X-VaultX-Locale": "en" });
  });
});
