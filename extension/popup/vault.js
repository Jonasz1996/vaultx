// Popupvenster, tabblad "Kluis": alle items met zoeken en filters (kluis, type, map, collectie,
// favorieten, prullenbak), zoals de Bitwarden-extensie. De lijst heeft enkel namen,
// gebruikersnamen en hosts; een item openen haalt de rest op.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { h, icon, iconButton, copy, loadItem, select, modal } = VXP;
  const { t, tn, nl } = VXI18n;

  const PAGE = 150;
  const TYPE_NAMES = { 1: nl("Login"), 2: nl("Notitie"), 3: nl("Kaart"), 4: nl("Identiteit"), 5: nl("SSH-sleutel") };
  const TYPE_FILTERS = [
    [0, nl("Alle types")],
    [1, nl("Logins")],
    [3, nl("Kaarten")],
    [4, nl("Identiteiten")],
    [2, nl("Notities")],
    [5, nl("SSH-sleutels")],
  ];
  const NO_FOLDER = "-";
  const DEFAULT_FILTER = { q: "", org: "", type: 0, folder: "", collection: "", favorites: false, trash: false, archive: false };

  VXP.TYPE_NAMES = TYPE_NAMES;

  /** Elk woord moet voorkomen in naam, gebruikersnaam, host of tweede regel (zoals de achtergrond). */
  function matches(s, query) {
    const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return true;
    const hay = [s.name, s.sub, s.username, ...(s.hosts || [])].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  }

  function filtered(items, f) {
    return items.filter((i) => {
      if (Boolean(i.deleted) !== Boolean(f.trash)) return false;
      if (!f.trash && Boolean(i.archived) !== Boolean(f.archive)) return false;
      if (f.favorites && !i.favorite) return false;
      if (f.type && i.type !== f.type) return false;
      if (f.org === "me" && i.organizationId) return false;
      if (f.org && f.org !== "me" && i.organizationId !== f.org) return false;
      if (f.collection && !(i.collectionIds || []).includes(f.collection)) return false;
      if (f.folder === NO_FOLDER && i.folderId) return false;
      if (f.folder && f.folder !== NO_FOLDER && i.folderId !== f.folder) return false;
      return matches(i, f.q);
    });
  }

  const byName = (a, b) => a.name.localeCompare(b.name, VXI18n.locale(), { sensitivity: "base" }) || a.id.localeCompare(b.id);

  async function quickCopy(id, which) {
    const item = await loadItem(id);
    if (!item) return;
    if (which === "username") copy(item.login.username, t("Gebruikersnaam"));
    else copy(item.login.password, t("Wachtwoord"));
  }

  function row(i, vault) {
    const org = i.organizationId ? vault.orgs.find((o) => o.id === i.organizationId) : null;
    return h(
      "li",
      { class: "item-row" },
      h(
        "button",
        { type: "button", class: "item-main", onclick: () => VXP.go({ view: "item", id: i.id }) },
        VXP.itemIcon(i),
        h(
          "span",
          { class: "who" },
          h("span", { class: "name" },
            i.name || t("(zonder naam)"),
            org ? h("span", { class: "badge", title: t("Gedeelde kluis: {name}", { name: org.name }) }, icon("share", 12)) : null,
            i.attachments ? h("span", { class: "badge", title: tn(i.attachments, "{n} bijlage", "{n} bijlagen") }, icon("clip", 12)) : null,
            i.broken ? h("span", { class: "badge warn-text", title: t("Niet (helemaal) te ontsleutelen") }, "!") : null),
          h("span", { class: "sub muted" }, i.sub || ""),
        ),
      ),
      i.type === 1 && !i.deleted
        ? h("span", { class: "row-actions" },
            i.username ? iconButton("user", t("Gebruikersnaam kopiëren"), () => quickCopy(i.id, "username")) : null,
            i.hasPassword ? iconButton("key", t("Wachtwoord kopiëren"), () => quickCopy(i.id, "password")) : null)
        : null,
    );
  }

  /** Nieuw item: eerst het type kiezen. */
  async function newItem(f) {
    const type = await modal((close) =>
      h("div", {},
        h("h2", {}, t("Nieuw item")),
        h("div", { class: "choices" },
          [1, 3, 4, 2, 5].map((tp) => h("button", { type: "button", onclick: () => close(tp) }, icon(VXP.TYPE_ICON[tp]), " ", t(TYPE_NAMES[tp])))),
        h("div", { class: "row end" }, h("button", { type: "button", onclick: () => close(null) }, t("Annuleren")))),
    { label: t("Nieuw item") });
    if (!type) return;
    VXP.go({
      view: "edit",
      type,
      prefill: {
        folderId: f.folder && f.folder !== NO_FOLDER ? f.folder : null,
        organizationId: f.org && f.org !== "me" ? f.org : null,
        collectionId: f.collection || null,
        favorite: f.favorites,
      },
    });
  }

  VXP.views.vault = async () => {
    const vault = await VXP.vault();
    const f = { ...DEFAULT_FILTER, ...(VXP.state.ui.vault || {}) };
    // Een map of collectie die niet meer bestaat: filter weg.
    if (f.folder && f.folder !== NO_FOLDER && !vault.folders.some((x) => x.id === f.folder)) f.folder = "";
    if (f.collection && !vault.collections.some((x) => x.id === f.collection)) f.collection = "";
    if (f.org && f.org !== "me" && !vault.orgs.some((x) => x.id === f.org)) f.org = "";
    const save = () => VXP.saveUi({ vault: { ...f } });

    const list = h("div", { class: "list", "aria-live": "polite" });
    let shown = PAGE;

    function render() {
      const all = filtered(vault.items, f).sort(byName);
      const plain = !f.q && !f.type && !f.org && !f.folder && !f.collection && !f.favorites && !f.trash && !f.archive;
      const parts = [];
      if (!all.length) {
        parts.push(h("p", { class: "muted pad" }, f.trash ? t("De prullenbak is leeg.") : f.archive ? t("Het archief is leeg.") : vault.items.length ? t("Geen items gevonden.") : t("Je kluis is nog leeg.")));
      } else if (plain) {
        const favs = all.filter((i) => i.favorite);
        if (favs.length) parts.push(h("h2", { class: "section-title" }, t("Favorieten")), h("ul", { class: "items" }, favs.map((i) => row(i, vault))));
        const rest = all.filter((i) => !i.favorite);
        if (rest.length) {
          parts.push(h("h2", { class: "section-title" }, t("Alle items")), h("ul", { class: "items" }, rest.slice(0, shown).map((i) => row(i, vault))));
          if (rest.length > shown) parts.push(more(rest.length - shown));
        }
      } else {
        parts.push(h("h2", { class: "section-title" }, f.trash ? t("Prullenbak") : f.archive ? t("Archief") : tn(all.length, "{n} resultaat", "{n} resultaten")));
        parts.push(h("ul", { class: "items" }, all.slice(0, shown).map((i) => row(i, vault))));
        if (all.length > shown) parts.push(more(all.length - shown));
      }
      if (f.trash && all.length) parts.push(h("p", { class: "muted small pad-x" }, t("Items in de prullenbak vult VaultX niet in. Zet ze terug of verwijder ze definitief in het item.")));
      if (f.archive && !f.trash && all.length) parts.push(h("p", { class: "muted small pad-x" }, t("Gearchiveerde items vult VaultX niet in. Uit het archief halen doe je in een Bitwarden-app of in de webkluis.")));
      const live = vault.items.filter((i) => !i.deleted).length;
      parts.push(h("p", { class: "muted small pad-x footer-line" }, `${tn(live, "{n} item", "{n} items")} · ${t("gesynchroniseerd {when}", { when: VXP.ago(vault.syncedAt) })}`));
      list.replaceChildren(...parts);
    }

    function more(n) {
      return h("button", { type: "button", class: "link pad-x", onclick: () => {
        shown += PAGE;
        render();
      } }, t("Meer tonen ({n})", { n }));
    }

    const search = h("input", { type: "search", class: "search", placeholder: t("Zoeken in de kluis"), "aria-label": t("Zoeken in de kluis"), value: f.q, "data-autofocus": "" });
    search.addEventListener("input", () => {
      f.q = search.value;
      shown = PAGE;
      save();
      render();
    });

    const typeSel = select(TYPE_FILTERS.map(([v, l]) => [v, t(l)]), f.type, { "aria-label": t("Type"), class: "mini" });
    typeSel.addEventListener("change", () => {
      f.type = Number(typeSel.value);
      save();
      render();
    });

    const orgSel = vault.orgs.length
      ? select([["", t("Alle kluizen")], ["me", t("Mijn kluis")], ...vault.orgs.map((o) => [o.id, o.name])], f.org, { "aria-label": t("Kluis"), class: "mini" })
      : null;
    const placeSel = h("span", {});
    function renderPlace() {
      if (f.org && f.org !== "me") {
        const cols = vault.collections.filter((c) => c.organizationId === f.org);
        const s = select([["", t("Alle collecties")], ...cols.map((c) => [c.id, c.name])], f.collection, { "aria-label": t("Collectie"), class: "mini" });
        s.addEventListener("change", () => {
          f.collection = s.value;
          save();
          render();
        });
        placeSel.replaceChildren(s);
      } else {
        const s = select([["", t("Alle mappen")], [NO_FOLDER, t("Geen map")], ...vault.folders.map((x) => [x.id, x.name])], f.folder, { "aria-label": t("Map"), class: "mini" });
        s.addEventListener("change", () => {
          f.folder = s.value;
          save();
          render();
        });
        placeSel.replaceChildren(s);
      }
    }
    if (orgSel) {
      orgSel.addEventListener("change", () => {
        f.org = orgSel.value;
        f.collection = "";
        if (f.org && f.org !== "me") f.folder = "";
        renderPlace();
        save();
        render();
      });
    }
    renderPlace();

    const toggle = (key, ic, label) => {
      const b = iconButton(ic, label, () => {
        f[key] = !f[key];
        b.classList.toggle("on", f[key]);
        b.setAttribute("aria-pressed", String(f[key]));
        save();
        render();
      }, { class: f[key] ? "on" : "", "aria-pressed": String(Boolean(f[key])) });
      return b;
    };

    render();
    return {
      node: h(
        "div",
        { class: "vault-view" },
        h("div", { class: "toolbar" },
          h("div", { class: "search-row" }, h("span", { class: "search-icon" }, icon("search", 16)), search,
            iconButton("plus", t("Nieuw item"), () => newItem(f), { class: "accent" })),
          h("div", { class: "filter-row" }, typeSel, placeSel, orgSel,
            toggle("favorites", "star", t("Enkel favorieten")),
            toggle("archive", "archive", t("Archief")),
            toggle("trash", "trash", t("Prullenbak")))),
        list,
      ),
    };
  };
})();
