/// <reference types="node" />
import type { KeyObject } from "node:crypto";
import { describe, expect, it } from "vitest";
import { buildSshConfig, configPath, hostBlocks, keyFileName, slug } from "./sshconfig";
import type { LinkedLogin, LoadedKey } from "./sshvault";

function key(itemId: string, comment: string, logins: LinkedLogin[]): LoadedKey {
  return {
    itemId,
    comment,
    type: "ssh-ed25519",
    blob: new Uint8Array([1]),
    fingerprint: `SHA256:${itemId}`,
    key: {} as KeyObject,
    publicLine: `ssh-ed25519 AAAA ${comment}`,
    logins,
  };
}

const proxmox: LinkedLogin = {
  id: "l1",
  name: "Proxmox root",
  username: "root",
  uris: ["https://pve.example:8006", "ssh://192.168.1.5"],
};
const git: LinkedLogin = { id: "l2", name: "Git deploy", username: "jonas", uris: ["ssh://deploy@Git.Example:2222"] };

const input = (keys: LoadedKey[], agentSocket: string | null = "/run/user/1000/vaultx-ssh-agent.sock") => ({
  keys,
  keyDir: "/home/j/.config/vaultx-ssh/keys",
  agentSocket,
  path: "/home/j/.config/vaultx-ssh/ssh_config",
  version: "0.1.0",
});

describe("ssh_config", () => {
  it("maakt een Host-blok per ssh://-adres van een gekoppelde login, met alle sleutels van die login", () => {
    const { text, blocks, skipped } = buildSshConfig(
      input([key("id-a", "Proxmox sleutel", [proxmox]), key("id-b", "Deploy", [git, proxmox])]),
    );
    expect(skipped).toEqual([]);
    expect(blocks.map((b) => b.alias)).toEqual(["git-deploy", "proxmox-root"]);
    expect(text).toContain('#   Include "/home/j/.config/vaultx-ssh/ssh_config"');
    expect(text).toContain(
      [
        "# Proxmox root (sleutel: Proxmox sleutel, Deploy)",
        "Host proxmox-root 192.168.1.5",
        "    HostName 192.168.1.5",
        "    User root",
        '    IdentityFile "/home/j/.config/vaultx-ssh/keys/id-a.pub"',
        '    IdentityFile "/home/j/.config/vaultx-ssh/keys/id-b.pub"',
        "    IdentitiesOnly yes",
        '    IdentityAgent "/run/user/1000/vaultx-ssh-agent.sock"',
        "",
      ].join("\n"),
    );
    expect(text).toContain(
      [
        "Host git-deploy git.example",
        "    HostName git.example",
        "    User deploy",
        "    Port 2222",
        '    IdentityFile "/home/j/.config/vaultx-ssh/keys/id-b.pub"',
      ].join("\n"),
    );
    // Geen https-adressen en geen private sleutels.
    expect(text).not.toContain("pve.example");
    expect(text).not.toContain("PRIVATE");
  });

  it("geeft elke naam en host maar één keer een blok", () => {
    const second = { ...proxmox, id: "l3", uris: ["ssh://192.168.1.5", "ssh://root@[fd00::5]:2200"] };
    const { blocks } = hostBlocks([key("id-a", "A", [proxmox]), key("id-c", "C", [second])]);
    expect(blocks.map((b) => b.patterns)).toEqual([
      ["proxmox-root", "192.168.1.5"],
      ["proxmox-root-2"],
      ["proxmox-root-3", "fd00::5"],
    ]);
    expect(blocks[2].port).toBe(2200);
  });

  it("slaat adressen met vreemde tekens over en houdt namen op één regel", () => {
    const odd: LinkedLogin = { id: "l4", name: "Raar\nHost *", username: "a b", uris: ["ssh://host.example"] };
    const odd2: LinkedLogin = { id: "l5", name: "Optie", username: "", uris: ["ssh://-oProxyCommand=x"] };
    const { text, skipped, blocks } = buildSshConfig(input([key("id-d", "D\nHost *", [odd, odd2, git])]));
    expect(blocks).toHaveLength(1);
    expect(skipped).toEqual(["Optie: ssh://-oProxyCommand=x", "Raar Host *: ssh://a b@host.example"]);
    expect(text).toContain("# Git deploy (sleutel: D Host *)");
    expect(text.split("\n").filter((l) => l.startsWith("Host "))).toEqual(["Host git-deploy git.example"]);
  });

  it("zonder agent-pad (Windows-pipe) geen IdentityAgent; zonder logins enkel uitleg", () => {
    expect(buildSshConfig(input([key("id-b", "Deploy", [git])], null)).text).not.toContain("IdentityAgent");
    const empty = buildSshConfig(input([key("id-e", "Los", [])]));
    expect(empty.blocks).toEqual([]);
    expect(empty.text).toContain("nog geen logins met een ssh://-adres");
    expect(empty.text).not.toMatch(/^Host /m);
  });

  it("zet paden veilig in de ssh_config", () => {
    expect(configPath("/home/j/100%/sock")).toBe('"/home/j/100%%/sock"');
    expect(configPath('/home/"x"/sock')).toBeNull();
    expect(configPath("/home/${HOME}/sock")).toBeNull();
    expect(keyFileName("0b4f5c5e-1111-4222-8333-944455556666")).toBe("0b4f5c5e-1111-4222-8333-944455556666.pub");
    expect(keyFileName("../../etc/passwd")).toMatch(/^[0-9a-f]{32}\.pub$/);
    expect(slug("Één Ünicode — test!")).toBe("een-unicode-test");
    expect(slug("***")).toBe("vaultx");
  });
});
