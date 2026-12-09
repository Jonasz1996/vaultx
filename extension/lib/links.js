// VaultX Invuller: een pagina bewaren in Links (backlog 211, plugin links in VaultX). Enkel de regels,
// zonder browser: wat het contextmenu bewaart, de collecties als lijst met hun pad, en tags zoals
// VaultX ze leest. De achtergrond (bg/links.js) praat met VaultX, popup/links.js toont het formulier.
(function (root) {
  "use strict";

  // Wat het contextmenu onthoudt tot het venster opent, hoogstens zo lang.
  const DRAFT_TTL_MS = 10 * 60_000;
  // Zelfde grenzen als VaultX (app/schemas/links.py).
  const MAX_NAME = 2000;
  const MAX_DESCRIPTION = 20_000;
  const MAX_TAGS = 50;
  const MAX_TAG = 100;
  // Geselecteerde tekst als beschrijving: hoogstens zoveel tekens.
  const MAX_SELECTION = 2000;

  /** Enkel http(s)-pagina's: geen chrome://, about:, file: of een pagina van een extensie. */
  function savable(url) {
    try {
      const u = new URL(String(url || ""));
      return u.protocol === "http:" || u.protocol === "https:";
    } catch {
      return false;
    }
  }

  const oneLine = (s, max) => String(s || "").replace(/\s+/g, " ").trim().slice(0, max);

  /**
   * Wat bewaard wordt na een klik in het contextmenu: bij "link" de link onder de muis (met zijn tekst
   * als titel, als de browser die geeft), anders de pagina van het tabblad (ook vanuit een iframe), met
   * de geselecteerde tekst als beschrijving. null als er niets te bewaren valt.
   */
  function draftFromMenu(kind, info, tab) {
    const i = info || {};
    if (kind === "link") {
      if (!savable(i.linkUrl)) return null;
      // Chrome geeft geen linkText; de selectie kan elders op de pagina staan, dus die niet.
      return { url: String(i.linkUrl), name: oneLine(i.linkText, MAX_NAME), description: "" };
    }
    const url = tab && savable(tab.url) ? tab.url : i.pageUrl;
    if (!savable(url)) return null;
    const title = tab && tab.url === url ? tab.title : "";
    return {
      url: String(url),
      name: oneLine(title, MAX_NAME),
      description: String(i.selectionText || "").trim().slice(0, MAX_SELECTION),
    };
  }

  /** Een onthouden draft van het contextmenu, als het nog vers is en iets bewaarbaars. */
  function freshDraft(d, now = Date.now()) {
    if (!d || typeof d.at !== "number" || now - d.at > DRAFT_TTL_MS || d.at > now + 60_000) return null;
    if (!savable(d.url)) return null;
    return {
      url: String(d.url),
      name: oneLine(d.name, MAX_NAME),
      description: String(d.description || "").slice(0, MAX_SELECTION),
    };
  }

  /** Collecties als [id, label] met hun pad ("Homelab › Proxmox"), op pad gesorteerd. */
  function collectionOptions(collections) {
    const byId = new Map();
    for (const c of collections || []) if (c && c.id) byId.set(c.id, c);
    const path = (c) => {
      const names = [];
      const seen = new Set();
      for (let x = c; x && !seen.has(x.id); x = byId.get(x.parent_id)) {
        seen.add(x.id); // een lus (kan niet in VaultX, maar toch): stoppen
        names.unshift(String(x.name || ""));
      }
      return names;
    };
    const cmp = (a, b) => {
      for (let n = 0; n < Math.min(a.length, b.length); n++) {
        const d = a[n].localeCompare(b[n], undefined, { sensitivity: "base", numeric: true });
        if (d) return d;
      }
      return a.length - b.length;
    };
    return [...byId.values()]
      .map((c) => ({ id: c.id, path: path(c) }))
      .sort((a, b) => cmp(a.path, b.path))
      .map(({ id, path: p }) => [id, p.join(" › ")]);
  }

  /** De collectie die het formulier eerst kiest: die van de bestaande link, anders de vorige keuze (als die er nog is). */
  function preselect(existing, last, collections) {
    if (existing) return existing.collection_id || "";
    return last && (collections || []).some((c) => c && c.id === last) ? last : "";
  }

  /** Tags zoals VaultX ze leest: gescheiden door komma's, zonder # vooraan, witruimte samengevoegd, elk één keer. */
  function parseTags(text) {
    const out = [];
    for (const raw of String(text || "").split(/[,\n]/)) {
      const tag = oneLine(raw, 10 * MAX_TAG).replace(/^#+/, "").trim().slice(0, MAX_TAG);
      if (tag && !out.includes(tag)) out.push(tag);
    }
    return out.slice(0, MAX_TAGS);
  }

  /** Wat naar VaultX gaat (POST of PATCH), in de grenzen van VaultX. */
  function linkBody(form) {
    const f = form || {};
    return {
      url: String(f.url || "").trim(),
      name: oneLine(f.name, MAX_NAME),
      description: String(f.description || "").slice(0, MAX_DESCRIPTION),
      collection_id: f.collectionId || null,
      tags: parseTags(f.tags),
    };
  }

  /** Tags om aan te klikken: de meest gebruikte die nog niet in het veld staan. */
  function suggestions(popular, text, max = 12) {
    const have = new Set(parseTags(text).map((x) => x.toLowerCase()));
    return (popular || []).filter((x) => typeof x === "string" && x && !have.has(x.toLowerCase())).slice(0, max);
  }

  /** Tag toevoegen aan wat in het veld staat ("a, b" + "c" = "a, b, c"). */
  function addTag(text, tag) {
    const list = parseTags(text);
    if (!list.some((x) => x.toLowerCase() === String(tag).toLowerCase())) list.push(String(tag));
    return list.join(", ");
  }

  /** "Openen in VaultX": Links met de collectie van de link (of zonder collectie). */
  function linksPage(server, collectionId) {
    const base = String(server || "").replace(/\/+$/, "");
    return `${base}/links?c=${encodeURIComponent(collectionId || "unsorted")}`;
  }

  const api = {
    DRAFT_TTL_MS,
    MAX_SELECTION,
    savable,
    draftFromMenu,
    freshDraft,
    collectionOptions,
    preselect,
    parseTags,
    linkBody,
    suggestions,
    addTag,
    linksPage,
  };
  root.VXLinks = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
