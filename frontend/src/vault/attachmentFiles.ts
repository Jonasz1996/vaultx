// Bijlagen van kluisitems ophalen en uploaden, in de browser ont- en versleuteld. Gedeeld door het
// item (Bijlagen) en de export/import met bijlagen (backlog 207).

import { t } from "../i18n";
import type { UserKey } from "./crypto";
import { decryptAttachment, encryptAttachment, localPath, type AttachmentView, type ItemView } from "./items";

/** Wat useWebVault() aanbiedt om met de server te praten. */
export interface VaultHttp {
  request: <T>(method: string, path: string, body?: unknown) => Promise<T>;
  fetchRaw: (path: string, init?: RequestInit) => Promise<Response>;
}

/**
 * Een bijlage downloaden en ontsleutelen. De link uit de sync blijft een uur geldig; staat de
 * webkluis langer open, dan vragen we een nieuwe link (zoals de Bitwarden-apps).
 */
export async function fetchAttachment(
  http: VaultHttp,
  item: ItemView,
  att: AttachmentView,
  userKey: UserKey,
): Promise<Uint8Array<ArrayBuffer>> {
  let res = await http.fetchRaw(localPath(att.url));
  if (!res.ok && item.id) {
    const fresh = await http.request<{ url: string }>("GET", `/api/ciphers/${item.id}/attachment/${att.id}`);
    res = await http.fetchRaw(localPath(fresh.url));
  }
  if (!res.ok) throw new Error(t("items.attachments.downloadFailed"));
  return decryptAttachment(item, att, userKey, new Uint8Array(await res.arrayBuffer()));
}

/** Een bijlage versleutelen met een eigen sleutel en uploaden bij een bestaand item. */
export async function uploadAttachment(
  http: VaultHttp,
  item: ItemView,
  userKey: UserKey,
  fileName: string,
  data: Uint8Array<ArrayBuffer>,
): Promise<void> {
  const enc = await encryptAttachment(item, userKey, fileName, data);
  const res = await http.request<{ url: string }>("POST", `/api/ciphers/${item.id}/attachment/v2`, {
    fileName: enc.fileName,
    key: enc.key,
    fileSize: enc.data.length,
  });
  const form = new FormData();
  form.append("data", new Blob([enc.data]), enc.fileName);
  const up = await http.fetchRaw(localPath(res.url), { method: "POST", body: form });
  if (!up.ok) {
    const body = await up.json().catch(() => ({}));
    throw new Error((body as { message?: string }).message ?? t("items.attachments.uploadFailed"));
  }
}
