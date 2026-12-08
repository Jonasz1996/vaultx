/// <reference types="node" />
// vaultx-notes (backlog 115): een gewone map met Markdown-bestanden, die de echte Obsidian-app
// rechtstreeks opent, end-to-end versleuteld gelijk houden met de notities in VaultX, zonder
// Obsidian-plugin. Zelfde engine en versleuteling als VaultX Sync (engine.ts, api.ts).
//
//   node vaultx-notes.mjs sync <map> [--server https://vaultx.example] [--email jij@example.com]
//
// Het master password en de user key verlaten dit toestel nooit en komen nooit op schijf. Per map
// onthoudt het commando (in je configmap, enkel voor jou leesbaar) de server, je e-mailadres, een
// apparaat-id, de syncstand en het "onthoud dit toestel"-token van de tweede stap.

import { watch } from "node:fs";
import { mkdir, readFile, realpath } from "node:fs/promises";
import { hostname, platform } from "node:os";
import { resolve, sep } from "node:path";
import { createInterface } from "node:readline";
import { Writable } from "node:stream";
import { parseArgs } from "node:util";
import manifest from "../manifest.json";
import { type Http, NeedsTwoFactor, type Session, VaultXError, VaultXRemote, login, refreshSession } from "./api";
import { type SyncOptions, renamesByContent, syncOnce, syncable } from "./engine";
import {
  type FolderConfig,
  NodeFs,
  configHome,
  configPath,
  forgetConfig,
  loadConfig,
  lockFolder,
  newConfig,
  saveConfig,
} from "./nodefs";

export const VERSION = manifest.version;

const HELP = `vaultx-notes ${VERSION}: een map met Markdown-notities (die Obsidian rechtstreeks opent)
end-to-end versleuteld gelijk houden met de notities in VaultX, zonder Obsidian-plugin.

Gebruik:
  node vaultx-notes.mjs sync <map> [opties]   synchroniseren (één keer, of blijven lopen met --watch)
  node vaultx-notes.mjs logout <map>          vergeten wat dit toestel over die map onthoudt

Opties:
  --server <url>          VaultX-server (de eerste keer; daarna onthouden per map)
  --email <adres>         je e-mailadres in VaultX (idem)
  --watch                 blijven lopen: na een wijziging (10 s stilte) en elke --interval minuten
  --interval <minuten>    standaard 5
  --config, --no-config   ook .obsidian (instellingen, thema's, plugins) synchroniseren; standaard niet
  --passwordenv <naam>    master password uit deze omgevingsvariabele (voor een timer)
  --passwordfile <pad>    master password uit dit bestand
  --max-mb <n>            grootste bijlage in MB, standaard 25
  -h, --help              deze uitleg
  -v, --version           versie

Wat er gebeurt: .md en .canvas worden VaultX-notities (titel = bestandsnaam, map = pad), andere
bestanden bijlagen. Een conflict wordt een kopie "<naam> (conflict <datum>).md"; verwijderen gaat
naar .trash/ in de map. De map zelf is niet versleuteld: gebruik schijfversleuteling.
Uitleg: docs/obsidian.md in de repo van VaultX.`;

export interface CliOptions {
  command: "sync" | "logout" | "help" | "version";
  folder?: string;
  server?: string;
  email?: string;
  watch: boolean;
  interval: number;
  config?: boolean;
  passwordEnv?: string;
  passwordFile?: string;
  maxMb: number;
}

const OPTIONS = {
  server: { type: "string" },
  email: { type: "string" },
  watch: { type: "boolean", default: false },
  interval: { type: "string" },
  config: { type: "boolean" },
  "no-config": { type: "boolean" },
  passwordenv: { type: "string" },
  passwordfile: { type: "string" },
  "max-mb": { type: "string" },
  help: { type: "boolean", short: "h" },
  version: { type: "boolean", short: "v" },
} as const;

export function parseCli(argv: string[]): CliOptions {
  let parsed: ReturnType<typeof parseArgs<{ args: string[]; allowPositionals: true; options: typeof OPTIONS }>>;
  try {
    parsed = parseArgs({ args: argv, allowPositionals: true, options: OPTIONS });
  } catch (err) {
    throw new VaultXError(`Fout gebruik: ${err instanceof Error ? err.message : String(err)} (zie --help)`);
  }
  const { values, positionals } = parsed;
  const number = (raw: string | undefined, fallback: number, name: string) => {
    if (raw === undefined) return fallback;
    const n = Number(raw);
    if (!Number.isFinite(n) || n <= 0) throw new VaultXError(`--${name} moet een getal groter dan 0 zijn`);
    return n;
  };
  const base = {
    watch: values.watch === true,
    interval: number(values.interval, 5, "interval"),
    maxMb: number(values["max-mb"], 25, "max-mb"),
    server: values.server,
    email: values.email,
    config: values["no-config"] ? false : values.config,
    passwordEnv: values.passwordenv,
    passwordFile: values.passwordfile,
  };
  if (values.help) return { ...base, command: "help" };
  if (values.version) return { ...base, command: "version" };
  const [command, folder, ...rest] = positionals;
  if (!command) return { ...base, command: "help" };
  if (command !== "sync" && command !== "logout") throw new VaultXError(`Onbekend commando: ${command} (zie --help)`);
  if (!folder) throw new VaultXError(`Geef de map: vaultx-notes ${command} <map>`);
  if (rest.length) throw new VaultXError(`Te veel argumenten: ${rest.join(" ")}`);
  return { ...base, command, folder };
}

// --------------------------------------------------------------------------- invoer

async function ask(question: string, hidden = false): Promise<string> {
  if (!process.stdin.isTTY) {
    throw new VaultXError(`${question.replace(/[:\s]+$/, "")}: geen terminal om het te vragen (zie --help).`);
  }
  // Verborgen invoer: readline schrijft zijn echo naar een stroom die niets doorlaat.
  const echo = new Writable({
    write(chunk, encoding, done) {
      if (!hidden) process.stdout.write(chunk, encoding);
      done();
    },
  });
  const rl = createInterface({ input: process.stdin, output: echo, terminal: true });
  process.stdout.write(question);
  try {
    return await new Promise<string>((done) => rl.question("", done));
  } finally {
    rl.close();
    if (hidden) process.stdout.write("\n");
  }
}

async function masterPassword(o: CliOptions): Promise<string> {
  if (o.passwordEnv) {
    const value = process.env[o.passwordEnv];
    if (!value) throw new VaultXError(`Omgevingsvariabele ${o.passwordEnv} is leeg of bestaat niet.`);
    return value;
  }
  if (o.passwordFile) return (await readFile(o.passwordFile, "utf8")).replace(/\r?\n$/, "");
  return ask("Master password: ", true);
}

// --------------------------------------------------------------------------- server

const http: Http = async (req) => {
  const r = await fetch(req.url, {
    method: req.method,
    headers: req.headers,
    body: req.body as BodyInit | undefined,
    signal: AbortSignal.timeout(120_000),
  });
  const bytes = await r.arrayBuffer();
  return { status: r.status, text: new TextDecoder().decode(bytes), bytes };
};

/** Bitwarden-apparaattypes voor een CLI: Windows 23, macOS 24, Linux 25. */
function deviceType(): number {
  if (platform() === "win32") return 23;
  if (platform() === "darwin") return 24;
  return 25;
}

export function cleanServer(raw: string): string {
  const value = raw.trim().replace(/\/+$/, "");
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new VaultXError(`Geen geldige server: ${raw}`);
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") throw new VaultXError(`Geen http(s)-adres: ${raw}`);
  return value;
}

async function unlock(cfg: FolderConfig, o: CliOptions): Promise<Session> {
  const password = await masterPassword(o);
  const credentials = { deviceId: cfg.deviceId, rememberToken: cfg.rememberToken };
  const name = `vaultx-notes (${hostname()})`;
  try {
    return await login(http, cfg.server, cfg.email, password, credentials, name, deviceType());
  } catch (err) {
    if (!(err instanceof NeedsTwoFactor)) throw err;
    if (!process.stdin.isTTY) {
      throw new VaultXError(
        "Je kluis vraagt een code van je authenticator-app. Synchroniseer één keer in een terminal; daarna onthoudt VaultX dit toestel 30 dagen.",
      );
    }
    const code = (await ask("Code uit je authenticator-app: ")).trim();
    return login(http, cfg.server, cfg.email, password, credentials, name, deviceType(), code);
  }
}

// --------------------------------------------------------------------------- commando's

function say(text: string) {
  process.stdout.write(`${text}\n`);
}

async function folderOf(raw: string, create: boolean): Promise<string> {
  const abs = resolve(raw);
  if (create) await mkdir(abs, { recursive: true });
  try {
    return await realpath(abs);
  } catch {
    throw new VaultXError(`Map bestaat niet: ${abs}`);
  }
}

async function runSync(o: CliOptions): Promise<void> {
  const folder = await folderOf(o.folder!, true);
  const cfg = (await loadConfig(folder)) ?? newConfig(folder);
  if (o.server) cfg.server = cleanServer(o.server);
  if (o.email) cfg.email = o.email.trim();
  if (o.config !== undefined) cfg.syncConfig = o.config;
  if (!cfg.server) cfg.server = cleanServer(await ask("VaultX-server (bv. https://vaultx.example.com): "));
  if (!cfg.email) cfg.email = (await ask("E-mailadres in VaultX: ")).trim();
  const host = new URL(cfg.server).hostname;
  if (cfg.server.startsWith("http:") && !["localhost", "127.0.0.1", "::1"].includes(host)) {
    say("Let op: http zonder TLS. Gebruik https als het kan.");
  }

  const release = await lockFolder(folder);
  let watching = false;
  try {
    watching = await syncFolder(folder, cfg, o, release);
  } finally {
    if (!watching) await release();
  }
}

/** Ontgrendelen en synchroniseren; true als het blijft lopen (--watch, geeft de lock zelf vrij). */
async function syncFolder(folder: string, cfg: FolderConfig, o: CliOptions, release: () => Promise<void>): Promise<boolean> {
  let session = await unlock(cfg, o);
  cfg.rememberToken = session.credentials.rememberToken;
  await saveConfig(cfg);
  const remote = new VaultXRemote(
    http,
    cfg.server,
    session,
    async (s) => {
      session = await refreshSession(http, cfg.server, s);
      return session;
    },
    `${VERSION}-cli`,
  );
  const opt: SyncOptions = {
    syncConfig: cfg.syncConfig,
    maxFileBytes: Math.round(o.maxMb * 1024 * 1024),
    pluginDir: ".obsidian/plugins/vaultx-sync",
  };

  const once = async () => {
    const fs = new NodeFs(folder, cfg.syncConfig);
    const paths = (await fs.list()).filter((p) => syncable(p, opt));
    const moved = await renamesByContent(cfg.state, paths, (p) => fs.readText(p));
    const { state, report } = await syncOnce(fs, remote, moved.state, opt);
    cfg.state = state;
    cfg.lastSync = new Date().toISOString();
    await saveConfig(cfg);
    for (const [from, to] of moved.renamed) say(`Hernoemd: ${from} -> ${to}`);
    for (const c of report.conflicts) say(`Conflict: jouw versie staat in "${c}"`);
    if (report.skipped.length) say(`Te groot, niet gesynchroniseerd: ${report.skipped.join(", ")}`);
    const removed = report.deletedLocal + report.deletedRemote;
    say(`VaultX: ${report.pulled} binnen, ${report.pushed} verstuurd, ${removed} verwijderd (${folder})`);
  };

  if (!o.watch) {
    await once();
    return false;
  }

  // Blijven lopen tot Ctrl+C; de user key blijft enkel in het geheugen van dit proces.
  let running = false;
  let again = false;
  let timer: NodeJS.Timeout | undefined;
  const round = async () => {
    if (running) {
      again = true;
      return;
    }
    running = true;
    try {
      await once();
    } catch (err) {
      process.stderr.write(`VaultX: ${err instanceof Error ? err.message : String(err)}\n`);
      if ((err as { status?: number }).status === 401) {
        await release();
        process.exit(1);
      }
    } finally {
      running = false;
      if (again) {
        again = false;
        soon();
      }
    }
  };
  const soon = () => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void round(), 10_000);
  };
  const stop = async () => {
    await release();
    process.exit(0);
  };
  process.on("SIGINT", () => void stop());
  process.on("SIGTERM", () => void stop());
  await once(); // een fout in de eerste ronde stopt meteen (fout wachtwoord, server, ...)
  setInterval(() => void round(), o.interval * 60_000);
  try {
    watch(folder, { recursive: true }, (_event, name) => {
      const parts = String(name ?? "").split(sep);
      if (!name || parts.some((p) => p.startsWith(".") && !(p === ".obsidian" && cfg.syncConfig))) return;
      soon();
    });
  } catch {
    say(`Bestanden volgen lukt niet op dit systeem: synchroniseren elke ${o.interval} minuten.`);
  }
  say(`Blijft lopen (elke ${o.interval} minuten en na een wijziging). Stoppen: Ctrl+C.`);
  return true;
}

async function runLogout(o: CliOptions): Promise<void> {
  const folder = await folderOf(o.folder!, false);
  const gone = await forgetConfig(folder);
  say(
    gone
      ? `Vergeten: server, e-mailadres en syncstand van ${folder} (${configPath(folder)}). ` +
          "Meld het toestel ook af in VaultX: Notities > ⋯ > Obsidian (VaultX Sync)… > Je toestellen."
      : `Niets onthouden voor ${folder} (configmap: ${configHome()}).`,
  );
}

export async function main(argv: string[]): Promise<number> {
  let o: CliOptions;
  try {
    o = parseCli(argv);
  } catch (err) {
    process.stderr.write(`${err instanceof Error ? err.message : String(err)}\n`);
    return 2;
  }
  if (o.command === "help") {
    say(HELP);
    return 0;
  }
  if (o.command === "version") {
    say(VERSION);
    return 0;
  }
  try {
    if (o.command === "logout") await runLogout(o);
    else await runSync(o);
    // --watch: blijft lopen via de timers tot Ctrl+C.
    if (o.command === "sync" && o.watch) await new Promise<never>(() => undefined);
    return 0;
  } catch (err) {
    process.stderr.write(`VaultX: ${err instanceof Error ? err.message : String(err)}\n`);
    return 1;
  }
}

