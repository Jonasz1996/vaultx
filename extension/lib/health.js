// Wachtwoordgezondheid in VaultX Invuller: zwak, hergebruikt en gelekt, zoals Gezondheid in de
// webkluis (frontend/src/vault/health.ts, zelfde schatting). Zwak en hergebruikt rekent de extensie
// uit de ontgrendelde kluis; welke items gelekt zijn, onthoudt VaultX na de controle in de webkluis
// (enkel ids, GET /api/vaultx/password-health/leaks). Plus het adres om het wachtwoord te wijzigen:
// /.well-known/change-password van de site (W3C, door de meeste grote sites ondersteund; anders
// stuurt de site door naar haar startpagina).
(function (root) {
  "use strict";

  const COMMON = new Set([
    "password", "wachtwoord", "welkom", "welcome", "admin", "administrator", "root", "toor", "qwerty",
    "azerty", "letmein", "iloveyou", "monkey", "dragon", "master", "changeme", "default", "secret",
    "geheim", "proxmox", "opnsense", "truenas", "ubuntu", "debian", "raspberry", "pi", "test", "guest",
    "football", "voetbal", "sunshine", "princess", "abc123", "passw0rd", "p@ssw0rd", "p@ssword",
  ]);
  const ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm", "azertyuiop", "qsdfghjklm", "wxcvbn", "1234567890", "abcdefghijklmnopqrstuvwxyz"];

  function hasRun(pw, len = 4) {
    const s = pw.toLowerCase();
    for (const row of ROWS) {
      const rev = [...row].reverse().join("");
      for (let i = 0; i + len <= row.length; i++) {
        if (s.includes(row.slice(i, i + len)) || s.includes(rev.slice(i, i + len))) return true;
      }
    }
    return false;
  }

  /** Ruwe schatting in bits, gelijk aan entropyBits in de webkluis. */
  function entropyBits(pw) {
    if (!pw) return 0;
    let pool = 0;
    if (/[a-z]/.test(pw)) pool += 26;
    if (/[A-Z]/.test(pw)) pool += 26;
    if (/[0-9]/.test(pw)) pool += 10;
    if (/[^a-zA-Z0-9]/.test(pw)) pool += 33;
    const unique = new Set(pw).size;
    const effective = Math.min(pw.length, unique + (pw.length - unique) / 2);
    let bits = effective * Math.log2(Math.max(pool, 2));
    const base = pw.toLowerCase().replace(/[^a-z]/g, "");
    if (COMMON.has(pw.toLowerCase()) || (base.length >= 4 && COMMON.has(base))) bits = Math.min(bits, 10);
    if (hasRun(pw)) bits -= 15;
    if (/(19|20)\d{2}/.test(pw)) bits -= 8;
    if (/^\d+$/.test(pw)) bits = Math.min(bits, pw.length * 3.32);
    return Math.max(0, Math.round(bits));
  }

  const isWeak = (pw) => Boolean(pw) && entropyBits(pw) < 50;

  /**
   * Problemen per login: { [id]: ["gelekt", "zwak", "hergebruikt"] } (enkel items met een probleem).
   * items: ontsleutelde logins ({ id, type, password, deletedDate }); leaked: ids van gelekte items.
   */
  function analyze(items, leaked) {
    const list = (items || []).filter((i) => i && !i.deletedDate && (i.type === undefined || i.type === 1) && i.password);
    const byPw = new Map();
    for (const i of list) byPw.set(i.password, (byPw.get(i.password) || 0) + 1);
    const leakedSet = new Set(leaked || []);
    const out = {};
    for (const i of list) {
      const p = [];
      if (leakedSet.has(i.id)) p.push("gelekt");
      if (isWeak(i.password)) p.push("zwak");
      if (byPw.get(i.password) > 1) p.push("hergebruikt");
      if (p.length) out[i.id] = p;
    }
    return out;
  }

  /**
   * Waar je het wachtwoord van een site wijzigt: https://host/.well-known/change-password, of null
   * voor iets dat geen http(s)-adres is. Een adres zonder schema geldt als https (zoals bij invullen).
   */
  function changePasswordUrl(uri) {
    let s = String(uri || "").trim();
    if (!s) return null;
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = `https://${s}`;
    try {
      const u = new URL(s);
      if (u.protocol !== "https:" && u.protocol !== "http:") return null;
      if (!u.hostname) return null;
      return `${u.origin}/.well-known/change-password`;
    } catch {
      return null;
    }
  }

  const api = { entropyBits, isWeak, analyze, changePasswordUrl };
  root.VXHealth = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
