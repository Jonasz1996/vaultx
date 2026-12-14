// URL-regels van VaultX Invuller: wanneer mag een item op een pagina ingevuld worden?
//
// Strenger dan Bitwarden, met opzet:
//  * exact dezelfde host en poort als een URI van het item (geen andere subdomeinen, geen
//    "basisdomein"-match): login.example.com vult niet in op evil.example.com;
//  * het schema: een https-item nooit op een http-pagina; een http-item mag wel op https;
//  * een URI zonder schema geldt als https;
//  * Bitwarden-matchtypes: 5 (nooit) telt niet mee, 2 (begint met) en 3 (exact) gelden bovenop
//    de host-regel, 4 (reguliere expressie) ook, maar enkel samen met dezelfde host;
//  * equivalente domeinen (plugin domeinen, zoals Bitwarden): een andere host mag als je hem in een
//    groep met de host van het item zette, enkel voor het standaardtype (domein). Schema en poort
//    blijven gelden, en twee hosts onder hetzelfde domein uit een groep tellen niet als "andere".
//
// Gedeeld door de achtergrond (importScripts) en de tests in Node (require).
(function (root) {
  "use strict";

  const DEFAULT_PORTS = { "http:": "80", "https:": "443" };
  const MATCH = { DOMAIN: 0, HOST: 1, STARTS_WITH: 2, EXACT: 3, REGEX: 4, NEVER: 5 };

  /** URL ontleden; zonder schema geldt https. Enkel http(s). */
  function parse(raw) {
    if (typeof raw !== "string") return null;
    let s = raw.trim();
    if (!s) return null;
    if (!/^[a-z][a-z0-9+.-]*:/i.test(s)) s = "https://" + s;
    let u;
    try {
      u = new URL(s);
    } catch {
      return null;
    }
    if (u.protocol !== "http:" && u.protocol !== "https:") return null;
    if (!u.hostname) return null;
    return {
      url: u,
      scheme: u.protocol,
      host: u.hostname.toLowerCase().replace(/\.$/, ""),
      port: u.port || DEFAULT_PORTS[u.protocol],
      explicitPort: Boolean(u.port),
    };
  }

  const IPV4 = /^\d{1,3}(?:\.\d{1,3}){3}$/;

  /** IP-adres (IPv4 of IPv6, met of zonder vierkante haken)? */
  function isIp(host) {
    return IPV4.test(host) || host.includes(":");
  }

  /** Hoort deze host bij dit domein uit een groep? Een IP-adres enkel exact, een naam ook met subdomeinen. */
  function hostInEntry(host, entry) {
    const h = host.replace(/^\[|\]$/g, "");
    if (h === entry) return true;
    if (isIp(h) || isIp(entry)) return false;
    return h.endsWith("." + entry);
  }

  /**
   * Gelden twee verschillende hosts als één site? Enkel als ze bij verschillende domeinen van
   * dezelfde groep horen: login.example.com en evil.example.com vallen allebei onder example.com
   * en blijven dus verschillende sites, ook als example.com in een groep staat.
   */
  function equivalentHosts(a, b, groups) {
    if (!Array.isArray(groups)) return false;
    return groups.some((group) => {
      if (!Array.isArray(group)) return false;
      const entries = group.filter((e) => typeof e === "string" && e);
      const ofA = entries.filter((e) => hostInEntry(a, e));
      return ofA.length > 0 && entries.some((e) => hostInEntry(b, e) && ofA.some((x) => x !== e));
    });
  }

  /** Mag dit item (één URI) op deze pagina? groups = je equivalente domeinen (of niets). */
  function uriMatches(itemUri, matchType, pageUrl, groups) {
    if (matchType === MATCH.NEVER) return false;
    const item = parse(itemUri);
    const page = parse(pageUrl);
    if (!item || !page) return false;
    if (item.host !== page.host) {
      const domainType = matchType === null || matchType === undefined || matchType === MATCH.DOMAIN;
      if (!domainType || !equivalentHosts(item.host, page.host, groups)) return false;
    }
    if (item.scheme === "https:" && page.scheme !== "https:") return false;
    // Een http-item op dezelfde site over https: beide op hun standaardpoort is dezelfde site.
    const upgraded = item.scheme === "http:" && page.scheme === "https:" && !item.explicitPort && !page.explicitPort;
    if (item.port !== page.port && !upgraded) return false;
    if (matchType === MATCH.STARTS_WITH) return page.url.href.startsWith(item.url.href);
    if (matchType === MATCH.EXACT) return page.url.href === item.url.href;
    if (matchType === MATCH.REGEX) {
      try {
        return new RegExp(itemUri).test(pageUrl);
      } catch {
        return false;
      }
    }
    return true;
  }

  /** Items (ontsleuteld, met login.uris) die op deze pagina passen. */
  function matchingItems(items, pageUrl, groups) {
    return items.filter((item) =>
      (item.uris || []).some((u) => uriMatches(u.uri, typeof u.match === "number" ? u.match : null, pageUrl, groups)),
    );
  }

  /**
   * De groepen uit /api/sync (domains): je eigen equivalente domeinen en, van een Bitwarden-server,
   * de vaste groepen die je niet uitsloot. VaultX stuurt geen vaste groepen.
   */
  function domainGroups(domains) {
    if (!domains || typeof domains !== "object") return [];
    const clean = (g) => (Array.isArray(g) ? g.filter((e) => typeof e === "string" && e).map((e) => e.toLowerCase()) : []);
    const own = Array.isArray(domains.equivalentDomains) ? domains.equivalentDomains.map(clean) : [];
    const global = Array.isArray(domains.globalEquivalentDomains)
      ? domains.globalEquivalentDomains.filter((g) => g && !g.excluded).map((g) => clean(g.domains))
      : [];
    return [...own, ...global].filter((g) => g.length > 1);
  }

  /** Origin (schema://host:poort) van een URL, of null. */
  function originOf(url) {
    const p = parse(url);
    return p ? `${p.scheme}//${p.host}:${p.port}` : null;
  }

  /**
   * ESSO voor LDAP-apps: staat deze pagina op een host die VaultX als LDAP-app opgaf? Zelfde host;
   * een poort in de lijst moet kloppen, zonder poort enkel de standaardpoort.
   */
  function onLdapHost(hosts, pageUrl) {
    const page = parse(pageUrl);
    if (!page || !Array.isArray(hosts)) return false;
    return hosts.some((h) => {
      const p = typeof h === "string" && !/[/?#@]/.test(h) ? parse(`https://${h}`) : null;
      if (!p || p.host !== page.host) return false;
      return p.explicitPort ? p.port === page.port : !page.explicitPort;
    });
  }

  /**
   * SSO-beheer in VaultX: het kluisitem dat je voor deze app koos (autofill-account), of null.
   * Hosts zoals bij onLdapHost. Zo vult de extensie ook in als de URI van het item niet past
   * (bv. een NPM-item met het IP-adres terwijl je via de domeinnaam surft).
   */
  function accountFor(accounts, pageUrl) {
    if (!Array.isArray(accounts)) return null;
    const hit = accounts.find((a) => a && typeof a.cipher_id === "string" && onLdapHost(a.hosts, pageUrl));
    return hit ? hit.cipher_id : null;
  }

  /** De LDAP-outpost van Authentik met MFA verwacht "wachtwoord;code". */
  function ldapPassword(password, code) {
    return code ? `${password};${code}` : password;
  }

  /**
   * Welk item vult de extensie zelf in (zonder keuzemenu)? Eén passend item, of bij meerdere het item
   * dat je eerder op deze site koos. Nooit met "vx:invullen = nee", "opnieuw vragen" of als
   * automatisch invullen uit staat.
   */
  function autoPick(candidates, preferredId, settings) {
    if (settings && settings.autofill === false) return null;
    const ok = candidates.filter((i) => i.autofill && !i.reprompt);
    if (candidates.length === 1) return ok[0] || null;
    return (preferredId && ok.find((i) => i.id === preferredId)) || null;
  }

  /** Zelf op Enter drukken? "vx:enter" in het item wint van de instelling in de extensie. */
  function shouldSubmit(item, settings) {
    if (item.enterExplicit) return Boolean(item.submit);
    return !settings || settings.autoEnter !== false;
  }

  /** Deze computer zelf: localhost, *.localhost, 127.0.0.0/8 of ::1. */
  function loopbackHost(hostname) {
    const h = String(hostname || "").toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
    return h === "localhost" || h.endsWith(".localhost") || /^127(?:\.\d{1,3}){3}$/.test(h) || h === "::1";
  }

  /**
   * https, of http naar deze computer zelf. Invuller ronde 2 (14/12): VaultX nooit over http, want
   * dan gaan de loginhash en het token onversleuteld over het netwerk.
   */
  function secureUrl(raw) {
    let u;
    try {
      u = new URL(String(raw));
    } catch {
      return false;
    }
    return u.protocol === "https:" || (u.protocol === "http:" && loopbackHost(u.hostname));
  }

  const api = {
    parse,
    uriMatches,
    matchingItems,
    equivalentHosts,
    domainGroups,
    originOf,
    onLdapHost,
    accountFor,
    ldapPassword,
    autoPick,
    shouldSubmit,
    loopbackHost,
    secureUrl,
    MATCH,
  };
  root.VXMatch = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
