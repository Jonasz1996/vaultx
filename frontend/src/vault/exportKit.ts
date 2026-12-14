// Noodkit (idee 4, 30/11): een versleutelde export voor USB en een blad om af te drukken.
// De export is het standaardformaat van Bitwarden ("JSON, met wachtwoord beveiligd"), zodat je je
// kluis ook terugkrijgt zonder VaultX: in Bitwarden, Vaultwarden of een nieuwe VaultX.

import { formatNumber } from "../format";
import { locale, t, type Vars } from "../i18n";
import { PBKDF2_ITERATIONS, decryptExport, encryptExport } from "./crypto";
import { IDENTITY_KEYS, type FolderView, type ItemView } from "./items";

/** De map met je notities in de noodkit (ook in de tekst van het venster Noodkit maken), in de taal van de gebruiker. */
export const notesFolder = () => t("transfer.kit.notesFolder");

const nz = (v: string) => (v ? v : null);

export function toExportItem(i: ItemView): Record<string, unknown> {
  const out: Record<string, unknown> = {
    id: i.id,
    organizationId: null,
    folderId: i.folderId,
    type: i.type,
    reprompt: i.reprompt ? 1 : 0,
    name: i.name,
    notes: nz(i.notes),
    favorite: i.favorite,
    fields: i.fields.map((f) => ({ name: nz(f.name), value: nz(f.value), type: f.type, linkedId: f.linkedId })),
    passwordHistory: i.passwordHistory.length ? i.passwordHistory : null,
    revisionDate: i.revisionDate,
    creationDate: i.creationDate,
    deletedDate: null,
    collectionIds: null,
  };
  // Gearchiveerd blijft gearchiveerd na terugzetten (Bitwarden exporteert archivedDate ook).
  if (i.archivedDate) out.archivedDate = i.archivedDate;
  if (i.type === 1)
    out.login = {
      uris: i.login.uris.filter((u) => u.uri.trim()).map((u) => ({ match: u.match, uri: u.uri.trim() })),
      username: nz(i.login.username),
      password: nz(i.login.password),
      totp: nz(i.login.totp),
      // Passkeys gaan mee zoals in een Bitwarden-export (ontsleuteld, de export zelf is versleuteld).
      fido2Credentials: i.login.passkeys
        .filter((p) => !p.raw)
        .map((p) => ({
          credentialId: p.credentialId,
          keyType: p.keyType,
          keyAlgorithm: p.keyAlgorithm,
          keyCurve: p.keyCurve,
          keyValue: p.keyValue,
          rpId: p.rpId,
          userHandle: nz(p.userHandle),
          userName: nz(p.userName),
          counter: p.counter || "0",
          rpName: nz(p.rpName),
          userDisplayName: nz(p.userDisplayName),
          discoverable: p.discoverable || "false",
          creationDate: p.creationDate,
        })),
    };
  else if (i.type === 2) out.secureNote = { type: 0 };
  else if (i.type === 3) {
    const c = i.card;
    out.card = {
      cardholderName: nz(c.cardholderName),
      brand: nz(c.brand),
      number: nz(c.number),
      expMonth: nz(c.expMonth),
      expYear: nz(c.expYear),
      code: nz(c.code),
    };
  } else if (i.type === 4) {
    const id: Record<string, string | null> = {};
    for (const k of IDENTITY_KEYS) id[k] = nz(i.identity[k]);
    out.identity = id;
  } else if (i.type === 5) out.sshKey = { ...i.sshKey };
  return out;
}

/** Een notitie uit VaultX zoals ze in de noodkit gaat. */
export interface KitNote {
  title: string;
  folder: string;
  body: string;
  kind?: "canvas";
  updated_at?: string;
}

/** Bitwarden weigert lange notities bij het importeren; ruim onder die grens blijven. */
export const NOTE_CHUNK = 5000;

function chunks(text: string, size = NOTE_CHUNK): string[] {
  if (text.length <= size) return [text];
  const out: string[] = [];
  let rest = text;
  while (rest.length > size) {
    // Bij voorkeur op een regeleinde knippen, zodat Markdown leesbaar blijft.
    let cut = rest.lastIndexOf("\n", size);
    if (cut < size / 2) cut = size;
    out.push(rest.slice(0, cut));
    rest = rest.slice(cut);
  }
  if (rest) out.push(rest);
  return out;
}

/**
 * Notities als beveiligde notities (type 2) in een eigen map, zodat ze met de rest van de kluis
 * in Bitwarden, Vaultwarden of een nieuwe VaultX leesbaar zijn. Lange notities worden in delen
 * gesplitst ("Titel (deel 2/3)").
 */
export function notesAsItems(notes: KitNote[], folderId: string): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  const now = new Date().toISOString();
  for (const n of notes) {
    const name = (n.folder ? `${n.folder}/` : "") + (n.title || t("transfer.kit.untitledNote")) + (n.kind === "canvas" ? ".canvas" : ".md");
    const parts = chunks(n.body);
    parts.forEach((body, i) => {
      out.push({
        id: globalThis.crypto.randomUUID(),
        organizationId: null,
        folderId,
        type: 2,
        reprompt: 0,
        name: parts.length > 1 ? t("transfer.kit.part", { name, n: i + 1, total: parts.length }) : name,
        notes: body || null,
        favorite: false,
        fields: null,
        passwordHistory: null,
        revisionDate: n.updated_at ?? now,
        creationDate: n.updated_at ?? now,
        deletedDate: null,
        collectionIds: null,
        secureNote: { type: 0 },
      });
    });
  }
  return out;
}

/** De onversleutelde JSON-export (enkel in het geheugen; komt nooit onversleuteld op schijf). */
export function exportJson(items: ItemView[], folders: FolderView[], notes: KitNote[] = []): string {
  const folder = notes.length ? { id: globalThis.crypto.randomUUID(), name: notesFolder() } : null;
  return JSON.stringify({
    encrypted: false,
    folders: [...folders.map((f) => ({ id: f.id, name: f.name })), ...(folder ? [folder] : [])],
    items: [
      ...items.filter((i) => !i.deletedDate && !i.broken).map(toExportItem),
      ...(folder ? notesAsItems(notes, folder.id) : []),
    ],
  });
}

export interface Kit {
  file: string;
  fileName: string;
  items: number;
  attachments: number;
  notes: number;
}

export async function makeKit(
  items: ItemView[],
  folders: FolderView[],
  password: string,
  today: string,
  notes: KitNote[] = [],
): Promise<Kit> {
  const plain = exportJson(items, folders, notes);
  const file = await encryptExport(plain, password);
  // Meteen controleren dat het bestand met dit wachtwoord weer opengaat.
  if ((await decryptExport(file, password)) !== plain) throw new Error(t("transfer.checkFailed"));
  const live = items.filter((i) => !i.deletedDate && !i.broken);
  return {
    file,
    fileName: t("transfer.kit.fileName", { date: today }),
    items: live.length,
    attachments: live.reduce((n, i) => n + i.attachments.length, 0),
    notes: notes.length,
  };
}

export function download(name: string, data: string | Uint8Array<ArrayBuffer>, type = "application/json"): void {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function sha256Hex(text: string): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/**
 * Een vertaalde zin als HTML: de tekst zelf geëscaped, daarna de plaatshouders ingevuld met `html` (al HTML,
 * bv. een <code>-blok) of met tekst die nog geëscaped moet worden (de rest van `vars`).
 */
function sentence(key: string, vars: Vars = {}, html: Record<string, string> = {}): string {
  const marks: Vars = { ...vars };
  for (const name of Object.keys(html)) marks[name] = `\uE000${name}\uE000`;
  return esc(t(key, marks)).replace(/\uE000(\w+)\uE000/g, (_m, name: string) => html[name] ?? "");
}

const counted = (what: "items" | "notes" | "attachments", n: number) => t(`transfer.n.${what}`, { count: n, n: formatNumber(n) });

/** Een blad om af te drukken: waar alles staat en hoe je terugzet. Bevat geen geheimen. In de taal van de gebruiker. */
export async function kitSheet(kit: Kit, opts: { email: string; url: string; today: string }): Promise<string> {
  const sum = await sha256Hex(kit.file);
  const line = '<span class="line"></span>';
  const k = (key: string, vars: Vars = {}, html: Record<string, string> = {}) => sentence(`transfer.kit.${key}`, vars, html);
  const file = `<code>${esc(kit.fileName)}</code>`;
  const contents = [
    kit.notes
      ? k("contentsNotes", { items: counted("items", kit.items), notes: counted("notes", kit.notes), folder: notesFolder() })
      : esc(counted("items", kit.items)),
    ...(kit.attachments ? [k("withoutFiles", { attachments: counted("attachments", kit.attachments) })] : []),
  ].join(" ");
  return `<!doctype html>
<html lang="${esc(locale())}"><head><meta charset="utf-8"><title>${k("title", { date: opts.today })}</title>
<style>
body{font:12pt/1.45 system-ui,sans-serif;max-width:46em;margin:2em auto;color:#111}
h1{font-size:18pt;margin:0 0 .2em}h2{font-size:13pt;margin:1.4em 0 .4em}
.line{display:inline-block;border-bottom:1px solid #111;min-width:22em;height:1.2em;vertical-align:bottom}
code{font:10pt ui-monospace,monospace;word-break:break-all}td{padding:.2em .8em .2em 0;vertical-align:top}
.box{border:2px solid #111;padding:.6em .9em;margin:.8em 0}
</style></head><body>
<h1>${k("heading")}</h1>
<p>${k("made", { date: opts.today })}</p>
<table>
<tr><td>VaultX</td><td>${esc(opts.url)}</td></tr>
<tr><td>${k("account")}</td><td>${esc(opts.email)}</td></tr>
<tr><td>${k("fileOnUsb")}</td><td>${file}</td></tr>
<tr><td>${k("contents")}</td><td>${contents}</td></tr>
<tr><td>${k("sha")}</td><td><code>${sum}</code></td></tr>
</table>
<div class="box">
<p>${k("fillPassword")}<br>${line}</p>
<p>${k("fillMaster")}<br>${line}</p>
<p>${k("fillRecovery")}<br>${line}</p>
</div>
<h2>${k("restore")}</h2>
<ol>
<li><b>${k("inVaultX")}</b> ${k("inVaultXText", {}, { cmd: `<code>bw import bitwardenjson ${esc(kit.fileName)}</code>` })}</li>
<li><b>${k("withoutVaultX")}</b> ${k("withoutVaultXText")}</li>
<li>${k("checkSha", {}, { cmd: `<code>sha256sum ${esc(kit.fileName)}</code>` })}</li>
</ol>
<p>${k("footer", { iterations: formatNumber(PBKDF2_ITERATIONS) })}</p>
</body></html>`;
}
