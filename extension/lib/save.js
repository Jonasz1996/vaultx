// VaultX Invuller: na een login die je zelf typte, voorstellen om ze op te slaan of het wachtwoord
// van een item bij te werken (zoals "Wil je dit wachtwoord bewaren?" in de Bitwarden-extensie).
// Enkel de beslissing; de achtergrond (bg/pagina.js) zoekt de items en bewaart het voorstel.
(function (root) {
  "use strict";

  const norm = (s) => String(s || "").trim().toLowerCase();

  /**
   * candidates: ontsleutelde login-items die op de pagina passen ({ id, username, password,
   * editable }). sub: wat er verstuurd werd ({ username, password, newPassword }); newPassword bij
   * een formulier om te registreren of het wachtwoord te wijzigen. opts: { askAdd, askUpdate }.
   *
   * Geeft null (niets te doen), { kind: "add" } of { kind: "update", itemId }.
   */
  function propose(candidates, sub, opts = {}) {
    const askAdd = opts.askAdd !== false;
    const askUpdate = opts.askUpdate !== false;
    const list = Array.isArray(candidates) ? candidates : [];
    const user = norm(sub && sub.username);
    const current = String((sub && sub.password) || "");
    const next = String((sub && sub.newPassword) || "");
    if (!current && !next) return null;
    const sameUser = (i) => Boolean(user) && norm(i.username) === user;
    const update = (item) => {
      if (!item || !askUpdate || item.editable === false) return null;
      return { kind: "update", itemId: item.id };
    };
    const add = () => (askAdd ? { kind: "add" } : null);

    if (next) {
      // Registreren of het wachtwoord wijzigen: het item met het oude wachtwoord (of die
      // gebruikersnaam) krijgt het nieuwe.
      let target = null;
      if (current) target = list.find((i) => i.password === current && (!user || sameUser(i))) || null;
      if (!target && user) target = list.find(sameUser) || null;
      if (!target && !user && list.length === 1) target = list[0];
      if (target) return target.password === next ? null : update(target);
      return add();
    }

    // Gewone login.
    if (list.some((i) => i.password === current && (!user || sameUser(i) || !norm(i.username)))) return null;
    if (user) {
      const mine = list.filter(sameUser);
      if (mine.length) return mine.length === 1 ? update(mine[0]) : null;
      return add();
    }
    // Geen gebruikersnaam (enkel een wachtwoordveld): één item op deze site bijwerken, bij
    // meerdere niet raden.
    if (list.length === 1) return update(list[0]);
    if (list.length > 1) return null;
    return add();
  }

  /** Staat deze host (of een hoger domein) op de lijst "nooit voor deze site"? */
  function isNever(list, hostname) {
    const h = norm(hostname);
    if (!h || !Array.isArray(list)) return false;
    return list.some((d) => {
      const x = norm(d);
      return x && (h === x || h.endsWith(`.${x}`));
    });
  }

  const api = { propose, isNever };
  root.VXSave = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
