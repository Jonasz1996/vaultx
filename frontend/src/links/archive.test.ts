import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { archiveNote } from "./archive";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

describe("archiveNote (backlog 205)", () => {
  it("zegt niets zonder wachtrij of fout", () => {
    expect(archiveNote({ archive_status: null, archive_error: null })).toBe("");
    expect(archiveNote({})).toBe("");
    expect(archiveNote({ archive_status: "wachtrij", archive_error: null })).toBe("");
  });

  it("geeft de reden van een mislukte poging", () => {
    expect(archiveNote({ archive_status: "mislukt", archive_error: "de server antwoordde HTTP 404" })).toBe(
      "Bewaren mislukt: de server antwoordde HTTP 404.",
    );
    expect(archiveNote({ archive_status: "mislukt", archive_error: null })).toBe("Bewaren mislukt.");
    expect(archiveNote({ archive_status: "wachtrij", archive_error: "niet bereikbaar" })).toBe(
      "Vorige poging mislukt (niet bereikbaar); VaultX probeert het later opnieuw.",
    );
  });
});
