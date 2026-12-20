// Generator van VaultX Invuller: wachtwoorden, wachtzinnen en gebruikersnamen, zoals de
// Bitwarden-extensie. Zelfde tekensets en regels als de webkluis (frontend/src/vault/generate.ts);
// enkel crypto.getRandomValues, zonder modulo-bias. Gedeeld door het popupvenster, de achtergrond
// (sneltoets en contextmenu) en de tests in Node.
(function (root) {
  "use strict";
  // Messages in the extension language (lib/i18n.js); without that library (tests) in Dutch.
  const t = (s, v) => (root.VXI18n ? root.VXI18n.t(s, v) : s);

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
    if (!w || !w.length) throw new Error(t("Woordenlijst niet geladen"));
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

  // ---------------------------------------------------------------- regels van de site (backlog: generator volgt de site)
  //
  // Een veld kan zeggen wat het aanvaardt: maxlength/minlength, een pattern, en het attribuut
  // passwordrules (https://github.com/whatwg/html/issues/3518, ook door Safari en 1Password gebruikt),
  // bv. "minlength: 8; maxlength: 16; required: lower; required: upper, digit; allowed: [-_!]".
  // De generator houdt zich daaraan; jouw eigen keuzes (lengte, geen tekens die op elkaar lijken)
  // blijven gelden waar de site ze toelaat.

  const ASCII_PRINTABLE = Array.from({ length: 95 }, (_, i) => String.fromCharCode(32 + i)).join("");
  const RULE_CLASSES = {
    upper: FULL.upper,
    lower: FULL.lower,
    digit: FULL.digits,
    special: "-~!@#$%^&*_+=`|(){}[:;\"'<>,.?] /\\",
    "ascii-printable": ASCII_PRINTABLE.replace(" ", ""),
    unicode: ASCII_PRINTABLE.replace(" ", ""),
  };

  const uniq = (s) => Array.from(new Set(Array.from(s))).join("");

  /** Eén klasse-lijst "upper, [-_]" naar een tekenreeks. */
  function parseClassList(text) {
    let out = "";
    const re = /\[((?:\\.|[^\]\\])*)\]|([a-z-]+)/gi;
    let m;
    while ((m = re.exec(text))) {
      if (m[1] !== undefined) out += m[1].replace(/\\(.)/g, "$1");
      else if (RULE_CLASSES[m[2].toLowerCase()]) out += RULE_CLASSES[m[2].toLowerCase()];
    }
    return uniq(out.replace(/[\s]/g, ""));
  }

  /**
   * Het attribuut passwordrules lezen. Geeft { minLength, maxLength, required: [tekens...],
   * allowed: tekens, maxConsecutive } (velden die ontbreken: undefined). Onbekende regels negeren we.
   */
  function parsePasswordRules(text) {
    const out = { required: [] };
    let allowed = "";
    for (const part of String(text || "").split(";")) {
      const i = part.indexOf(":");
      if (i < 0) continue;
      const name = part.slice(0, i).trim().toLowerCase();
      const value = part.slice(i + 1).trim();
      if (name === "minlength" || name === "maxlength" || name === "max-consecutive") {
        const n = parseInt(value, 10);
        if (!Number.isFinite(n) || n < 1) continue;
        const key = name === "minlength" ? "minLength" : name === "maxlength" ? "maxLength" : "maxConsecutive";
        out[key] = key === "minLength" ? Math.max(out[key] || 0, n) : Math.min(out[key] || Infinity, n);
      } else if (name === "required") {
        const set = parseClassList(value);
        if (set) out.required.push(set);
      } else if (name === "allowed") {
        allowed += parseClassList(value);
      }
    }
    if (allowed) out.allowed = uniq(allowed);
    return out;
  }

  /** Regels van een veld ({ maxLength, minLength, pattern, passwordrules }) samenvoegen. */
  function fieldRules(field) {
    const f = field && typeof field === "object" ? field : {};
    const r = parsePasswordRules(f.passwordrules);
    const max = Number(f.maxLength);
    if (Number.isFinite(max) && max > 0) r.maxLength = Math.min(r.maxLength || Infinity, max);
    const min = Number(f.minLength);
    if (Number.isFinite(min) && min > 0) r.minLength = Math.max(r.minLength || 0, min);
    if (typeof f.pattern === "string" && f.pattern && f.pattern.length <= 500) {
      try {
        r.pattern = new RegExp(`^(?:${f.pattern})$`, "v");
      } catch {
        try {
          r.pattern = new RegExp(`^(?:${f.pattern})$`, "u");
        } catch {
          /* ongeldig pattern: de browser negeert het ook */
        }
      }
    }
    return r;
  }

  const hasRules = (r) => Boolean(r && (r.maxLength || r.minLength || r.required?.length || r.allowed || r.maxConsecutive || r.pattern));

  function tooManyInARow(s, max) {
    if (!max) return false;
    let run = 1;
    for (let i = 1; i < s.length; i++) {
      run = s[i] === s[i - 1] ? run + 1 : 1;
      if (run > max) return true;
    }
    return false;
  }

  /**
   * Wachtwoord met je eigen instellingen, binnen de regels van de site. Zonder regels: password().
   * Geeft { value, adjusted } (adjusted: de regels veranderden iets aan je instellingen).
   */
  function passwordForRules(opts, rules) {
    const o = normalize({ password: opts }).password;
    if (!hasRules(rules)) return { value: password(o), adjusted: false };
    const ambiguous = /[Il1O0]/g;
    const prefer = (set) => {
      if (!o.avoidAmbiguous) return set;
      const clear = set.replace(ambiguous, "");
      return clear || set;
    };
    let groups;
    let pool;
    if (rules.required?.length || rules.allowed) {
      // De site zegt welke tekens: elk verplicht setje minstens één keer, de rest uit alles wat mag.
      groups = (rules.required || []).map(prefer);
      pool = prefer(uniq((rules.required || []).join("") + (rules.allowed || "")));
    } else {
      const sets = o.avoidAmbiguous ? CLEAR : FULL;
      const keys = ["upper", "lower", "digits", "symbols"].filter((k) => o[k]);
      if (!keys.length) keys.push("lower");
      groups = keys.map((k) => sets[k]);
      pool = groups.join("");
    }
    if (!pool) pool = CLEAR.lower;
    const lo = Math.max(rules.minLength || 1, groups.length, 1);
    const hi = Math.min(rules.maxLength || 128, 128);
    let length = Math.max(lo, Math.min(hi, o.length));
    if (lo > hi) length = hi;
    const adjusted = length !== o.length || Boolean(rules.required?.length || rules.allowed);
    for (let attempt = 0; attempt < 200; attempt++) {
      const chars = groups.slice(0, length).map((g) => g[randomBelow(g.length)]);
      while (chars.length < length) chars.push(pool[randomBelow(pool.length)]);
      const value = shuffle(chars).join("");
      if (tooManyInARow(value, rules.maxConsecutive)) continue;
      if (rules.pattern && !rules.pattern.test(value)) continue;
      return { value, adjusted };
    }
    // Een pattern dat we niet halen: dan toch het wachtwoord binnen de lengte (de site meldt het zelf).
    return { value: password({ ...o, length }), adjusted: true };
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

  /**
   * Met rules (de regels van het veld, zie fieldRules) en een maximumlengte die een wachtzin of
   * te kort wachtwoord niet haalt, gebruikt de generator een wachtwoord binnen de regels.
   */
  function generate(opts, rules) {
    const o = normalize(opts);
    if (o.kind === "username") return username(o.username);
    if (o.kind === "passphrase") {
      const value = passphrase(o.passphrase);
      const fits = !hasRules(rules) || ((!rules.maxLength || value.length <= rules.maxLength) &&
        (!rules.minLength || value.length >= rules.minLength) && !rules.required?.length && !rules.allowed &&
        !tooManyInARow(value, rules.maxConsecutive) && (!rules.pattern || rules.pattern.test(value)));
      if (fits) return value;
    }
    return passwordForRules(o.password, rules).value;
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

  const api = { DEFAULTS, normalize, password, passphrase, username, generate, bits, randomBelow, parsePasswordRules, fieldRules, passwordForRules };
  root.VXGenerator = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
