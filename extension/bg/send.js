// VaultX Invuller: Send (tekst of bestand delen met een link), zoals in de Bitwarden-extensie.
//
// Geladen na background.js en bg/kluis.js, in dezelfde globale scope. Een Send gaat versleuteld
// naar VaultX: de sleutel zit enkel in het #-deel van de link (16 willekeurige bytes, HKDF),
// VaultX ziet die nooit. Een wachtwoord op de Send gaat als PBKDF2-bewijs mee (lib/vault.js).
// Zonder plugin "sends" in VaultX geeft /api/sends 404: dan toont het venster dat Send uit staat.

/* global VXBw, VXVault, t, local, api, ApiError, accessToken, serverUrl, handlers, POPUP_ONLY, withKey,
   onServer, ATTACHMENT_MAX_MB, VXI18n */

const SEND_MAX_DAYS = 31;

async function sendOrigin() {
  return new URL(await serverUrl()).origin;
}

/** De Sends ophalen bij VaultX (valt VaultX weg: de laatste sync). */
async function fetchSends() {
  try {
    const res = await api("GET", "/api/sends");
    const list = res?.data || [];
    await local.set("sends", list);
    return { list, enabled: true, offline: false };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      await local.set("sends", []);
      return { list: [], enabled: false, offline: false };
    }
    if (err instanceof ApiError && err.status === 423) throw err;
    return { list: (await local.get("sends")) || [], enabled: true, offline: true };
  }
}

async function sendList() {
  const { list, enabled, offline } = await fetchSends();
  return withKey(async (key) => {
    const origin = await sendOrigin();
    const sends = [];
    for (const raw of list) {
      try {
        sends.push(await VXVault.decryptSend(raw, key, origin));
      } catch {
        /* een Send met een kapotte sleutel: overslaan */
      }
    }
    sends.sort((a, b) => a.name.localeCompare(b.name, VXI18n.locale(), { sensitivity: "base" }));
    return { sends, enabled, offline };
  });
}

async function storeSend(raw) {
  const list = ((await local.get("sends")) || []).filter((s) => s.id !== raw.id);
  list.push(raw);
  await local.set("sends", list);
}

/** Datum uit het venster (ISO of leeg), gecontroleerd zoals VaultX het doet. */
function sendDate(v, label) {
  if (v == null || v === "") return null;
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) throw new Error(t("Ongeldige datum: {label}", { label }));
  return d.toISOString();
}

function cleanSend(v, existing) {
  const s = (x) => (typeof x === "string" ? x : "");
  const out = {
    type: existing ? existing.type : v?.type === 1 ? 1 : 0,
    name: s(v?.name).trim(),
    notes: s(v?.notes),
    text: s(v?.text),
    hidden: Boolean(v?.hidden),
    password: s(v?.password),
    maxAccessCount: Number.isInteger(v?.maxAccessCount) && v.maxAccessCount > 0 ? v.maxAccessCount : null,
    deletionDate: sendDate(v?.deletionDate, t("Verwijderdatum")),
    expirationDate: sendDate(v?.expirationDate, t("Vervaldatum")),
    disabled: Boolean(v?.disabled),
    hideEmail: Boolean(v?.hideEmail),
  };
  if (!out.name) throw new Error(t("Geef de Send een naam"));
  const now = Date.now();
  if (!out.deletionDate || new Date(out.deletionDate).getTime() <= now) throw new Error(t("Kies een verwijderdatum in de toekomst"));
  if (new Date(out.deletionDate).getTime() > now + (SEND_MAX_DAYS * 24 * 60 + 5) * 60_000) {
    throw new Error(t("Een Send blijft hoogstens {days} dagen bewaard", { days: SEND_MAX_DAYS }));
  }
  if (out.expirationDate && out.expirationDate > out.deletionDate) throw new Error(t("De vervaldatum moet vóór de verwijderdatum liggen"));
  return out;
}

/**
 * Nieuwe Send of een bestaande wijzigen. Een bestand (enkel bij een nieuwe Send) komt als
 * base64 uit het venster en gaat versleuteld met de Send-sleutel naar VaultX.
 */
async function saveSend({ send, file }) {
  return withKey(async (key) => {
    const list = (await local.get("sends")) || [];
    const existing = send?.id ? list.find((x) => x.id === send.id) : null;
    if (send?.id && !existing) throw new ApiError(404, t("Send niet gevonden"));
    const view = cleanSend(send, existing);
    const origin = await sendOrigin();
    if (existing) {
      const old = await VXVault.decryptSend(existing, key, origin);
      const { body } = await VXVault.encryptSend({ ...view, fileName: old.fileName }, key, existing);
      const res = await api("PUT", `/api/sends/${existing.id}`, body);
      await storeSend(res);
      return { id: res.id, link: (await VXVault.decryptSend(res, key, origin)).link };
    }
    if (view.type === 0) {
      const { body } = await VXVault.encryptSend(view, key, null);
      const res = await api("POST", "/api/sends", body);
      await storeSend(res);
      return { id: res.id, link: (await VXVault.decryptSend(res, key, origin)).link };
    }
    const bytes = VXBw.fromB64(String(file?.data || ""));
    if (!bytes.length) throw new Error(t("Kies een bestand"));
    if (bytes.length > ATTACHMENT_MAX_MB * 1024 * 1024) throw new Error(t("Bestanden mogen maximaal {mb} MB zijn", { mb: ATTACHMENT_MAX_MB }));
    const { body, key: sendKey } = await VXVault.encryptSend({ ...view, fileName: String(file?.fileName || t("bestand")) }, key, null);
    try {
      const blob = await VXVault.encryptFile(bytes, sendKey);
      const res = await api("POST", "/api/sends/file/v2", { ...body, fileLength: blob.length });
      const form = new FormData();
      form.append("data", new Blob([blob]), body.file.fileName);
      const up = await fetch(await onServer(res.url), {
        method: "POST",
        credentials: "omit",
        headers: { Authorization: `Bearer ${await accessToken()}`, Accept: "application/json" },
        body: form,
      });
      if (!up.ok) {
        // Half aangemaakt: weer weg, zoals de Bitwarden-apps doen.
        await api("DELETE", `/api/sends/${res.sendResponse.id}`).catch(() => undefined);
        const err = await up.json().catch(() => ({}));
        throw new ApiError(up.status, err?.message || err?.ErrorModel?.Message || t("Uploaden mislukt ({status})", { status: up.status }));
      }
      await storeSend(res.sendResponse);
      return { id: res.sendResponse.id, link: (await VXVault.decryptSend(res.sendResponse, key, origin)).link };
    } finally {
      sendKey.fill(0);
    }
  });
}

async function deleteSend({ id }) {
  await api("DELETE", `/api/sends/${id}`);
  await local.set("sends", ((await local.get("sends")) || []).filter((s) => s.id !== id));
  return { ok: true };
}

async function removeSendPassword({ id }) {
  const res = await api("PUT", `/api/sends/${id}/remove-password`);
  if (res?.id) await storeSend(res);
  return { ok: true };
}

Object.assign(handlers, {
  "vx-sends": () => sendList(),
  "vx-send-save": (m) => saveSend(m),
  "vx-send-delete": (m) => deleteSend(m),
  "vx-send-remove-password": (m) => removeSendPassword(m),
});
for (const type of ["vx-sends", "vx-send-save", "vx-send-delete", "vx-send-remove-password"]) POPUP_ONLY.add(type);
