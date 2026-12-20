/// <reference types="node" />
// Gedeeld door de commando's vaultx-notes en vaultx-ssh-agent (Node 20+): vragen in de terminal,
// het master password, HTTP naar VaultX en het Bitwarden-apparaattype.

import { readFile } from "node:fs/promises";
import { platform } from "node:os";
import { createInterface } from "node:readline";
import { Writable } from "node:stream";
import { type Http, VaultXError } from "./api";
import { pt } from "./texts";

export function say(text: string): void {
  process.stdout.write(`${text}\n`);
}

export async function ask(question: string, hidden = false): Promise<string> {
  if (!process.stdin.isTTY) {
    throw new VaultXError(pt("nodecli.vNoTerminalToAsk", { v: question.replace(/[:\s]+$/, "") }));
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

export interface PasswordSource {
  passwordEnv?: string;
  passwordFile?: string;
}

export async function readMasterPassword(o: PasswordSource): Promise<string> {
  if (o.passwordEnv) {
    const value = process.env[o.passwordEnv];
    if (!value) throw new VaultXError(pt("nodecli.environmentVariablePasswordenvIsEmpty", { passwordEnv: o.passwordEnv }));
    return value;
  }
  if (o.passwordFile) return (await readFile(o.passwordFile, "utf8")).replace(/\r?\n$/, "");
  return ask("Master password: ", true);
}

/** fetch voor de API-module, met extra headers op elk verzoek (bv. Bitwarden-Client-Name). */
export function nodeHttp(extra: Record<string, string> = {}): Http {
  return async (req) => {
    const r = await fetch(req.url, {
      method: req.method,
      headers: { ...extra, ...req.headers },
      body: req.body as BodyInit | undefined,
      signal: AbortSignal.timeout(120_000),
    });
    const bytes = await r.arrayBuffer();
    const headers: Record<string, string> = {};
    r.headers.forEach((value, name) => {
      headers[name] = value;
    });
    return { status: r.status, text: new TextDecoder().decode(bytes), bytes, headers };
  };
}

/** Bitwarden-apparaattypes voor een CLI: Windows 23, macOS 24, Linux 25. */
export function deviceType(): number {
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
    throw new VaultXError(pt("nodecli.notAValidServerRaw", { raw }));
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") throw new VaultXError(pt("nodecli.notAnHttpSAddress", { raw }));
  return value;
}

/** Waarschuwen bij http zonder TLS, behalve op dit toestel zelf. */
export function warnPlainHttp(server: string): void {
  const host = new URL(server).hostname;
  if (server.startsWith("http:") && !["localhost", "127.0.0.1", "::1", "[::1]"].includes(host)) {
    say(pt("nodecli.noteHttpWithoutTlsUse"));
  }
}
