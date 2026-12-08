// VaultX Invuller: ontgrendelen met een pincode en de kluis exporteren, zoals in de
// Bitwarden-extensie (Instellingen > Beveiliging en Instellingen > Kluis exporteren).
//
// Geladen na background.js en bg/kluis.js, in dezelfde globale scope.
//
// Pincode (zoals Bitwarden): de sleutel komt uit de pincode met dezelfde sleutelafleiding als je
// master password (PBKDF2 of Argon2id, salt = je e-mail), en versleutelt de user key. Standaard
// "master password na het opnieuw starten van de browser": dan staat die versleutelde user key
// enkel in storage.session; in storage.local staat enkel de pincode, versleuteld met de user key,
// om hem na een ontgrendeling met het master password (of Authentik) weer klaar te zetten. Na 5
// foute pincodes is de pincode weg. Een ander master password of een andere sleutel wist hem ook.
// Wachtwoordsterkte-regels zijn er bewust niet (afspraak met Jonas): enkel niet leeg.

/* global VXBw, VXVault, VXExport, VXI18n, t, ext, local, session, setUnlocked, sync, withKey, vaultData,
   orgKeysFor, verifyMasterPassword, handlers, POPUP_ONLY, unlockHooks, userKey */

const PIN_TRIES = 5;

async function pinKeyFor(pin, params) {
  const mkey = await VXBw.masterKey(params, String(pin));
  try {
    return await VXBw.stretch(mkey);
  } finally {
    mkey.fill(0);
  }
}

async function removePin() {
  await local.remove("pin");
  await ext.storage.session.remove("pinUnlock");
}

/** Voor het venster: is er een pincode, en kan je er nu mee ontgrendelen? */
async function pinStatus() {
  const cfg = await local.get("pin");
  if (!cfg) return { set: false, usable: false, ephemeral: true };
  const auth = await local.get("auth");
  const fresh = Boolean(auth) && cfg.forKey === auth.encUserKey;
  const enc = cfg.ephemeral ? (await session.get("pinUnlock"))?.encUserKey : cfg.encUserKey;
  return { set: true, usable: fresh && Boolean(enc), ephemeral: cfg.ephemeral !== false };
}

async function setPin({ pin, ephemeral }) {
  const p = String(pin || "");
  if (!p) throw new Error(t("Geef een pincode"));
  const auth = await local.get("auth");
  if (!auth?.encUserKey) throw new Error(t("Meld je eerst aan"));
  return withKey(async (key) => {
    const pinKey = await pinKeyFor(p, auth.params);
    try {
      const encUserKey = await VXBw.encryptBytes(key, pinKey);
      const cfg = {
        protectedPin: await VXVault.encryptString(p, key),
        ephemeral: ephemeral !== false,
        forKey: auth.encUserKey,
        tries: 0,
      };
      if (!cfg.ephemeral) cfg.encUserKey = encUserKey;
      await local.set("pin", cfg);
      await session.set("pinUnlock", { encUserKey });
    } finally {
      pinKey.fill(0);
    }
    return pinStatus();
  });
}

async function unlockWithPin({ pin }) {
  const cfg = await local.get("pin");
  const auth = await local.get("auth");
  if (!cfg || !auth?.encUserKey) throw new Error(t("Er is geen pincode ingesteld"));
  if (cfg.forKey !== auth.encUserKey) {
    await removePin();
    throw new Error(t("Je master password of sleutel veranderde: de pincode is gewist. Ontgrendel met je master password."));
  }
  const enc = cfg.ephemeral ? (await session.get("pinUnlock"))?.encUserKey : cfg.encUserKey;
  if (!enc) throw new Error(t("Na het opnieuw starten van de browser vraagt VaultX eerst je master password."));
  const pinKey = await pinKeyFor(String(pin || ""), auth.params);
  let key;
  try {
    key = await VXBw.decryptBytes(enc, pinKey);
  } catch {
    const tries = (cfg.tries || 0) + 1;
    if (tries >= PIN_TRIES) {
      await removePin();
      throw new Error(t("Te veel foute pincodes: de pincode is gewist. Ontgrendel met je master password."));
    }
    await local.set("pin", { ...cfg, tries });
    throw new Error(VXI18n.tn(PIN_TRIES - tries, "Pincode klopt niet (nog {n} poging)", "Pincode klopt niet (nog {n} pogingen)"));
  } finally {
    pinKey.fill(0);
  }
  if (key.length !== 64) throw new Error(t("Onverwachte user key"));
  if (cfg.tries) await local.set("pin", { ...cfg, tries: 0 });
  await setUnlocked(key, "pin");
  sync().catch(() => undefined);
  return { ok: true };
}

/**
 * Na een ontgrendeling met het master password of Authentik (na een herstart van de browser):
 * de pincode weer klaarzetten in storage.session.
 */
async function rearmPin() {
  const cfg = await local.get("pin");
  if (!cfg?.ephemeral || (await session.get("pinUnlock"))) return;
  const auth = await local.get("auth");
  if (!auth || cfg.forKey !== auth.encUserKey) return;
  const key = await userKey();
  if (!key) return;
  try {
    const pin = await VXBw.decryptString(cfg.protectedPin, key);
    const pinKey = await pinKeyFor(pin, auth.params);
    try {
      await session.set("pinUnlock", { encUserKey: await VXBw.encryptBytes(key, pinKey) });
    } finally {
      pinKey.fill(0);
    }
  } finally {
    key.fill(0);
  }
}
unlockHooks.push(() => rearmPin());

// ------------------------------------------------------------------ exporteren

const EXPORT_FORMATS = new Set(["json", "csv", "encrypted"]);

/**
 * De kluis als bestand (enkel je eigen items). Vraagt altijd je master password; een export
 * "met wachtwoord" krijgt een eigen wachtwoord en wordt meteen gecontroleerd.
 */
async function exportVault({ format, password, filePassword }) {
  if (!EXPORT_FORMATS.has(format)) throw new Error(t("Onbekend formaat"));
  if (format === "encrypted" && !filePassword) throw new Error(t("Geef een wachtwoord voor het bestand"));
  await verifyMasterPassword(password);
  return withKey(async (key) => {
    const vault = await vaultData();
    const keys = await orgKeysFor(vault, key);
    const folders = [];
    for (const f of vault.folders || []) folders.push(await VXVault.decryptFolder(f, key));
    const items = [];
    for (const raw of vault.ciphers || []) {
      if (raw.organizationId || raw.deletedDate) continue;
      const item = await VXVault.decryptCipher(raw, key, keys);
      // Passkeys gaan mee zoals in een Bitwarden-export; gaat er een niet open, dan telt het item als kapot.
      if (item.type === 1) item.login.fido2 = await VXVault.decryptPasskeys(raw, key, keys, true).catch(() => ((item.broken = true), []));
      items.push(item);
    }
    const stamp = new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 13);
    const count = VXExport.exportable(items).length;
    if (format === "csv") {
      return { fileName: `vaultx-export-${stamp}.csv`, type: "text/csv", data: VXExport.toCsv(items, folders), count: count - VXExport.csvSkipped(items), skipped: VXExport.csvSkipped(items) };
    }
    const json = VXExport.toJson(items, folders);
    if (format === "json") return { fileName: `vaultx-export-${stamp}.json`, type: "application/json", data: json, count, skipped: 0 };
    const file = await VXExport.encryptJson(json, String(filePassword));
    if ((await VXExport.decryptJson(file, String(filePassword))) !== json) throw new Error(t("Controle van de export mislukt"));
    return { fileName: `vaultx-export-${stamp}-beveiligd.json`, type: "application/json", data: file, count, skipped: 0 };
  });
}

Object.assign(handlers, {
  "vx-pin-set": (m) => setPin(m),
  "vx-pin-remove": () => removePin().then(() => pinStatus()),
  "vx-pin-unlock": (m) => unlockWithPin(m),
  "vx-export": (m) => exportVault(m),
});
for (const type of ["vx-pin-set", "vx-pin-remove", "vx-pin-unlock", "vx-export"]) POPUP_ONLY.add(type);
