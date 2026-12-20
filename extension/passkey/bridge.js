// VaultX Invuller: brug tussen passkey/page.js (in de pagina) en de achtergrond (bg/passkey.js).
// Geïsoleerde wereld, hoofdframe, vanaf het begin van de pagina (zodat een vraag bij het laden
// niet verloren gaat). Geeft enkel door: de achtergrond controleert alles zelf. Lukt het
// doorgeven niet (extensie bijgewerkt, achtergrond weg), dan antwoordt de browser zelf.
(() => {
  "use strict";
  if (window.top !== window || !window.isSecureContext) return;
  const ext = globalThis.browser ?? globalThis.chrome;
  const origin = location.origin;
  if (!ext?.runtime?.sendMessage || !origin || origin === "null") return;

  const reply = (id, answer) => window.postMessage(JSON.stringify({ "vaultx-passkey-ext": true, id, answer }), origin);

  window.addEventListener("message", (e) => {
    if (e.source !== window || typeof e.data !== "string" || !e.data.startsWith('{"vaultx-passkey":')) return;
    let m;
    try {
      m = JSON.parse(e.data);
    } catch {
      return;
    }
    if (typeof m.id !== "string" || m.id.length > 64) return;
    if (m["vaultx-passkey"] === "get" || m["vaultx-passkey"] === "create") {
      const type = m["vaultx-passkey"] === "get" ? "vx-passkey-get" : "vx-passkey-create";
      const errors = ["NotAllowedError", "AbortError", "InvalidStateError"];
      Promise.resolve()
        .then(() => ext.runtime.sendMessage({ type, id: m.id, request: m.request }))
        .then(
          (answer) => reply(m.id, answer && (answer.credential || errors.includes(answer.error)) ? answer : { fallback: true }),
          () => reply(m.id, { fallback: true }),
        );
    } else if (m["vaultx-passkey"] === "abort") {
      Promise.resolve()
        .then(() => ext.runtime.sendMessage({ type: "vx-passkey-abort", id: m.id }))
        .catch(() => undefined);
    }
  });
})();
