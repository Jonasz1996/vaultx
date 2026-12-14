/// <reference types="node" />
import type { KeyObject } from "node:crypto";
import { mkdtemp, readFile, readdir, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  WINDOWS_PIPE,
  configHome,
  defaultSocket,
  describeSign,
  duration,
  keyChange,
  loadAgentConfig,
  parseAgentCli,
  passphrasePrompt,
  saveAgentConfig,
  socketProblem,
  writeSshFiles,
} from "./sshcli";
import type { LoadedKey } from "./sshvault";

function key(itemId: string, comment: string, uris: string[] = []): LoadedKey {
  return {
    itemId,
    comment,
    type: "ssh-ed25519",
    blob: new Uint8Array([1]),
    fingerprint: `SHA256:${itemId}`,
    key: {} as KeyObject,
    publicLine: `ssh-ed25519 AAAA${itemId} ${comment}`,
    logins: uris.length ? [{ id: `login-${itemId}`, name: comment, username: "root", uris }] : [],
  };
}

describe("opties", () => {
  it("heeft veilige standaarden", () => {
    expect(parseAgentCli([]).command).toBe("help");
    const o = parseAgentCli(["start", "--server", "https://vaultx.example", "--email", "a@b.c"]);
    expect(o).toMatchObject({ command: "start", lockAfter: 8, interval: 5, sshConfig: true, server: "https://vaultx.example" });
    expect(parseAgentCli(["start", "--lock-after", "0"]).lockAfter).toBe(0);
    expect(parseAgentCli(["start", "--lock-after", "1.5", "--interval", "0.5"])).toMatchObject({ lockAfter: 1.5, interval: 0.5 });
    expect(parseAgentCli(["start", "--no-ssh-config"]).sshConfig).toBe(false);
    expect(parseAgentCli(["logout"]).command).toBe("logout");
    expect(parseAgentCli(["-v"]).command).toBe("version");
  });

  it("weigert foute waarden", () => {
    for (const bad of [
      ["start", "--lock-after", "-1"],
      ["start", "--lock-after", "abc"],
      ["start", "--lock-after", ""],
      ["start", "--lock-after", "1000"],
      ["start", "--interval", "0"],
      ["start", "--onbekend"],
      ["stop"],
      ["start", "extra"],
    ]) {
      expect(() => parseAgentCli(bad), bad.join(" ")).toThrow();
    }
  });
});

describe("plaatsen", () => {
  it("configmap volgt VAULTX_SSH_CONFIG, Windows en XDG", () => {
    expect(configHome({ VAULTX_SSH_CONFIG: "/tmp/x" }, "linux")).toBe("/tmp/x");
    expect(configHome({ APPDATA: "/appdata" }, "win32")).toBe(join("/appdata", "vaultx-ssh"));
    expect(configHome({ XDG_CONFIG_HOME: "/xdg" }, "linux")).toBe(join("/xdg", "vaultx-ssh"));
    expect(configHome({}, "darwin")).toMatch(/\.config[/\\]vaultx-ssh$/);
  });

  it("socket in XDG_RUNTIME_DIR, anders in de configmap; Windows de pipe van OpenSSH", () => {
    expect(defaultSocket("/home/j/.config/vaultx-ssh", {}, "win32")).toBe(WINDOWS_PIPE);
    expect(defaultSocket("/c", { XDG_RUNTIME_DIR: "/run/user/1000" }, "linux")).toBe(
      join("/run/user/1000", "vaultx-ssh-agent.sock"),
    );
    expect(defaultSocket("/home/j/.config/vaultx-ssh", {}, "darwin")).toBe(join("/home/j/.config/vaultx-ssh", "agent.sock"));
  });

  it("controleert de socket", () => {
    expect(socketProblem("/run/user/1000/vaultx-ssh-agent.sock")).toBeNull();
    expect(socketProblem(`/tmp/${"x".repeat(120)}`)).toMatch(/te lang/);
    expect(socketProblem(WINDOWS_PIPE)).toBeNull();
    expect(socketProblem("\\\\.\\pipe\\vaultx-ssh-agent")).toBeNull();
    expect(socketProblem("\\\\server\\share\\x")).toMatch(/named pipe/);
  });
});

describe("tekst", () => {
  it("vergrendeltijd leesbaar", () => {
    expect(duration(8)).toBe("8 uur");
    expect(duration(1.5)).toBe("1,5 uur");
    expect(duration(0.5)).toBe("30 minuten");
    expect(duration(0.001)).toBe("4 seconden");
  });

  it("logboekregel per handtekening, zonder stuurtekens", () => {
    const k = key("a", "Proxmox\u001b[2J sleutel");
    expect(describeSign({ key: k, what: { user: "root" } })).toBe('Ondertekend met "Proxmox [2J sleutel": SSH-login als root');
    expect(describeSign({ key: k, what: { namespace: "git" } })).toContain("git-handtekening");
    expect(describeSign({ key: k, what: { namespace: "file" } })).toContain("namespace file");
    expect(describeSign({ key: k, what: null })).toBe('Ondertekend met "Proxmox [2J sleutel"');
  });

  it("toont wat er bij een vernieuwing veranderde", () => {
    const a = key("a", "A");
    const b = key("b", "B");
    const c = key("c", "C");
    expect(keyChange([a, b], [a, b])).toBe("");
    expect(keyChange([a, b], [a, c])).toBe(" (nieuw: C; weg: B)");
    expect(keyChange([], [a])).toBe(" (nieuw: A)");
  });
});

describe("wachtzin vragen", () => {
  it("legt één keer uit, zegt wanneer de wachtzin niet klopte en toont de naam zonder stuurtekens", async () => {
    const out: string[] = [];
    const spy = vi.spyOn(process.stdout, "write").mockImplementation((chunk) => {
      out.push(String(chunk));
      return true;
    });
    const questions: string[] = [];
    const prompt = passphrasePrompt(async (q) => {
      questions.push(q);
      return "antwoord";
    });
    try {
      expect(await prompt("Server\u001b[2J", 1)).toBe("antwoord");
      await prompt("Server\u001b[2J", 2);
      await prompt("Ander", 1);
    } finally {
      spy.mockRestore();
    }
    expect(questions).toEqual(['  Wachtzin voor "Server [2J": ', '  Wachtzin voor "Server [2J": ', '  Wachtzin voor "Ander": ']);
    expect(out.filter((l) => l.includes("Enter = overslaan"))).toHaveLength(1);
    expect(out.join("")).toContain("De wachtzin klopt niet (poging 2 van 3).");
  });
});

describe("bestanden", () => {
  let home: string;

  beforeEach(async () => {
    home = await mkdtemp(join(tmpdir(), "vaultx-ssh-cfg-"));
  });

  afterEach(async () => {
    await rm(home, { recursive: true, force: true });
  });

  it("onthoudt server, e-mail, apparaat en onthoud-token; enkel voor jou leesbaar", async () => {
    expect(await loadAgentConfig(home)).toBeNull();
    await saveAgentConfig(home, { server: "https://v", email: "a@b.c", deviceId: "dev-1", rememberToken: "rt" });
    expect(await loadAgentConfig(home)).toEqual({ server: "https://v", email: "a@b.c", deviceId: "dev-1", rememberToken: "rt" });
    if (process.platform !== "win32") expect((await stat(join(home, "agent.json"))).mode & 0o777).toBe(0o600);
    await writeFile(join(home, "agent.json"), "{kapot");
    expect(await loadAgentConfig(home)).toBeNull();
  });

  it("schrijft publieke sleutels en ssh_config, en ruimt oude sleutels op", async () => {
    const a = key("0b4f5c5e-1111-4222-8333-944455556666", "Proxmox", ["ssh://192.168.1.5"]);
    const b = key("1b4f5c5e-1111-4222-8333-944455556666", "Los");
    let out = await writeSshFiles(home, [a, b], "/run/user/1000/vaultx-ssh-agent.sock");
    expect(out).toEqual({ path: join(home, "ssh_config"), hosts: 1, skipped: [] });
    expect((await readdir(join(home, "keys"))).sort()).toEqual([`${a.itemId}.pub`, `${b.itemId}.pub`]);
    expect(await readFile(join(home, "keys", `${a.itemId}.pub`), "utf8")).toBe(`${a.publicLine}\n`);
    const text = await readFile(join(home, "ssh_config"), "utf8");
    expect(text).toContain("Host proxmox 192.168.1.5");
    expect(text).toContain(`IdentityFile "${join(home, "keys", `${a.itemId}.pub`)}"`);

    out = await writeSshFiles(home, [b], null);
    expect(out.hosts).toBe(0);
    expect(await readdir(join(home, "keys"))).toEqual([`${b.itemId}.pub`]);
    expect(await readdir(home)).not.toContain("ssh_config.tmp");
  });
});
