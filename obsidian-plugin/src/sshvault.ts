/// <reference types="node" />
// De SSH-sleutels voor vaultx-ssh-agent uit de kluis halen (backlog 118): /api/sync zoals een
// Bitwarden-client, ontsleutelen op dit toestel met dezelfde code als de webkluis (items.ts,
// sshkeys.ts), en omzetten naar sleutels van node:crypto. Niets komt op schijf.

import { type JsonWebKey as NodeJwk, createPrivateKey } from "node:crypto";
import { type UserKey, openOrgKey, openPrivateKey } from "../../frontend/src/vault/crypto";
import { type ItemView, type SyncResponse, decryptCipher, setOrgKeys } from "../../frontend/src/vault/items";
import { SshKeyError, fingerprintOf, linkedLoginIds, publicKeyLine, readPrivateKey } from "../../frontend/src/vault/sshkeys";
import { type Http, type Session, VaultXError } from "./api";
import type { AgentKey } from "./sshagent";

/** De plugin in VaultX (Instellingen > Plugins); uit = de agent stopt. */
export const PLUGIN = "ssh-kluis";

export interface LinkedLogin {
  id: string;
  name: string;
  username: string;
  uris: string[];
}

export interface LoadedKey extends AgentKey {
  /** Regel voor authorized_keys, met de naam van het item als commentaar. */
  publicLine: string;
  /** De logins waaraan de sleutel gekoppeld is (eigen veld vx:login). */
  logins: LinkedLogin[];
}

export interface VaultKeys {
  keys: LoadedKey[];
  /** Items die de agent niet kan gebruiken, met de reden (wachtzin, PuTTY, beschadigd …). */
  skipped: { name: string; reason: string }[];
}

/** De paar API-oproepen van de agent, met verversen van het access token bij 401. */
export class VaultApi {
  constructor(
    private readonly http: Http,
    private readonly server: string,
    private session: Session,
    private readonly refresh: (s: Session) => Promise<Session>,
  ) {}

  private async get(path: string): Promise<unknown> {
    const call = () =>
      this.http({
        url: `${this.server}${path}`,
        method: "GET",
        headers: { Authorization: `Bearer ${this.session.accessToken}` },
      });
    let r = await call();
    if (r.status === 401) {
      this.session = await this.refresh(this.session);
      r = await call();
    }
    if (r.status === 404 && path.startsWith("/api/vaultx/")) {
      throw new VaultXError("Deze VaultX kent vaultx-ssh-agent nog niet: werk VaultX eerst bij.", 404);
    }
    if (r.status !== 200) throw new VaultXError(`VaultX antwoordde HTTP ${r.status} op ${path.split("?")[0]}`, r.status);
    return JSON.parse(r.text) as unknown;
  }

  async pluginOn(): Promise<boolean> {
    const body = (await this.get("/api/vaultx/plugins")) as { enabled?: unknown };
    return Array.isArray(body.enabled) && body.enabled.includes(PLUGIN);
  }

  /** Verandert bij elke wijziging in de kluis (zoals bij de Bitwarden-apps). */
  async revision(): Promise<string> {
    return String(await this.get("/api/accounts/revision-date"));
  }

  async sync(): Promise<SyncResponse> {
    return (await this.get("/api/sync?excludeDomains=true")) as SyncResponse;
  }
}

/** De sleutels van gedeelde kluizen openen met je private key (zoals de webkluis). */
async function openOrgs(data: SyncResponse, userKey: UserKey): Promise<void> {
  const keys = new Map<string, UserKey>();
  const orgs = data.profile?.organizations ?? [];
  if (orgs.length && data.profile?.privateKey) {
    try {
      const priv = await openPrivateKey(data.profile.privateKey, userKey);
      for (const o of orgs) {
        try {
          keys.set(o.id, await openOrgKey(o.key, priv));
        } catch {
          // Een gedeelde kluis die niet opent: haar sleutels overslaan, de rest werkt.
        }
      }
    } catch {
      // Geen bruikbare private key: enkel je eigen items.
    }
  }
  setOrgKeys(keys);
}

/** Alle SSH-items (niet in de prullenbak) als sleutels voor de agent. */
export async function loadKeys(data: SyncResponse, userKey: UserKey): Promise<VaultKeys> {
  await openOrgs(data, userKey);
  const items: ItemView[] = [];
  for (const raw of data.ciphers ?? []) {
    if (raw.deletedDate || (raw.type !== 5 && raw.type !== 1)) continue;
    items.push(await decryptCipher(raw, userKey));
  }
  const keys: LoadedKey[] = [];
  const skipped: VaultKeys["skipped"] = [];
  const seen = new Set<string>();
  for (const item of items.filter((i) => i.type === 5)) {
    if (item.broken) {
      skipped.push({ name: item.name, reason: "kon niet ontsleuteld worden" });
      continue;
    }
    try {
      const k = await readPrivateKey(item.sshKey.privateKey);
      const fingerprint = await fingerprintOf(k.publicBlob);
      if (seen.has(fingerprint)) {
        skipped.push({ name: item.name, reason: `dezelfde sleutel staat al in een ander item (${fingerprint})` });
        continue;
      }
      seen.add(fingerprint);
      const logins = linkedLoginIds(item)
        .map((id) => items.find((i) => i.id === id && i.type === 1))
        .filter((l): l is ItemView => Boolean(l))
        .map((l) => ({ id: l.id, name: l.name, username: l.login.username, uris: l.login.uris.map((u) => u.uri) }));
      keys.push({
        itemId: item.id,
        comment: item.name,
        type: k.type,
        blob: k.publicBlob,
        fingerprint,
        key: createPrivateKey({ key: k.jwk as NodeJwk, format: "jwk" }),
        publicLine: publicKeyLine(k.type, k.publicBlob, item.name),
        logins,
      });
    } catch (err) {
      skipped.push({ name: item.name, reason: err instanceof SshKeyError ? err.message : "kon niet gelezen worden" });
    }
  }
  keys.sort((a, b) => a.comment.localeCompare(b.comment, "nl"));
  return { keys, skipped };
}
