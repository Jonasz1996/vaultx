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

  // De vraag in de pagina ("Opslaan in VaultX?") komt enkel kort na de login: op de volgende
  // pagina('s), of in een app zonder nieuwe pagina zodra het loginformulier weg is.
  const PROMPT_WINDOW_MS = 2 * 60_000;

  /**
   * Mag de vraag nu in de pagina komen? p: het voorstel van het tabblad. page: wat het hoofdframe
   * ziet ({ origin, login, otp }): login = een loginformulier met een wachtwoordveld, otp = een
   * veld voor een eenmalige code. opts: de instellingen ({ askInPage }).
   *
   * Geeft "show", "wait" (nog een stap, zoals de tweestapscode), "failed" (het loginformulier
   * van dezelfde site staat er weer: de login lukte niet) of "no".
   */
  function promptState(p, page, now, opts = {}) {
    if (!p || opts.askInPage === false || p.quiet) return "no";
    const age = now - Number(p.at || 0);
    if (!(age >= 0 && age <= PROMPT_WINDOW_MS)) return "no";
    if (page && page.login && page.origin === p.origin) return "failed";
    if (page && (page.login || page.otp)) return "wait";
    return "show";
  }

  /**
   * Wat de pagina te zien krijgt (nooit het wachtwoord). Op een andere site dan die van de login
   * (bv. terug in de app na Authentik) enkel de host: geen gebruikersnaam of itemnaam.
   */
  function promptView(p, pageOrigin) {
    const same = Boolean(pageOrigin) && pageOrigin === p.origin;
    return {
      id: String(p.id || p.at),
      kind: p.kind === "update" ? "update" : "add",
      host: String(p.host || ""),
      username: same ? String(p.username || "") : "",
      itemName: same ? String(p.itemName || "") : "",
    };
  }

  const api = { propose, isNever, promptState, promptView, PROMPT_WINDOW_MS };
  root.VXSave = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
