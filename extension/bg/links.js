// VaultX Invuller: een pagina bewaren in Links (backlog 211, plugin links in VaultX), zoals de
// browserextensie van Linkwarden: vanuit het contextmenu of het popupvenster, met collectie, tags en
// een beschrijving, en "staat al in Links" als het adres er al is (dan werk je die link bij).
//
// Geladen na background.js en bg/pagina.js, in dezelfde globale scope. Praat met VaultX via
// /api/vaultx/links met het token van de Invuller: geen sessie van de browser nodig, dus ook met
// enkel de lokale login. Het adres van een pagina gaat pas naar VaultX als je zelf "Bewaren in
// Links" kiest; het contextmenu onthoudt het tot dan enkel in het geheugen van de browser.

/* global VXLinks, local, session, api, ApiError, handlers, POPUP_ONLY, t, menuTitle, addMenu, openPopout,
   refreshPlugins, serverUrl */

const LINKS_API = "/api/vaultx/links";

async function linksEnabled() {
  return ((await local.get("plugins")) || []).includes("links");
}

/** De twee regels in het contextmenu (bg/pagina.js), als de plugin links aan staat in VaultX. */
async function addLinkMenus() {
  if (!(await linksEnabled())) return;
  await addMenu({ id: "vx-links-sep", parentId: "vx", type: "separator" });
  await addMenu({ id: "vx-links-page", parentId: "vx", title: menuTitle(t("Pagina bewaren in Links…")) });
  await addMenu({ id: "vx-links-link", parentId: "vx", title: menuTitle(t("Link bewaren in Links…")), contexts: ["link"] });
}

/** Klik in het contextmenu: onthouden wat te bewaren en het venster openen (eerst ontgrendelen als het moet). */
async function saveFromMenu(kind, info, tab) {
  const draft = VXLinks.draftFromMenu(kind, info, tab);
  if (!draft) return undefined;
  await session.set("linkDraft", { ...draft, at: Date.now() });
  return openPopout({ links: "1" });
}

/** Het venster vraagt wat het contextmenu onthield (één keer). */
async function linkDraft() {
  const d = VXLinks.freshDraft(await session.get("linkDraft"));
  await session.set("linkDraft", null);
  return d;
}

/** Staat dit adres al in Links? Met de collecties en tags voor het formulier en de vorige collectie. */
async function linksLookup({ url }) {
  if (!VXLinks.savable(url)) throw new ApiError(400, t("Enkel een http- of https-pagina kan in Links."));
  try {
    const res = await api("POST", `${LINKS_API}/lookup`, { url: String(url) });
    return {
      enabled: true,
      items: res.items || [],
      collections: res.collections || [],
      tags: res.tags || [],
      last: (await local.get("linksCollection")) || "",
      server: await serverUrl(),
    };
  } catch (err) {
    if (!(err instanceof ApiError) || err.status !== 404) throw err;
    // Plugin uit (of een VaultX zonder deze route): de lijst en het menu meteen bijwerken.
    refreshPlugins().catch(() => undefined);
    const off = /plugin/i.test(err.message || "");
    return {
      enabled: false,
      message: off
        ? t("Links staat uit in VaultX (Instellingen > Plugins).")
        : t("Deze versie van VaultX kan nog niet bewaren vanuit de Invuller. Werk VaultX bij."),
    };
  }
}

/** Bewaren (nieuw) of bijwerken (id); de collectie wordt de standaard voor de volgende keer. */
async function linksSave(m) {
  const body = VXLinks.linkBody(m);
  if (!VXLinks.savable(body.url)) throw new ApiError(400, t("Enkel een http- of https-pagina kan in Links."));
  const id = typeof m.id === "string" && /^[0-9a-f-]{36}$/i.test(m.id) ? m.id : null;
  const res = id ? await api("PATCH", `${LINKS_API}/${id}`, body) : await api("POST", LINKS_API, body);
  await local.set("linksCollection", body.collection_id || "");
  return res;
}

Object.assign(handlers, {
  "vx-links-draft": () => linkDraft(),
  "vx-links-lookup": (m) => linksLookup(m),
  "vx-links-save": (m) => linksSave(m),
});
for (const type of ["vx-links-draft", "vx-links-lookup", "vx-links-save"]) POPUP_ONLY.add(type);
