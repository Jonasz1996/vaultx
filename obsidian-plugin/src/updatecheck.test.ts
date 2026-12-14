import { describe, expect, it } from "vitest";
import type { Http, HttpRequest } from "./api";
import { type ReleaseInfo, compareVersions, latestRelease, updateNotice, versionReport } from "./updatecheck";

const SHA = "a".repeat(64);
const release = (version: string): ReleaseInfo => ({
  name: "vaultx-ssh-agent",
  version,
  files: { "vaultx-ssh-agent.mjs": { sha256: SHA, size: 10 } },
});

function fake(status: number, body: string, seen: HttpRequest[] = []): Http {
  return async (req) => {
    seen.push(req);
    return { status, text: body, bytes: new ArrayBuffer(0) };
  };
}

describe("compareVersions", () => {
  it("vergelijkt getal per getal, een achtervoegsel is ouder", () => {
    expect(compareVersions("0.10.0", "0.9.9")).toBe(1);
    expect(compareVersions("0.2.0", "0.2.0")).toBe(0);
    expect(compareVersions("0.2.0-beta", "0.2.0")).toBe(-1);
    expect(compareVersions("1.0.0", "0.99.99")).toBe(1);
  });
});

describe("latestRelease", () => {
  it("leest versie.json van de juiste map", async () => {
    const seen: HttpRequest[] = [];
    const body = JSON.stringify({ ...release("0.3.0"), files: { "vaultx-ssh-agent.mjs": { sha256: SHA, size: 5 }, x: { sha256: "kapot" } } });
    const r = await latestRelease(fake(200, body, seen), "https://vaultx.example", "vaultx-ssh-agent");
    expect(seen[0]).toMatchObject({ url: "https://vaultx.example/ssh/versie.json", method: "GET" });
    expect(r).toEqual({ name: "vaultx-ssh-agent", version: "0.3.0", files: { "vaultx-ssh-agent.mjs": { sha256: SHA, size: 5 } } });
    const notes: HttpRequest[] = [];
    await latestRelease(fake(404, "", notes), "https://vaultx.example", "vaultx-notes");
    expect(notes[0].url).toBe("https://vaultx.example/obsidian/vaultx-sync/versie.json");
  });

  it("zegt niets bij een fout, een oudere VaultX (index.html) of een rare versie", async () => {
    const server = "https://vaultx.example";
    expect(await latestRelease(fake(404, "niet gevonden"), server, "vaultx-notes")).toBeNull();
    expect(await latestRelease(fake(200, "<!doctype html><html>"), server, "vaultx-notes")).toBeNull();
    expect(await latestRelease(fake(200, JSON.stringify({ version: "latest" })), server, "vaultx-notes")).toBeNull();
    expect(await latestRelease(fake(200, "null"), server, "vaultx-notes")).toBeNull();
    const broken: Http = async () => {
      throw new Error("ECONNREFUSED");
    };
    expect(await latestRelease(broken, server, "vaultx-notes")).toBeNull();
  });

  it("wacht hoogstens de time-out", async () => {
    const never: Http = () => new Promise(() => undefined);
    const start = Date.now();
    expect(await latestRelease(never, "https://vaultx.example", "vaultx-notes", 50)).toBeNull();
    expect(Date.now() - start).toBeLessThan(2000);
  });
});

describe("melding", () => {
  it("enkel bij een nieuwere versie, met de download en de sha256", () => {
    const server = "https://vaultx.example";
    expect(updateNotice("vaultx-ssh-agent", "0.2.0", server, release("0.2.0"))).toBeNull();
    expect(updateNotice("vaultx-ssh-agent", "0.2.0", server, release("0.1.9"))).toBeNull();
    expect(updateNotice("vaultx-ssh-agent", "0.2.0", server, null)).toBeNull();
    expect(updateNotice("vaultx-ssh-agent", "0.2.0", server, release("0.3.0"))).toBe(
      `Nieuwe versie 0.3.0 van vaultx-ssh-agent (je hebt 0.2.0): download https://vaultx.example/ssh/vaultx-ssh-agent.mjs (sha256 ${SHA}) en start opnieuw.`,
    );
    const notes = { name: "VaultX Sync", version: "0.3.0", files: {} };
    expect(updateNotice("vaultx-notes", "0.2.4", server, notes)).toBe(
      "Nieuwe versie 0.3.0 van vaultx-notes (je hebt 0.2.4): download https://vaultx.example/obsidian/vaultx-sync/vaultx-notes.mjs en start opnieuw.",
    );
  });

  it("--version: de versie, en met een server erbij wat die heeft", () => {
    const server = "https://vaultx.example";
    expect(versionReport("vaultx-notes", "0.2.4", null, null)).toBe("0.2.4");
    expect(versionReport("vaultx-notes", "0.2.4", server, null)).toBe(
      "0.2.4\nKon op https://vaultx.example niet nakijken of er een nieuwere versie is.",
    );
    expect(versionReport("vaultx-notes", "0.2.4", server, { name: "", version: "0.2.4", files: {} })).toBe(
      "0.2.4\nDit is de nieuwste versie op https://vaultx.example.",
    );
    expect(versionReport("vaultx-ssh-agent", "0.2.0", server, release("0.3.0")).split("\n")[1]).toMatch(/^Nieuwe versie 0\.3\.0/);
  });
});
