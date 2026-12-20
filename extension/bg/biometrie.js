// VaultX Invuller: ontgrendelen met vingerafdruk, Windows Hello of Touch ID (grote update 18/12,
// punt 2). Zoals de pincode, maar de sleutel komt van een passkey op dit toestel met de WebAuthn-
// uitbreiding PRF: die geeft voor dezelfde invoer (salt) altijd dezelfde 32 geheime bytes, en enkel
// na je vingerafdruk, gezicht of pincode van het toestel. De extensie rekt ze uit (HKDF-Expand, zoals
// een master key en zoals Ontgrendelen met een passkey in de webkluis) en pakt er de user key mee in.
//
// Alles blijft in deze browser: VaultX ziet de passkey niet en hoeft hem niet te kennen. De passkey
// hoort bij de domeinnaam van je VaultX (rpId; een extensie mag dat sinds Chrome 122 en Firefox 150
// voor sites waar ze toestemming voor heeft). Werkt VaultX op een IP-adres, dan bij de extensie zelf
// (enkel Chromium).
//
// - De ingepakte user key staat in storage.local: hij overleeft een herstart van de browser, zoals
//   een pincode van 6 cijfers. Wie het browserprofiel kopieert, heeft er niets aan zonder de passkey
//   (die zit in de TPM, Secure Enclave of beveiligingssleutel en vraagt telkens je biometrie).
// - Een ander master password of een nieuwe sleutel van de kluis maakt het ongeldig, zoals de pincode.
// - Het WebAuthn-venster draait in biometrie.html (een eigen venster: het popupvenster van Firefox
//   sluit als de browser om een passkey vraagt).
//
// Geladen na background.js en bg/beveiliging.js, in dezelfde globale scope.

/* global VXBw, t, ext, local, setUnlocked, sync, withKey, handlers, POPUP_ONLY, userKey, serverUrl */

const BIO_SALT_BYTES = 32;

async function bioRpId() {
  try {
    const host = new URL(await serverUrl()).hostname;
    // Geen IP-adres of naam zonder punt: dan de extensie zelf (rpId weglaten).
    if (/^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.startsWith("[") || (!host.includes(".") && host !== "localhost")) return null;
    return host;
  } catch {
    return null;
  }
}

/** Voor het popupvenster: staat het aan, en kan het nu (zelfde sleutel als bij het instellen)? */
async function bioStatus() {
  const cfg = await local.get("bio");
  if (!cfg) return { set: false, usable: false };
  const auth = await local.get("auth");
  return { set: true, usable: Boolean(auth) && cfg.forKey === auth.encUserKey, createdAt: cfg.createdAt || null };
}

/** Wat het venster nodig heeft om de passkey te maken of te gebruiken. */
async function bioOptions({ mode }) {
  const auth = await local.get("auth");
  if (!auth?.encUserKey) throw new Error(t("Meld je eerst aan"));
  if (mode === "setup") {
    if (!(await userKey())) throw new Error(t("Ontgrendel eerst de kluis"));
    const cfg = (await local.get("cfg")) || {};
    return {
      rpId: await bioRpId(),
      salt: VXBw.toB64(crypto.getRandomValues(new Uint8Array(BIO_SALT_BYTES))),
      userName: cfg.email || "VaultX",
      exclude: (await local.get("bio"))?.credentialId || null,
    };
  }
  const cfg = await local.get("bio");
  if (!cfg) throw new Error(t("Ontgrendelen met vingerafdruk staat niet aan"));
  if (cfg.forKey !== auth.encUserKey) {
    await local.remove("bio");
    throw new Error(t("Je master password of sleutel veranderde: ontgrendelen met vingerafdruk is uitgezet. Ontgrendel met je master password en stel het opnieuw in."));
  }
  return { rpId: cfg.rpId, salt: cfg.salt, credentialId: cfg.credentialId };
}

function prfKeyFrom(b64) {
  const prf = VXBw.fromB64(String(b64 || ""));
  if (prf.length !== 32) throw new Error(t("Deze passkey gaf geen sleutel (PRF). Gebruik Windows Hello, Touch ID, Google Wachtwoordmanager of een beveiligingssleutel die PRF kent."));
  return prf;
}

/** Instellen: de user key inpakken met de PRF-uitvoer van de nieuwe passkey. */
async function bioEnroll({ credentialId, rpId, salt, prf }) {
  if (typeof credentialId !== "string" || !credentialId || credentialId.length > 1400) throw new Error(t("Onbekende passkey"));
  const auth = await local.get("auth");
  if (!auth?.encUserKey) throw new Error(t("Meld je eerst aan"));
  const raw = prfKeyFrom(prf);
  return withKey(async (key) => {
    const wrap = await VXBw.stretch(raw);
    try {
      const encUserKey = await VXBw.encryptBytes(key, wrap);
      // Meteen nakijken: wat erin ging, komt er ook uit.
      const back = await VXBw.decryptBytes(encUserKey, wrap);
      const same = back.length === key.length && back.every((b, i) => b === key[i]);
      back.fill(0);
      if (!same) throw new Error(t("Controle mislukt"));
      await local.set("bio", {
        v: 1,
        credentialId,
        rpId: typeof rpId === "string" && rpId ? rpId : null,
        salt: String(salt),
        encUserKey,
        forKey: auth.encUserKey,
        createdAt: Date.now(),
      });
    } finally {
      wrap.fill(0);
      raw.fill(0);
    }
    return bioStatus();
  });
}

/** Ontgrendelen met de PRF-uitvoer uit het venster. */
async function bioUnlock({ prf }) {
  const cfg = await local.get("bio");
  const auth = await local.get("auth");
  if (!cfg || !auth?.encUserKey) throw new Error(t("Ontgrendelen met vingerafdruk staat niet aan"));
  if (cfg.forKey !== auth.encUserKey) {
    await local.remove("bio");
    throw new Error(t("Je master password of sleutel veranderde: ontgrendelen met vingerafdruk is uitgezet. Ontgrendel met je master password en stel het opnieuw in."));
  }
  const raw = prfKeyFrom(prf);
  const wrap = await VXBw.stretch(raw);
  raw.fill(0);
  let key;
  try {
    key = await VXBw.decryptBytes(cfg.encUserKey, wrap);
  } catch {
    throw new Error(t("Deze passkey hoort niet bij deze browser. Ontgrendel met je master password."));
  } finally {
    wrap.fill(0);
  }
  if (key.length !== 64) throw new Error(t("Onverwachte user key"));
  await setUnlocked(key, "biometrie");
  sync().catch(() => undefined);
  return { ok: true };
}

/** Het venster voor de passkey openen (instellen of ontgrendelen). */
async function openBioWindow({ mode }) {
  const m = mode === "setup" ? "setup" : "unlock";
  await ext.windows.create({ url: ext.runtime.getURL(`biometrie.html?mode=${m}`), type: "popup", width: 400, height: 420, focused: true });
  return { ok: true };
}

Object.assign(handlers, {
  "vx-bio-status": () => bioStatus(),
  "vx-bio-options": (m) => bioOptions(m),
  "vx-bio-enroll": (m) => bioEnroll(m),
  "vx-bio-unlock": (m) => bioUnlock(m),
  "vx-bio-remove": () => local.remove("bio").then(() => bioStatus()),
  "vx-bio-open": (m) => openBioWindow(m),
});
for (const type of ["vx-bio-status", "vx-bio-options", "vx-bio-enroll", "vx-bio-unlock", "vx-bio-remove", "vx-bio-open"]) POPUP_ONLY.add(type);
