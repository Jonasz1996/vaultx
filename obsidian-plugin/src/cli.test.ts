import { describe, expect, it } from "vitest";
import { cleanServer, parseCli } from "./cli";

describe("vaultx-notes: argumenten", () => {
  it("sync met opties", () => {
    const o = parseCli(["sync", "Notities", "--server", "https://vaultx.example/", "--email", "a@b.c", "--watch", "--interval", "2", "--no-config"]);
    expect(o).toMatchObject({ command: "sync", folder: "Notities", server: "https://vaultx.example/", watch: true, interval: 2, config: false });
    expect(parseCli(["sync", "x", "--config"]).config).toBe(true);
    expect(parseCli(["sync", "x"]).config).toBeUndefined();
    expect(parseCli(["sync", "x"]).maxMb).toBe(25);
  });

  it("help, versie en fouten", () => {
    expect(parseCli([]).command).toBe("help");
    expect(parseCli(["--version"]).command).toBe("version");
    expect(() => parseCli(["sync"])).toThrow(/Geef de map/);
    expect(() => parseCli(["wis", "x"])).toThrow(/Onbekend commando/);
    expect(() => parseCli(["sync", "x", "--interval", "0"])).toThrow(/groter dan 0/);
    expect(() => parseCli(["sync", "x", "--wachtwoord", "geheim"])).toThrow(/Fout gebruik/);
  });

  it("server", () => {
    expect(cleanServer(" https://vaultx.example/// ")).toBe("https://vaultx.example");
    expect(() => cleanServer("vaultx.example")).toThrow(/geldige server/);
    expect(() => cleanServer("ftp://vaultx.example")).toThrow(/http/);
  });
});
