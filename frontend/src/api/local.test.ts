import { afterEach, describe, expect, it } from "vitest";
import { isLocal, loginUrl, rememberLocal } from "./client";

function at(url: string) {
  window.history.replaceState(null, "", url);
}

describe("lokaal inloggen (standalone)", () => {
  afterEach(() => {
    sessionStorage.clear();
    at("/");
  });

  it("onthoudt ?lokaal=1 voor het tabblad en houdt het bij een nieuwe loginpagina", () => {
    at("/login?lokaal=1");
    rememberLocal();
    at("/kluis");
    expect(isLocal()).toBe(true);
    expect(loginUrl()).toBe(`/login?lokaal=1&next=${encodeURIComponent("/kluis")}`);
  });

  it("zonder lokaal: gewone loginpagina", () => {
    at("/kluis");
    expect(isLocal()).toBe(false);
    expect(loginUrl()).toBe(`/login?next=${encodeURIComponent("/kluis")}`);
  });
});
