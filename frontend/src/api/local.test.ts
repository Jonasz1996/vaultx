import { afterEach, describe, expect, it } from "vitest";
import { isLocal, loginUrl, onIpAddress, rememberLocal } from "./client";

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

  it("herkent een IP-adres, maar niet loopback of een naam", () => {
    expect(onIpAddress("192.168.115.160")).toBe(true);
    expect(onIpAddress("[fd00::160]")).toBe(true);
    expect(onIpAddress("127.0.0.1")).toBe(false);
    expect(onIpAddress("[::1]")).toBe(false);
    expect(onIpAddress("vaultx.jbogaert.be")).toBe(false);
  });
});
