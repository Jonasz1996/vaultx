/// <reference types="node" />
// vaultx-notes (backlog 115): een gewone map op schijf als LocalFs voor de sync-engine, plus wat het
// commando per map onthoudt. Enkel Node; de Obsidian-plugin gebruikt dit niet.

import { createHash, randomUUID } from "node:crypto";
import { access, mkdir, open, readFile, readdir, rename, unlink, writeFile } from "node:fs/promises";
import { homedir, platform } from "node:os";
import { dirname, join, resolve, sep } from "node:path";
import { VaultXError } from "./api";
import { type LocalFs, type SyncState, emptyState } from "./engine";
import { pt } from "./texts";

const exists = (p: string) => access(p).then(
  () => true,
  () => false,
);

/** "a/b.md" -> "a/b 2.md" */
function numbered(path: string, n: number): string {
  const slash = path.lastIndexOf("/");
  const dot = path.lastIndexOf(".");
  return dot > slash + 1 ? `${path.slice(0, dot)} ${n}${path.slice(dot)}` : `${path} ${n}`;
}

/**
 * De map van een kluis. Paden zijn relatief met "/" (zoals in Obsidian). Niets komt buiten de map:
 * een pad met "..", een absoluut pad of een symbolische link wordt geweigerd of overgeslagen.
 * Verwijderen = naar `.trash/` in de map (zoals Obsidian), nooit hard weg.
 */
export class NodeFs implements LocalFs {
  readonly root: string;

  constructor(
    root: string,
    private syncConfig = false,
  ) {
    this.root = resolve(root);
  }

  full(path: string): string {
    const parts = path.split("/");
    const windows = platform() === "win32" && (path.includes("\\") || /^[a-zA-Z]:/.test(path));
    if (!path || path.includes("\0") || windows || parts.some((p) => p === "" || p === "." || p === "..")) {
      throw new VaultXError(pt("nodefs.invalidPathV", { v: JSON.stringify(path) }));
    }
    const out = resolve(this.root, ...parts);
    if (!out.startsWith(this.root + sep)) throw new VaultXError(pt("nodefs.pathOutsideTheFolderV", { v: JSON.stringify(path) }));
    return out;
  }

  async list(): Promise<string[]> {
    const out: string[] = [];
    const walk = async (dir: string, rel: string) => {
      for (const e of await readdir(dir, { withFileTypes: true })) {
        const path = rel ? `${rel}/${e.name}` : e.name;
        if (e.isDirectory()) {
          // Verborgen mappen (.git, .trash, ...) niet doorlopen; .obsidian enkel met --config.
          if (e.name.startsWith(".") && !(path === ".obsidian" && this.syncConfig)) continue;
          await walk(join(dir, e.name), path);
        } else if (e.isFile()) {
          out.push(path);
        }
        // Symbolische links en andere speciale bestanden: nooit volgen.
      }
    };
    await walk(this.root, "");
    return out;
  }

  readText(path: string) {
    return readFile(this.full(path), "utf8");
  }

  async readBytes(path: string) {
    return new Uint8Array(await readFile(this.full(path)));
  }

  /** Eerst een verborgen tijdelijk bestand, dan hernoemen: Obsidian ziet nooit een half bestand. */
  private async write(path: string, data: string | Uint8Array) {
    const target = this.full(path);
    await mkdir(dirname(target), { recursive: true });
    const tmp = join(dirname(target), `.${randomUUID()}.vaultx-tmp`);
    try {
      await writeFile(tmp, data);
      await rename(tmp, target);
    } catch (err) {
      await unlink(tmp).catch(() => undefined);
      throw err;
    }
  }

  writeText(path: string, text: string) {
    return this.write(path, text);
  }

  writeBytes(path: string, data: Uint8Array) {
    return this.write(path, data);
  }

  async remove(path: string) {
    const from = this.full(path);
    let to = this.full(`.trash/${path}`);
    for (let i = 2; await exists(to); i++) to = this.full(`.trash/${numbered(path, i)}`);
    await mkdir(dirname(to), { recursive: true });
    await rename(from, to);
  }

  async rename(from: string, to: string) {
    const target = this.full(to);
    await mkdir(dirname(target), { recursive: true });
    await rename(this.full(from), target);
  }
}

// --------------------------------------------------------------------------- wat het commando onthoudt

/** Per map. Nooit: het master password, de user key of een access/refresh-token. */
export interface FolderConfig {
  folder: string;
  server: string;
  email: string;
  deviceId: string;
  /** "Onthoud dit toestel" van de tweede stap (30 dagen), zoals de Bitwarden-apps. */
  rememberToken?: string;
  syncConfig: boolean;
  lastSync?: string;
  state: SyncState;
}

export function configHome(env: NodeJS.ProcessEnv = process.env): string {
  if (env.VAULTX_NOTES_CONFIG) return resolve(env.VAULTX_NOTES_CONFIG);
  if (platform() === "win32") return join(env.APPDATA ?? join(homedir(), "AppData", "Roaming"), "vaultx-notes");
  return join(env.XDG_CONFIG_HOME || join(homedir(), ".config"), "vaultx-notes");
}

export function configPath(folder: string, home = configHome()): string {
  return join(home, `${createHash("sha256").update(folder).digest("hex").slice(0, 16)}.json`);
}

export function newConfig(folder: string): FolderConfig {
  return { folder, server: "", email: "", deviceId: randomUUID(), syncConfig: false, state: emptyState() };
}

export async function loadConfig(folder: string, home = configHome()): Promise<FolderConfig | null> {
  try {
    const raw = JSON.parse(await readFile(configPath(folder, home), "utf8")) as Partial<FolderConfig>;
    if (raw.folder !== folder) return null;
    return { ...newConfig(folder), ...raw, state: raw.state ?? emptyState() };
  } catch {
    return null;
  }
}

/** Enkel voor jou leesbaar (0600 in een map met 0700). */
export async function saveConfig(cfg: FolderConfig, home = configHome()): Promise<void> {
  await mkdir(home, { recursive: true, mode: 0o700 });
  const target = configPath(cfg.folder, home);
  const tmp = `${target}.${randomUUID()}.tmp`;
  const keep: FolderConfig = {
    folder: cfg.folder,
    server: cfg.server,
    email: cfg.email,
    deviceId: cfg.deviceId,
    ...(cfg.rememberToken ? { rememberToken: cfg.rememberToken } : {}),
    syncConfig: cfg.syncConfig,
    ...(cfg.lastSync ? { lastSync: cfg.lastSync } : {}),
    state: cfg.state,
  };
  await writeFile(tmp, JSON.stringify(keep, null, 2), { mode: 0o600 });
  await rename(tmp, target);
}

export async function forgetConfig(folder: string, home = configHome()): Promise<boolean> {
  try {
    await unlink(configPath(folder, home));
    return true;
  } catch {
    return false;
  }
}

/** Eén sync tegelijk per map (ook over twee terminals of een timer heen). */
export async function lockFolder(folder: string, home = configHome()): Promise<() => Promise<void>> {
  await mkdir(home, { recursive: true, mode: 0o700 });
  const file = `${configPath(folder, home)}.lock`;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const fh = await open(file, "wx", 0o600);
      await fh.writeFile(String(process.pid));
      await fh.close();
      return () => unlink(file).catch(() => undefined);
    } catch (err) {
      if ((err as NodeJS.ErrnoException).code !== "EEXIST") throw err;
      const pid = Number((await readFile(file, "utf8").catch(() => "")).trim());
      let alive = false;
      if (pid > 0) {
        try {
          process.kill(pid, 0);
          alive = true;
        } catch (e) {
          alive = (e as NodeJS.ErrnoException).code === "EPERM";
        }
      }
      if (alive) throw new VaultXError(pt("nodefs.aSyncIsAlreadyRunning", { pid }));
      await unlink(file).catch(() => undefined); // achtergebleven na een crash
    }
  }
  throw new VaultXError(pt("nodefs.couldNotLockTheFolder"));
}
