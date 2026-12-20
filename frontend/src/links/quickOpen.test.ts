import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { QuickLink } from "../api/types";
import { linkHint, linkHost, linkLabel, linkPickerItems, linkScore, openableUrl } from "./quickOpen";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const link = (id: string, name: string, url: string, tags: string[] = [], pinned = false): QuickLink => ({
  id,
  name,
  url,
  tags,
  collection_id: null,
  pinned,
});

// Zoals de server ze geeft: nieuwste eerst.
const LINKS = [
  link("g", "Grafana documentatie", "https://grafana.com/docs/", ["monitoring", "docs"]),
  link("p", "Portainer", "https://www.portainer.io/", ["docker"], true),
  link("r", "", "https://restic.readthedocs.io/en/stable/", ["backup", "docs"]),
  link("m", "Mail aan Jonas", "mailto:jonas@example.com"),
];

const names = (q: string, recent: string[] = []) => linkPickerItems(LINKS, q, recent).map((x) => linkLabel(x.link));

describe("snelkiezer van Links (backlog 170)", () => {
  it("zonder zoekterm: recent, dan vastgepind, dan nieuwste eerst", () => {
    expect(names("")).toEqual(["Portainer", "Grafana documentatie", "restic.readthedocs.io", "Mail aan Jonas"]);
    expect(names("", ["m", "r"])).toEqual(["Mail aan Jonas", "restic.readthedocs.io", "Portainer", "Grafana documentatie"]);
    expect(linkPickerItems(LINKS, "", ["r"]).map((x) => x.recent)).toEqual([true, false, false, false]);
  });

  it("zoekt op titel (vaag), host, adres en tag", () => {
    expect(names("graf")).toEqual(["Grafana documentatie"]);
    expect(names("gfdoc")).toEqual(["Grafana documentatie"]); // letters in volgorde
    expect(names("portainer.io")).toEqual(["Portainer"]); // host zonder www.
    expect(names("en/stable")).toEqual(["restic.readthedocs.io"]); // pad van het adres
    expect(names("docker")).toEqual(["Portainer"]); // tag
    expect(names("zzz")).toEqual([]);
    // Dezelfde term in de titel wint van een tag; een exacte tag wint van een titel die hem ergens bevat.
    const hub = link("h", "Docker Hub", "https://hub.docker.com/");
    expect(linkScore(hub, "docker")).toBeGreaterThan(linkScore(LINKS[1], "docker"));
    expect(linkScore(LINKS[1], "docker")).toBeGreaterThan(linkScore(link("c", "Run docker compose", "x"), "docker"));
  });

  it("#tag zoekt enkel in tags", () => {
    expect(names("#docs")).toEqual(["Grafana documentatie", "restic.readthedocs.io"]);
    expect(names("#back")).toEqual(["restic.readthedocs.io"]);
    expect(names("#graf")).toEqual([]); // geen tag, ook al staat het in de titel
    expect(names("#")).toEqual(["Portainer", "Grafana documentatie", "restic.readthedocs.io"]); // links met tags
  });

  it("bij gelijke stand: recent, vastgepind, dan op titel", () => {
    expect(names("#docs", ["r"])).toEqual(["restic.readthedocs.io", "Grafana documentatie"]);
  });

  it("opent enkel gewone adressen", () => {
    expect(openableUrl("https://grafana.com/docs/")).toBe("https://grafana.com/docs/");
    expect(openableUrl(" mailto:jonas@example.com ")).toBe("mailto:jonas@example.com");
    expect(openableUrl("javascript:alert(1)")).toBeNull();
    expect(openableUrl("JaVaScRiPt:alert(1)")).toBeNull();
    expect(openableUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(openableUrl("file:///etc/passwd")).toBeNull();
    expect(openableUrl("geen adres")).toBeNull();
  });

  it("toont host, collectie, tags en recent", () => {
    expect(linkHost("https://www.portainer.io/")).toBe("portainer.io");
    expect(linkHost("mailto:jonas@example.com")).toBe("");
    expect(linkHint(LINKS[1], true, "Homelab")).toBe("portainer.io · Homelab · #docker · vastgepind · recent geopend");
    expect(linkHint(link("x", "X", "https://x.lan/", ["a", "b", "c", "d", "e"]), false)).toBe("x.lan · #a #b #c +2");
    expect(linkHint(LINKS[3], false)).toBe("mailto:jonas@example.com");
  });
});
