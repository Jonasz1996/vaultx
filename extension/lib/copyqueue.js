// "Alles kopiëren" (popupvenster): gebruikersnaam, wachtwoord en verificatiecode van één login na
// elkaar op het klembord, zodat je gewoon twee of drie keer plakt. De eerste staat er meteen; elke
// plak in een veld van een webpagina (het content script ziet het paste-event) zet de volgende
// klaar. Na de laatste, of na een minuut zonder plakken, maakt de achtergrond het klembord leeg.
// De code maakt de achtergrond pas als ze aan de beurt is (en opnieuw als ze verloopt terwijl ze
// klaarstaat), zodat ze nooit verlopen geplakt wordt.
//
// Een plak buiten een webpagina (een andere app, de adresbalk, een pagina van de browser) ziet de
// extensie niet: daar schuift de rij niet door, gebruik dan de knoppen per veld.
//
// Enkel de logica, zonder browser (getest in test/copyqueue.test.js); het klembord, de opslag in
// storage.session en de meldingen doet bg/kluis.js.
(function (root) {
  "use strict";

  /** Zonder plakken verloopt de rij na een minuut (elke plak begint opnieuw te tellen). */
  const IDLE_MS = 60_000;
  /** Een tweede plak vlak na de vorige (toets ingedrukt gehouden) telt niet. */
  const MIN_GAP_MS = 300;
  const KINDS = ["username", "password", "totp"];
  const MAX_LEN = 10_000;

  const str = (v) => (typeof v === "string" ? v : "");

  /** De stappen voor een login: wat er is, in de volgorde van een aanmelding. */
  function stepsFor(login) {
    const l = login || {};
    const out = [];
    if (str(l.username)) out.push({ kind: "username", value: l.username });
    if (str(l.password)) out.push({ kind: "password", value: l.password });
    if (str(l.totp)) out.push({ kind: "totp", secret: l.totp });
    return out;
  }

  /** Enkel geldige stappen (van het popupvenster): elke soort hooguit één keer, in volgorde. */
  function clean(steps) {
    if (!Array.isArray(steps)) return [];
    const out = [];
    for (const kind of KINDS) {
      const s = steps.find((x) => x && x.kind === kind);
      if (!s) continue;
      const v = str(kind === "totp" ? s.secret : s.value);
      if (!v || v.length > MAX_LEN) continue;
      out.push(kind === "totp" ? { kind, secret: v } : { kind, value: v });
    }
    return out;
  }

  /** Een nieuwe rij; null als er minder dan twee dingen te plakken zijn. */
  function start(steps, now, id) {
    const list = clean(steps);
    if (list.length < 2) return null;
    return { id: String(id || now), steps: list, at: 0, touched: now };
  }

  const current = (q) => q.steps[q.at];
  const expired = (q, now) => now - q.touched > IDLE_MS;

  /** Hoeveel tekens een plak telt (een \r die het systeem toevoegt, telt niet; content.js doet hetzelfde). */
  const pasteLength = (value) => str(value).replace(/\r/g, "").length;

  /** Wat er nu op het klembord staat: enkel de lengte wordt erbij bewaard, om een plak te herkennen. */
  const shown = (q, value) => ({ ...q, len: pasteLength(value) });

  /**
   * Na een plak van `length` tekens. Telt enkel als er net zoveel tekens geplakt werden als wat
   * klaarstond (q.len: wie intussen iets anders kopieerde en dat plakt, schuift de rij niet door) en
   * niet vlak na de vorige plak. Antwoord: { queue, step, done, counted }; queue null = voorbij.
   */
  function pasted(q, now, length) {
    if (!q || expired(q, now)) return { queue: null, step: null, done: false, counted: false };
    if (now - q.touched < MIN_GAP_MS || length !== q.len) return { queue: q, step: null, done: false, counted: false };
    const at = q.at + 1;
    if (at >= q.steps.length) return { queue: null, step: null, done: true, counted: true };
    const next = { ...q, at, touched: now };
    return { queue: next, step: current(next), done: false, counted: true };
  }

  const api = { IDLE_MS, MIN_GAP_MS, KINDS, stepsFor, clean, start, current, expired, pasteLength, shown, pasted };
  root.VXCopyQueue = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
