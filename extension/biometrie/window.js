// VaultX Invuller: het venster voor ontgrendelen met vingerafdruk, Windows Hello of Touch ID
// (biometrie.html, bg/biometrie.js). Hier vraagt de browser om de passkey (WebAuthn met PRF); de
// 32 bytes van PRF gaan enkel naar de achtergrond van de extensie, nooit naar VaultX.
//   ?mode=setup   een passkey maken op dit toestel en de user key ermee inpakken
//   ?mode=unlock  de kluis ontgrendelen
(function () {
  "use strict";
  const { h, call, icon, errorBox, showError } = window.VXP;
  const { t } = VXI18n;
  const app = document.getElementById("app");
  const mode = new URLSearchParams(location.search).get("mode") === "setup" ? "setup" : "unlock";

  const fromB64 = (s) => Uint8Array.from(atob(String(s).replace(/-/g, "+").replace(/_/g, "/") + "===".slice((String(s).length + 3) % 4)), (c) => c.charCodeAt(0));
  const toB64 = (u8) => btoa(String.fromCharCode(...u8));
  const toB64Url = (u8) => toB64(u8).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

  function prfOf(cred) {
    const first = cred && cred.getClientExtensionResults && cred.getClientExtensionResults().prf?.results?.first;
    if (!first) return null;
    const u8 = first instanceof ArrayBuffer ? new Uint8Array(first) : new Uint8Array(first.buffer, first.byteOffset, first.byteLength);
    return u8.length ? Uint8Array.from(u8) : null;
  }

  /** Een begrijpelijke fout voor wat de browser of het toestel zegt. */
  function explain(err) {
    const name = err && err.name;
    if (name === "NotAllowedError") return new Error(t("Geannuleerd, of het toestel liet het niet toe."));
    if (name === "SecurityError") return new Error(t("De browser laat dit niet toe voor dit adres van VaultX (een IP-adres werkt enkel in Chromium)."));
    if (name === "NotSupportedError") return new Error(t("Dit toestel kan geen passkey met PRF maken."));
    return err instanceof Error ? err : new Error(String(err));
  }

  async function getPrf(opts) {
    const cred = await navigator.credentials.get({
      publicKey: {
        challenge: crypto.getRandomValues(new Uint8Array(32)),
        ...(opts.rpId ? { rpId: opts.rpId } : {}),
        allowCredentials: [{ type: "public-key", id: fromB64(opts.credentialId) }],
        userVerification: "required",
        timeout: 120000,
        extensions: { prf: { eval: { first: fromB64(opts.salt) } } },
      },
    });
    return prfOf(cred);
  }

  async function setup() {
    const opts = await call("vx-bio-options", { mode: "setup" });
    const cred = await navigator.credentials.create({
      publicKey: {
        challenge: crypto.getRandomValues(new Uint8Array(32)),
        rp: { name: "VaultX Invuller", ...(opts.rpId ? { id: opts.rpId } : {}) },
        user: { id: crypto.getRandomValues(new Uint8Array(16)), name: opts.userName, displayName: t("VaultX Invuller op deze browser") },
        pubKeyCredParams: [{ type: "public-key", alg: -7 }, { type: "public-key", alg: -257 }],
        authenticatorSelection: { userVerification: "required", residentKey: "discouraged" },
        ...(opts.exclude ? { excludeCredentials: [{ type: "public-key", id: fromB64(opts.exclude) }] } : {}),
        timeout: 120000,
        extensions: { prf: { eval: { first: fromB64(opts.salt) } } },
      },
    });
    const credentialId = toB64Url(new Uint8Array(cred.rawId));
    if (cred.getClientExtensionResults().prf?.enabled === false) throw new Error(t("Dit toestel kan geen passkey met PRF maken."));
    // Niet elke passkey geeft PRF al bij het maken: dan een tweede keer aanraken.
    let prf = prfOf(cred);
    if (!prf) prf = await getPrf({ rpId: opts.rpId, credentialId, salt: opts.salt });
    if (!prf) throw new Error(t("Deze passkey gaf geen sleutel (PRF). Gebruik Windows Hello, Touch ID, Google Wachtwoordmanager of een beveiligingssleutel die PRF kent."));
    try {
      await call("vx-bio-enroll", { credentialId, rpId: opts.rpId, salt: opts.salt, prf: toB64(prf) });
    } finally {
      prf.fill(0);
    }
  }

  async function unlock() {
    const opts = await call("vx-bio-options", { mode: "unlock" });
    const prf = await getPrf(opts);
    if (!prf) throw new Error(t("Deze passkey gaf geen sleutel (PRF). Gebruik Windows Hello, Touch ID, Google Wachtwoordmanager of een beveiligingssleutel die PRF kent."));
    try {
      await call("vx-bio-unlock", { prf: toB64(prf) });
    } finally {
      prf.fill(0);
    }
  }

  function render() {
    const err = errorBox();
    const go = h("button", { type: "button", class: "primary wide" }, icon("key", 16), mode === "setup" ? t("Instellen") : t("Ontgrendelen"));
    const done = h("p", { class: "small", hidden: true });
    go.addEventListener("click", async () => {
      go.disabled = true;
      showError(err, null);
      try {
        await (mode === "setup" ? setup() : unlock());
        done.textContent = mode === "setup" ? t("Ontgrendelen met vingerafdruk staat aan op deze browser.") : t("Kluis ontgrendeld.");
        done.hidden = false;
        setTimeout(() => window.close(), 900);
      } catch (ex) {
        showError(err, explain(ex));
        go.disabled = false;
      }
    });
    app.replaceChildren(
      h("div", { class: "shell" },
        h("header", { class: "top" }, h("img", { src: "icons/icon-48.png", alt: "", width: 22, height: 22 }),
          h("h1", {}, mode === "setup" ? t("Ontgrendelen met vingerafdruk instellen") : t("Ontgrendelen met vingerafdruk"))),
        h("main", { class: "content pad" },
          h("p", {}, mode === "setup"
            ? t("Je browser vraagt zo om een passkey op dit toestel: Windows Hello, Touch ID, je telefoon of een beveiligingssleutel. Daarmee opent de kluis voortaan, ook na het opnieuw starten van de browser.")
            : t("Bevestig met je vingerafdruk, gezicht of de pincode van je toestel.")),
          err,
          done,
          go,
          h("div", { class: "row" }, h("button", { type: "button", onclick: () => window.close() }, t("Annuleren"))),
          h("p", { class: "muted small" }, t("De sleutel blijft op dit toestel. VaultX ziet hem nooit; je master password blijft altijd werken.")))),
    );
    go.focus();
  }

  (async () => {
    try {
      const s = await call("vx-settings");
      VXI18n.setLang(VXI18n.detect(s?.language));
      document.documentElement.lang = VXI18n.getLang();
      document.documentElement.dataset.theme = s?.theme || "system";
    } catch {
      /* standaardtaal */
    }
    render();
  })();
})();
