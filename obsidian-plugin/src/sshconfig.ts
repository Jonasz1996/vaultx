/// <reference types="node" />
// ssh_config voor vaultx-ssh-agent (backlog 118): per gekoppelde login met een ssh://-adres een
// Host-blok, zodat `ssh <naam>` (of `ssh <host>`) de juiste gebruiker, poort en sleutel kiest. De
// IdentityFile is de publieke sleutel: ssh vraagt de private helft aan de agent. Op schijf staan
// dus enkel publieke sleutels en hostnamen, nooit een private sleutel.

import { createHash } from "node:crypto";
import { join } from "node:path";
import { sshTargets } from "../../frontend/src/vault/sshkeys";
import type { LoadedKey } from "./sshvault";

export interface HostBlock {
  /** Korte naam uit de naam van de login, bv. "proxmox-root". */
  alias: string;
  /** Ook de host zelf als patroon, tenzij een eerder blok hem al heeft. */
  patterns: string[];
  host: string;
  user: string;
  port: number | null;
  login: string;
  keys: LoadedKey[];
}

export interface SshConfigInput {
  keys: LoadedKey[];
  /** Map met de publieke sleutels (<item-id>.pub). */
  keyDir: string;
  /** IdentityAgent: het pad van de socket, of null (Windows: de standaard-pipe van OpenSSH). */
  agentSocket: string | null;
  /** Waar het bestand zelf komt (voor de Include-regel in de uitleg bovenaan). */
  path: string;
  version: string;
}

export interface SshConfigResult {
  text: string;
  blocks: HostBlock[];
  /** ssh://-adressen die niet in een ssh_config passen (rare tekens in gebruiker of host). */
  skipped: string[];
}

// Geen spaties, aanhalingstekens, jokers (* ?), ! of %, en niet beginnen met een streepje.
const SAFE_USER = /^[A-Za-z0-9._][A-Za-z0-9._-]{0,63}$/;
const SAFE_HOST = /^[A-Za-z0-9._:][A-Za-z0-9._:-]{0,252}$/;

/** Bestandsnaam van de publieke sleutel van een item (item-ids zijn uuid's). */
export function keyFileName(itemId: string): string {
  if (/^[A-Za-z0-9-]{1,64}$/.test(itemId)) return `${itemId}.pub`;
  return `${createHash("sha256").update(itemId).digest("hex").slice(0, 32)}.pub`;
}

/** "Proxmox root (PVE)" -> "proxmox-root-pve". */
export function slug(name: string): string {
  const s = name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/, "");
  return s || "vaultx";
}

/** Een pad als argument in ssh_config: tussen aanhalingstekens, % verdubbeld (tokens van ssh). */
export function configPath(path: string): string | null {
  const p = process.platform === "win32" ? path.replace(/\\/g, "/") : path;
  if (/["\r\n]/.test(p) || p.includes("${")) return null;
  return `"${p.replace(/%/g, "%%")}"`;
}

const oneLine = (text: string) => text.replace(/[\u0000-\u001f\u007f]+/g, " ").trim();

export function hostBlocks(keys: LoadedKey[]): { blocks: HostBlock[]; skipped: string[] } {
  // Per login de sleutels die eraan gekoppeld zijn (een login kan meer dan één sleutel hebben).
  const logins = new Map<string, { login: LoadedKey["logins"][number]; keys: LoadedKey[] }>();
  for (const k of keys) {
    for (const l of k.logins) {
      const hit = logins.get(l.id) ?? { login: l, keys: [] };
      hit.keys.push(k);
      logins.set(l.id, hit);
    }
  }
  const blocks: HostBlock[] = [];
  const skipped: string[] = [];
  const used = new Set<string>();
  const sorted = [...logins.values()].sort((a, b) => a.login.name.localeCompare(b.login.name, "nl"));
  for (const { login, keys: own } of sorted) {
    for (const t of sshTargets(login.uris, login.username)) {
      const host = t.host.toLowerCase();
      if (!SAFE_HOST.test(host) || (t.user && !SAFE_USER.test(t.user))) {
        skipped.push(`${oneLine(login.name)}: ssh://${oneLine(t.user ? `${t.user}@` : "")}${oneLine(t.host)}`);
        continue;
      }
      const base = slug(login.name);
      let alias = base;
      for (let n = 2; used.has(alias); n++) alias = `${base}-${n}`;
      used.add(alias);
      const patterns = [alias];
      if (!used.has(host)) {
        used.add(host);
        patterns.push(host);
      }
      blocks.push({ alias, patterns, host, user: t.user, port: t.port, login: login.name, keys: own });
    }
  }
  return { blocks, skipped };
}

export function buildSshConfig(input: SshConfigInput): SshConfigResult {
  const { blocks, skipped } = hostBlocks(input.keys);
  const include = configPath(input.path) ?? input.path;
  const agent = input.agentSocket ? configPath(input.agentSocket) : null;
  const lines = [
    `# Gemaakt door vaultx-ssh-agent ${input.version} uit je VaultX-kluis: één blok per login met een`,
    "# ssh://-adres en een gekoppelde SSH-sleutel. Wordt overschreven zolang de agent loopt; pas de",
    "# logins aan in VaultX. Zet bovenaan ~/.ssh/config:",
    `#   Include ${include}`,
    "",
  ];
  if (!blocks.length) lines.push("# (nog geen logins met een ssh://-adres en een gekoppelde sleutel)", "");
  for (const b of blocks) {
    const files = b.keys.map((k) => configPath(join(input.keyDir, keyFileName(k.itemId)))).filter((f): f is string => !!f);
    if (!files.length) continue;
    lines.push(`# ${oneLine(b.login)} (sleutel: ${b.keys.map((k) => oneLine(k.comment)).join(", ")})`);
    lines.push(`Host ${b.patterns.join(" ")}`);
    lines.push(`    HostName ${b.host}`);
    if (b.user) lines.push(`    User ${b.user}`);
    if (b.port) lines.push(`    Port ${b.port}`);
    for (const f of files) lines.push(`    IdentityFile ${f}`);
    lines.push("    IdentitiesOnly yes");
    if (agent) lines.push(`    IdentityAgent ${agent}`);
    lines.push("");
  }
  return { text: lines.join("\n"), blocks, skipped };
}
