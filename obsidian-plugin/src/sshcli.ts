/// <reference types="node" />
// vaultx-ssh-agent (backlog 118): een SSH-agent met de SSH-sleutels uit je VaultX-kluis, enkel in
// het geheugen. ssh, git, scp en rsync vragen er een handtekening aan via SSH_AUTH_SOCK, of via de
// IdentityAgent-regel in de ssh_config die de agent schrijft.
//
//   node vaultx-ssh-agent.mjs start [--server https://vaultx.example] [--email jij@example.com]
//
// Het master password, de user key en de private sleutels verlaten dit toestel nooit en komen
// nooit op schijf. In de configmap (enkel voor jou leesbaar) staan de server, je e-mailadres, een
// apparaat-id, het "onthoud dit toestel"-token van de tweede stap, de publieke sleutels en een
// ssh_config met de hosts van je gekoppelde logins.

import { randomUUID } from "node:crypto";
import { mkdir, readFile, readdir, rename, rm, unlink, writeFile } from "node:fs/promises";
import { homedir, hostname, platform } from "node:os";
import { join, resolve } from "node:path";
import { parseArgs } from "node:util";
import { sshTargets } from "../../frontend/src/vault/sshkeys";
import agentInfo from "../ssh-agent.json";
import { NeedsTwoFactor, type Session, VaultXError, login, refreshSession } from "./api";
import { ask, cleanServer, deviceType, nodeHttp, readMasterPassword, say, warnPlainHttp } from "./nodecli";
import { AgentInUse, type AgentServer, KeyStore, type SignEvent, listen } from "./sshagent";
import { buildSshConfig, configPath, keyFileName } from "./sshconfig";
import { type LoadedKey, MAX_ATTEMPTS, Passphrases, type VaultKeys, VaultApi, loadKeys, noTerminal, restart } from "./sshvault";
import { type ReleaseInfo, latestRelease, updateNotice, versionReport } from "./updatecheck";
import { numberLocale, pt } from "./texts";

/** Versie van het commando; staat in ssh-agent.json, zodat de webinterface ze bij de download kan tonen. */
export const AGENT_VERSION = agentInfo.version;
const TOOL = "vaultx-ssh-agent";
const DAY = 86_400_000;
/** Bitwarden-Client-Name: zo staat het toestel in Mijn kluis > Apparaten (nooit "ouder dan getest"). */
export const CLIENT_NAME = "vaultx-ssh-agent";
/** De pipe waar ssh en git van OpenSSH voor Windows standaard naar kijken. */
export const WINDOWS_PIPE = "\\\\.\\pipe\\openssh-ssh-agent";

/** The --help text, in the chosen language. */
const help = () => pt("sshcli.help", { version: AGENT_VERSION, pipe: WINDOWS_PIPE });

export interface AgentOptions {
  command: "start" | "logout" | "help" | "version";
  server?: string;
  email?: string;
  socket?: string;
  /** Uren zonder handtekening tot de agent vergrendelt; 0 = nooit. */
  lockAfter: number;
  /** Minuten tussen twee keer kijken of de kluis veranderde. */
  interval: number;
  sshConfig: boolean;
  passwordEnv?: string;
  passwordFile?: string;
}

const OPTIONS = {
  server: { type: "string" },
  email: { type: "string" },
  socket: { type: "string" },
  "lock-after": { type: "string" },
  interval: { type: "string" },
  "no-ssh-config": { type: "boolean" },
  passwordenv: { type: "string" },
  passwordfile: { type: "string" },
  help: { type: "boolean", short: "h" },
  version: { type: "boolean", short: "v" },
} as const;

export function parseAgentCli(argv: string[]): AgentOptions {
  let parsed: ReturnType<typeof parseArgs<{ args: string[]; allowPositionals: true; options: typeof OPTIONS }>>;
  try {
    parsed = parseArgs({ args: argv, allowPositionals: true, options: OPTIONS });
  } catch (err) {
    throw new VaultXError(pt("sshcli.wrongUseVSeeHelp", { v: err instanceof Error ? err.message : String(err) }));
  }
  const { values, positionals } = parsed;
  const number = (raw: string | undefined, fallback: number, name: string, min: number, max: number) => {
    if (raw === undefined) return fallback;
    const n = Number(raw);
    if (!raw.trim() || !Number.isFinite(n) || n < min || n > max) {
      throw new VaultXError(pt("sshcli.nameMustBeANumber", { name, min, max }));
    }
    return n;
  };
  const lockAfter = number(values["lock-after"], 8, "lock-after", 0, 720);
  const interval = number(values.interval, 5, "interval", 0.05, 1440);
  const base = {
    server: values.server,
    email: values.email,
    socket: values.socket,
    lockAfter,
    interval,
    sshConfig: !values["no-ssh-config"],
    passwordEnv: values.passwordenv,
    passwordFile: values.passwordfile,
  };
  if (values.help) return { ...base, command: "help" };
  if (values.version) return { ...base, command: "version" };
  const [command, ...rest] = positionals;
  if (!command) return { ...base, command: "help" };
  if (command !== "start" && command !== "logout") throw new VaultXError(pt("sshcli.unknownCommandCommandSeeHelp", { command }));
  if (rest.length) throw new VaultXError(pt("sshcli.tooManyArgumentsV", { v: rest.join(" ") }));
  return { ...base, command };
}

// --------------------------------------------------------------------------- configmap

export function configHome(env: NodeJS.ProcessEnv = process.env, plat: string = platform()): string {
  if (env.VAULTX_SSH_CONFIG) return resolve(env.VAULTX_SSH_CONFIG);
  if (plat === "win32") return join(env.APPDATA ?? join(homedir(), "AppData", "Roaming"), "vaultx-ssh");
  return join(env.XDG_CONFIG_HOME || join(homedir(), ".config"), "vaultx-ssh");
}

export function defaultSocket(home: string, env: NodeJS.ProcessEnv = process.env, plat: string = platform()): string {
  if (plat === "win32") return WINDOWS_PIPE;
  if (env.XDG_RUNTIME_DIR) return join(env.XDG_RUNTIME_DIR, "vaultx-ssh-agent.sock");
  return join(home, "agent.sock");
}

const isPipe = (path: string) => path.startsWith("\\\\");

/** Een reden waarom de agent hier niet kan luisteren, of null. */
export function socketProblem(path: string): string | null {
  if (isPipe(path)) {
    return /^\\\\[.?]\\pipe\\[^\\]+$/.test(path) ? null : pt("sshcli.notAValidNamedPipe", { path });
  }
  // Unix-sockets: hoogstens 104 (macOS) tot 108 (Linux) bytes.
  const n = Buffer.byteLength(path);
  if (n > 100) return pt("sshcli.theSocketPathIsToo", { n });
  return null;
}

export interface AgentConfig {
  server: string;
  email: string;
  deviceId: string;
  rememberToken?: string;
}

export async function loadAgentConfig(home: string): Promise<AgentConfig | null> {
  try {
    const raw = JSON.parse(await readFile(join(home, "agent.json"), "utf8")) as Record<string, unknown>;
    if (typeof raw.deviceId !== "string" || !raw.deviceId) return null;
    return {
      server: typeof raw.server === "string" ? raw.server : "",
      email: typeof raw.email === "string" ? raw.email : "",
      deviceId: raw.deviceId,
      rememberToken: typeof raw.rememberToken === "string" ? raw.rememberToken : undefined,
    };
  } catch {
    return null;
  }
}

export async function saveAgentConfig(home: string, cfg: AgentConfig): Promise<void> {
  await mkdir(home, { recursive: true, mode: 0o700 });
  const path = join(home, "agent.json");
  await writeFile(`${path}.tmp`, `${JSON.stringify(cfg, null, 2)}\n`, { mode: 0o600 });
  await rename(`${path}.tmp`, path);
}

export interface WrittenFiles {
  path: string;
  hosts: number;
  skipped: string[];
}

/** ssh_config en de publieke sleutels (keys/<item-id>.pub) schrijven; oude .pub-bestanden weg. */
export async function writeSshFiles(home: string, keys: LoadedKey[], agentSocket: string | null): Promise<WrittenFiles> {
  const keyDir = join(home, "keys");
  await mkdir(keyDir, { recursive: true, mode: 0o700 });
  const wanted = new Map(keys.map((k) => [keyFileName(k.itemId), `${k.publicLine}\n`]));
  for (const [name, text] of wanted) await writeFile(join(keyDir, name), text, { mode: 0o600 });
  for (const name of await readdir(keyDir)) {
    if (name.endsWith(".pub") && !wanted.has(name)) await unlink(join(keyDir, name)).catch(() => undefined);
  }
  const path = join(home, "ssh_config");
  const built = buildSshConfig({ keys, keyDir, agentSocket, path, version: AGENT_VERSION });
  await writeFile(`${path}.tmp`, built.text, { mode: 0o600 });
  await rename(`${path}.tmp`, path);
  return { path, hosts: built.blocks.length, skipped: built.skipped };
}

async function removeSshFiles(home: string): Promise<void> {
  await rm(join(home, "ssh_config"), { force: true });
  await rm(join(home, "keys"), { recursive: true, force: true });
}

// --------------------------------------------------------------------------- tekst

/** Geen stuurtekens naar de terminal (namen komen uit de kluis, ook uit gedeelde kluizen). */
export function printable(text: string): string {
  return text.replace(/[\u0000-\u001f\u007f-\u009f]+/g, " ").trim();
}

function clock(): string {
  return new Date().toLocaleTimeString("nl-BE", { hour12: false });
}

export function duration(hours: number): string {
  if (hours >= 1)
    return pt("sshcli.hours", {
      hours: Number.isInteger(hours) ? hours : hours.toLocaleString(numberLocale(), { maximumFractionDigits: 2 }),
    });
  const minutes = Math.round(hours * 60);
  if (minutes >= 1) return pt("sshcli.minutesMinutes", { minutes });
  return pt("sshcli.vSeconds", { v: Math.max(1, Math.round(hours * 3600)) });
}

const keyCount = (n: number) => (n === 1 ? pt("sshcli.oneKey") : pt("sshcli.nKeys", { n }));

export function describeSign(e: SignEvent): string {
  const name = `"${printable(e.key.comment)}"`;
  if (!e.what) return pt("sshcli.signedWithName", { name });
  if ("user" in e.what) return pt("sshcli.signedWithNameSshLogin", { name, printable: printable(e.what.user) });
  if (e.what.namespace === "git") return pt("sshcli.signedWithNameGitSignature", { name });
  return pt("sshcli.signedWithNameSignatureNamespace", { name, printable: printable(e.what.namespace) });
}

/** Wat er veranderde tussen twee ladingen, bv. " (nieuw: A; weg: B)". */
export function keyChange(before: readonly LoadedKey[], after: readonly LoadedKey[]): string {
  const had = new Set(before.map((k) => k.fingerprint));
  const has = new Set(after.map((k) => k.fingerprint));
  const added = after.filter((k) => !had.has(k.fingerprint)).map((k) => printable(k.comment));
  const removed = before.filter((k) => !has.has(k.fingerprint)).map((k) => printable(k.comment));
  const parts = [added.length ? pt("sshcli.newV", { v: added.join(", ") }) : "", removed.length ? pt("sshcli.gone", { v: removed.join(", ") }) : ""];
  const text = parts.filter(Boolean).join("; ");
  return text ? ` (${text})` : "";
}

function shellWord(text: string): string {
  return /^[A-Za-z0-9_./:@-]+$/.test(text) ? text : `'${text.replace(/'/g, "'\\''")}'`;
}

function targetsOf(k: LoadedKey): string {
  return k.logins
    .flatMap((l) => sshTargets(l.uris, l.username))
    .map((t) => `${t.user ? `${t.user}@` : ""}${t.host}${t.port ? `:${t.port}` : ""}`)
    .map(printable)
    .join(", ");
}

function printKeys(loaded: VaultKeys): void {
  const width = Math.min(32, Math.max(0, ...loaded.keys.map((k) => printable(k.comment).length)));
  for (const k of loaded.keys) {
    const targets = targetsOf(k);
    say(`  ${printable(k.comment).padEnd(width)}  ${k.type.padEnd(19)}  ${k.fingerprint}${targets ? `  ${targets}` : ""}`);
  }
  for (const s of loaded.skipped) say(pt("sshcli.skippedPrintablePrintable2", { printable: printable(s.name), printable2: printable(s.reason) }));
}

// --------------------------------------------------------------------------- ontgrendelen

/** De wachtzin van een sleutel vragen in de terminal (verborgen invoer, enkel in het geheugen). */
export function passphrasePrompt(read: (question: string) => Promise<string> = (q) => ask(q, true)) {
  let explained = false;
  return async (name: string, attempt: number): Promise<string> => {
    if (!explained) {
      say(pt("sshcli.keysWithAPassphraseType"));
      explained = true;
    }
    if (attempt > 1) say(pt("sshcli.thePassphraseIsWrongAttempt", { attempt, MAX_ATTEMPTS }));
    return read(pt("sshcli.passphraseForPrintable", { printable: printable(name) }));
  };
}

const http = nodeHttp({ "Bitwarden-Client-Name": CLIENT_NAME, "Bitwarden-Client-Version": AGENT_VERSION });

async function unlock(cfg: AgentConfig, o: AgentOptions): Promise<Session> {
  const password = await readMasterPassword(o);
  const credentials = { deviceId: cfg.deviceId, rememberToken: cfg.rememberToken };
  const name = `${CLIENT_NAME} (${hostname()})`;
  try {
    return await login(http, cfg.server, cfg.email, password, credentials, name, deviceType());
  } catch (err) {
    if (!(err instanceof NeedsTwoFactor)) throw err;
    if (!process.stdin.isTTY) {
      throw new VaultXError(
        pt("sshcli.yourVaultAsksForA"),
      );
    }
    const code = (await ask(pt("sshcli.codeFromYourAuthenticatorApp"))).trim();
    return login(http, cfg.server, cfg.email, password, credentials, name, deviceType(), code);
  }
}

function inUse(message: string, path: string): VaultXError {
  if (path === WINDOWS_PIPE) {
    return new VaultXError(
      pt("sshcli.messageProbablyTheWindowsService", { message }) +
        pt("sshcli.powershellAsAdministratorStopService") +
        pt("sshcli.orChooseYourOwnPipe"),
    );
  }
  return new VaultXError(pt("sshcli.messageIsAVaultxSsh", { message }));
}

// --------------------------------------------------------------------------- start

async function runStart(o: AgentOptions): Promise<number> {
  process.umask(0o077); // socket, configmap en bestanden enkel voor jou
  const home = configHome();
  const cfg = (await loadAgentConfig(home)) ?? { server: "", email: "", deviceId: randomUUID() };
  if (o.server) cfg.server = cleanServer(o.server);
  if (o.email) cfg.email = o.email.trim();
  if (!cfg.server) cfg.server = cleanServer(await ask(pt("sshcli.vaultxServerEGHttps")));
  if (!cfg.email) cfg.email = (await ask(pt("sshcli.emailAddressInVaultx"))).trim();
  warnPlainHttp(cfg.server);

  const socketPath = o.socket ? (isPipe(o.socket) ? o.socket : resolve(o.socket)) : defaultSocket(home);
  const problem = socketProblem(socketPath);
  if (problem) throw new VaultXError(problem);

  // Eerst de socket: een tweede agent op dezelfde plaats faalt dan voor het master password.
  const store = new KeyStore();
  let lastUse = Date.now();
  const onSign = (e: SignEvent) => {
    lastUse = Date.now();
    say(`${clock()} ${describeSign(e)}`);
  };
  let server: AgentServer;
  try {
    server = await listen(socketPath, store, onSign);
  } catch (err) {
    if (err instanceof AgentInUse) throw inUse(err.message, socketPath);
    throw err;
  }

  let api: VaultApi;
  let session: Session;
  let revision: string;
  let loaded: VaultKeys;
  let latest: Promise<ReleaseInfo | null> = Promise.resolve(null);
  // Enkel bij het starten en in een terminal vragen; daarna onthoudt de agent de geopende sleutels.
  const passphrases = new Passphrases(process.stdin.isTTY ? passphrasePrompt() : null);
  try {
    session = await unlock(cfg, o);
    cfg.rememberToken = session.credentials.rememberToken;
    await saveAgentConfig(home, cfg);
    api = new VaultApi(http, cfg.server, session, (s) => refreshSession(http, cfg.server, s));
    if (!(await api.pluginOn())) {
      throw new VaultXError(pt("sshcli.theSshVaultPluginIs"));
    }
    revision = await api.revision();
    latest = latestRelease(http, cfg.server, TOOL);
    loaded = await loadKeys(await api.sync(), session.key, passphrases);
  } catch (err) {
    passphrases.clear();
    await server.close();
    throw err;
  }
  passphrases.stopAsking(process.stdin.isTTY ? restart() : noTerminal());
  store.replace(loaded.keys);
  let current = loaded.keys;
  // Overgeslagen items enkel melden als ze nieuw zijn (niet bij elke vernieuwing opnieuw).
  const skipKey = (s: VaultKeys["skipped"][number]) => `${s.name}\u0000${s.reason}`;
  let skippedBefore = new Set(loaded.skipped.map(skipKey));

  const agentSocket = isPipe(socketPath) ? null : socketPath;
  const files = async (keys: LoadedKey[]) => (o.sshConfig ? writeSshFiles(home, keys, agentSocket) : null);
  if (!o.sshConfig) await removeSshFiles(home);
  const written = await files(loaded.keys);

  say(pt("sshcli.vaultxSshAgentAgentVersion", { AGENT_VERSION, keyCount: keyCount(loaded.keys.length) }));
  printKeys(loaded);
  if (!loaded.keys.length) {
    say(pt("sshcli.noSshKeysYetMake"));
  }
  say(`Agent: ${socketPath}`);
  if (socketPath === WINDOWS_PIPE) say(pt("sshcli.sshAndGitFromOpenssh"));
  else if (isPipe(socketPath)) say(`  PowerShell: $env:SSH_AUTH_SOCK = "${socketPath}"`);
  else say(`  export SSH_AUTH_SOCK=${shellWord(socketPath)}`);
  if (written) {
    say(`SSH config: ${written.path} (${written.hosts} host${written.hosts === 1 ? "" : "s"})`);
    say(pt("sshcli.putAtTheTopOf", { configPath: configPath(written.path) ?? written.path }));
    for (const s of written.skipped) say(pt("sshcli.notInTheSshConfig", { s }));
  }
  // Client-apps 14/12, punt 3: een nieuwere agent op deze VaultX melden, bij het starten en elke dag.
  let told = "";
  let checkedAt = Date.now();
  const tellUpdate = async (pending: Promise<ReleaseInfo | null>, prefix = "") => {
    const release = await pending;
    const notice = updateNotice(TOOL, AGENT_VERSION, cfg.server, release);
    if (notice && release && release.version !== told) {
      told = release.version;
      say(`${prefix}${notice}`);
    }
  };
  await tellUpdate(latest);
  say(o.lockAfter ? pt("sshcli.locksAfterDurationWithoutA", { duration: duration(o.lockAfter) }) : pt("sshcli.stopCtrlC"));

  return new Promise<number>((finish) => {
    let running = false;
    let stopped = false;
    let poll: NodeJS.Timeout | undefined;
    let idle: NodeJS.Timeout | undefined;

    const stop = async (code: number, message: string, error = false) => {
      if (stopped) return;
      stopped = true;
      clearInterval(poll);
      clearInterval(idle);
      store.clear();
      passphrases.clear();
      await server.close();
      if (error) process.stderr.write(`${message}\n`);
      else say(message);
      finish(code);
    };

    const round = async (force: boolean) => {
      if (running || stopped) return;
      running = true;
      try {
        if (!(await api.pluginOn())) {
          await stop(0, pt("sshcli.clockTheSshVaultPlugin", { clock: clock() }));
          return;
        }
        if (Date.now() - checkedAt >= DAY) {
          checkedAt = Date.now();
          await tellUpdate(latestRelease(http, cfg.server, TOOL), `${clock()} `);
        }
        const now = await api.revision();
        if (!force && now === revision) return;
        const next = await loadKeys(await api.sync(), session.key, passphrases);
        if (stopped) return;
        revision = now;
        const change = keyChange(current, next.keys);
        store.replace(next.keys);
        current = next.keys;
        await files(next.keys);
        say(pt("sshcli.clockUpdatedFromVaultxKeycount", { clock: clock(), keyCount: keyCount(next.keys.length), change }));
        for (const s of next.skipped.filter((x) => !skippedBefore.has(skipKey(x)))) {
          say(pt("sshcli.skippedPrintablePrintable2", { printable: printable(s.name), printable2: printable(s.reason) }));
        }
        skippedBefore = new Set(next.skipped.map(skipKey));
      } catch (err) {
        const text = err instanceof Error ? err.message : String(err);
        if (err instanceof VaultXError && err.status === 401) {
          await stop(1, pt("sshcli.clockVaultxTextTheAgent", { clock: clock(), text }), true);
        } else {
          process.stderr.write(pt("sshcli.clockVaultxNotReachableText", { clock: clock(), text }));
        }
      } finally {
        running = false;
      }
    };

    poll = setInterval(() => void round(false), o.interval * 60_000);
    const lockMs = o.lockAfter * 3_600_000;
    if (lockMs) {
      idle = setInterval(
        () => {
          if (Date.now() - lastUse >= lockMs) {
            void stop(0, pt("sshcli.clockLockedAfterDurationWithout", { clock: clock(), duration: duration(o.lockAfter) }));
          }
        },
        Math.max(250, Math.min(60_000, lockMs / 4)),
      );
    }
    process.on("SIGINT", () => void stop(0, pt("sshcli.stoppedKeysWiped")));
    process.on("SIGTERM", () => void stop(0, pt("sshcli.stoppedKeysWiped")));
    if (platform() !== "win32") {
      // In een terminal: venster dicht = stoppen. In de achtergrond (systemd, nohup): meteen ophalen.
      process.on("SIGHUP", () => void (process.stdout.isTTY ? stop(0, pt("sshcli.terminalClosedKeysWiped")) : round(true)));
    }
  });
}

async function runLogout(): Promise<void> {
  const home = configHome();
  const cfg = await loadAgentConfig(home);
  await rm(join(home, "agent.json"), { force: true });
  await removeSshFiles(home);
  say(
    cfg
      ? pt("sshcli.forgottenServerEmailAddressRemember", { home }) +
          pt("sshcli.alsoSignTheDeviceOut", { CLIENT_NAME })
      : pt("sshcli.nothingRememberedConfigFolderHome", { home }),
  );
}

export async function main(argv: string[]): Promise<number> {
  const major = Number(process.versions.node.split(".")[0]);
  if (major < 20) {
    process.stderr.write(pt("sshcli.vaultxSshAgentNeedsNode", { version: process.version }));
    return 1;
  }
  let o: AgentOptions;
  try {
    o = parseAgentCli(argv);
  } catch (err) {
    process.stderr.write(`${err instanceof Error ? err.message : String(err)}\n`);
    return 2;
  }
  if (o.command === "help") {
    say(help());
    return 0;
  }
  if (o.command === "version") {
    let server: string | null = null;
    try {
      server = o.server ? cleanServer(o.server) : (await loadAgentConfig(configHome()))?.server || null;
    } catch (err) {
      process.stderr.write(`${err instanceof Error ? err.message : String(err)}\n`);
      return 2;
    }
    const release = server ? await latestRelease(http, server, TOOL) : null;
    say(versionReport(TOOL, AGENT_VERSION, server, release));
    return 0;
  }
  try {
    if (o.command === "logout") {
      await runLogout();
      return 0;
    }
    return await runStart(o);
  } catch (err) {
    process.stderr.write(`VaultX: ${err instanceof Error ? err.message : String(err)}\n`);
    return 1;
  }
}
