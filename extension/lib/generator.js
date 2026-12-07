// Generator van VaultX Invuller: wachtwoorden, wachtzinnen en gebruikersnamen, zoals de
// Bitwarden-extensie. Zelfde tekensets en regels als de webkluis (frontend/src/vault/generate.ts);
// enkel crypto.getRandomValues, zonder modulo-bias. Gedeeld door het popupvenster, de achtergrond
// (sneltoets en contextmenu) en de tests in Node.
(function (root) {
  "use strict";

  // Zonder tekens die op elkaar lijken (I/l/1, O/0), zoals de webkluis van VaultX.
  const CLEAR = {
    upper: "ABCDEFGHJKLMNPQRSTUVWXYZ",
    lower: "abcdefghijkmnopqrstuvwxyz",
    digits: "23456789",
    symbols: "!@#$%^&*-_=+?",
  };
  const FULL = {
    upper: "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    lower: "abcdefghijklmnopqrstuvwxyz",
    digits: "0123456789",
    symbols: "!@#$%^&*-_=+?",
  };

  const PASSWORD_DEFAULTS = { length: 20, upper: true, lower: true, digits: true, symbols: true, minDigits: 1, minSymbols: 1, avoidAmbiguous: true };
  const PASSPHRASE_DEFAULTS = { words: 5, separator: "-", capitalize: true, number: true };
  const USERNAME_DEFAULTS = { type: "word", capitalize: false, number: true, email: "", domain: "" };
  const DEFAULTS = { kind: "password", password: PASSWORD_DEFAULTS, passphrase: PASSPHRASE_DEFAULTS, username: USERNAME_DEFAULTS };

  function words() {
    const w = root.VXWords;
    if (!w || !w.length) throw new Error("Woordenlijst niet geladen");
    return w;
  }

  /** Uniform willekeurig getal in [0, n). */
  function randomBelow(n) {
    const limit = Math.floor(0x100000000 / n) * n;
    const buf = new Uint32Array(1);
    for (;;) {
      globalThis.crypto.getRandomValues(buf);
      if (buf[0] < limit) return buf[0] % n;
    }
  }

  const clamp = (v, lo, hi, dflt) => {
    const n = Math.round(Number(v));
    return Number.isFinite(n) ? Math.max(lo, Math.min(hi, n)) : dflt;
  };

  /** Opties aanvullen en begrenzen (wat in de opslag staat, kan oud of kapot zijn). */
  function normalize(o) {
    const src = o && typeof o === "object" ? o : {};
    const p = { ...PASSWORD_DEFAULTS, ...(src.password || {}) };
    const f = { ...PASSPHRASE_DEFAULTS, ...(src.passphrase || {}) };
    const u = { ...USERNAME_DEFAULTS, ...(src.username || {}) };
    return {
      kind: ["password", "passphrase", "username"].includes(src.kind) ? src.kind : "password",
      password: {
        length: clamp(p.length, 5, 128, 20),
        upper: p.upper !== false,
        lower: p.lower !== false,
        digits: p.digits !== false,
        symbols: p.symbols !== false,
        minDigits: clamp(p.minDigits, 0, 9, 1),
        minSymbols: clamp(p.minSymbols, 0, 9, 1),
        avoidAmbiguous: p.avoidAmbiguous !== false,
      },
      passphrase: {
        words: clamp(f.words, 3, 20, 5),
        separator: String(f.separator ?? "-").slice(0, 3),
        capitalize: Boolean(f.capitalize),
        number: Boolean(f.number),
      },
      username: {
        type: ["word", "plus", "catchall"].includes(u.type) ? u.type : "word",
        capitalize: Boolean(u.capitalize),
        number: Boolean(u.number),
        email: String(u.email || "").trim().slice(0, 254),
        domain: String(u.domain || "").trim().replace(/^@/, "").slice(0, 253),
      },
    };
  }

  function shuffle(chars) {
    for (let i = chars.length - 1; i > 0; i--) {
      const j = randomBelow(i + 1);
      [chars[i], chars[j]] = [chars[j], chars[i]];
    }
    return chars;
  }

  /** Wachtwoord met minstens één teken uit elke gekozen groep (en de minima voor cijfers en symbolen). */
  function password(opts) {
    const o = normalize({ password: opts }).password;
    const sets = o.avoidAmbiguous ? CLEAR : FULL;
    const groups = ["upper", "lower", "digits", "symbols"].filter((k) => o[k]);
    if (!groups.length) groups.push("lower");
    const chars = [];
    for (const g of groups) {
      const min = g === "digits" ? Math.max(1, o.minDigits) : g === "symbols" ? Math.max(1, o.minSymbols) : 1;
      for (let i = 0; i < min; i++) chars.push(sets[g][randomBelow(sets[g].length)]);
    }
    const length = Math.max(chars.length, o.length);
    const all = groups.map((g) => sets[g]).join("");
    while (chars.length < length) chars.push(all[randomBelow(all.length)]);
    return shuffle(chars).join("");
  }

  function capitalized(w) {
    return w ? w[0].toUpperCase() + w.slice(1) : w;
  }

  /** Wachtzin uit de EFF-lijst: elk woord 12,9 bits, plus optioneel een cijfer achter één woord. */
  function passphrase(opts) {
    const o = normalize({ passphrase: opts }).passphrase;
    const list = words();
    const out = Array.from({ length: o.words }, () => list[randomBelow(list.length)]).map((w) => (o.capitalize ? capitalized(w) : w));
    if (o.number) {
      const i = randomBelow(out.length);
      out[i] += String(randomBelow(10));
    }
    return out.join(o.separator);
  }

  function randomText(n) {
    const s = "abcdefghijklmnopqrstuvwxyz0123456789";
    return Array.from({ length: n }, () => s[randomBelow(s.length)]).join("");
  }

  /**
   * Gebruikersnaam: een willekeurig woord, een e-mailadres met plus-adres (jij+abc123@domein) of
   * een catch-all-adres (abc123@jouwdomein). Geeft "" als er een e-mail of domein ontbreekt.
   */
  function username(opts) {
    const o = normalize({ username: opts }).username;
    if (o.type === "plus") {
      const at = o.email.lastIndexOf("@");
      if (at < 1) return "";
      return `${o.email.slice(0, at)}+${randomText(8)}${o.email.slice(at)}`;
    }
    if (o.type === "catchall") return o.domain && o.domain.includes(".") ? `${randomText(8)}@${o.domain}` : "";
    const list = words();
    let w = list[randomBelow(list.length)];
    if (o.capitalize) w = capitalized(w);
    if (o.number) w += String(randomBelow(10000)).padStart(4, "0");
    return w;
  }

  function generate(opts) {
    const o = normalize(opts);
    if (o.kind === "passphrase") return passphrase(o.passphrase);
    if (o.kind === "username") return username(o.username);
    return password(o.password);
  }

  /** Sterkte in bits (zoals naast de generator in de webkluis). */
  function bits(opts) {
    const o = normalize(opts);
    if (o.kind === "passphrase") {
      let b = o.passphrase.words * Math.log2(words().length);
      if (o.passphrase.number) b += Math.log2(10 * o.passphrase.words);
      return Math.floor(b);
    }
    if (o.kind === "username") return 0;
    const sets = o.password.avoidAmbiguous ? CLEAR : FULL;
    const size = ["upper", "lower", "digits", "symbols"].filter((k) => o.password[k]).reduce((n, k) => n + sets[k].length, 0) || sets.lower.length;
    return Math.floor(o.password.length * Math.log2(size));
  }

  const api = { DEFAULTS, normalize, password, passphrase, username, generate, bits, randomBelow };
  root.VXGenerator = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
