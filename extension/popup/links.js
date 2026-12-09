// Popupvenster: een pagina bewaren in Links (backlog 211, plugin links in VaultX), vanuit het
// contextmenu of de knop op Tab, zoals de browserextensie van Linkwarden. Staat het adres er al, dan
// zegt het venster dat en werk je die link bij (of bewaar je toch een nieuwe).
(function () {
  "use strict";
  const VXP = window.VXP;
  const { h, call, icon, errorBox, showError, field, select } = VXP;
  const { t } = VXI18n;

  /** De knop op Tab: deze pagina bewaren (enkel als de plugin links aan staat in VaultX). */
  VXP.linksButton = (tab) => {
    if (!VXP.state.status?.links || !tab || !VXLinks.savable(tab.url)) return null;
    return h("button", {
      type: "button",
      class: "small-btn",
      onclick: () => VXP.go({ view: "links", draft: { url: tab.url, name: tab.title || "", description: "" } }),
    }, icon("folder", 16), " ", t("Bewaren in Links"));
  };

  VXP.views.links = async (route) => {
    const draft = route.draft || {};
    const title = t("Bewaren in Links");
    const info = await call("vx-links-lookup", { url: draft.url });
    if (!info.enabled) return { title, node: h("div", { class: "edit-view" }, h("p", { class: "warn small", role: "status" }, info.message)) };

    const items = info.items || [];
    const existing = items[0] || null;
    const server = info.server || VXP.state.server;
    const err = errorBox();
    const tagsInput = h("input", {
      name: "tags",
      type: "text",
      value: existing ? existing.tags.join(", ") : "",
      placeholder: t("bv. lezen, homelab"),
      autocomplete: "off",
    });
    const chips = h("div", { class: "tag-chips" });
    const renderChips = () => {
      const list = VXLinks.suggestions(info.tags, tagsInput.value);
      chips.replaceChildren(
        ...list.map((tag) =>
          h("button", {
            type: "button",
            class: "small-btn chip",
            "aria-label": t("Tag {tag} toevoegen", { tag }),
            onclick: () => {
              tagsInput.value = VXLinks.addTag(tagsInput.value, tag);
              renderChips();
              tagsInput.focus();
            },
          }, `#${tag}`),
        ),
      );
      chips.hidden = !list.length;
    };
    tagsInput.addEventListener("input", renderChips);
    renderChips();

    const options = [["", t("Zonder collectie")], ...VXLinks.collectionOptions(info.collections)];
    const form = h(
      "form",
      { class: "edit-view links-view" },
      route.done ? h("p", { class: "ok-line small", role: "status" }, icon("check", 16), " ", route.done) : null,
      existing
        ? h("section", { class: "card links-known", role: "region", "aria-label": t("Staat al in Links") },
            h("p", { class: "small" },
              existing.exact ? t("Deze pagina staat al in Links.") : t("Deze pagina staat al in Links, als {url}.", { url: existing.url }),
              items.length > 1 ? [" ", t("({n} keer)", { n: items.length })] : null),
            h("a", { href: VXLinks.linksPage(server, existing.collection_id), target: "_blank", rel: "noopener" }, icon("external", 14), " ", t("Openen in VaultX")))
        : null,
      h("section", { class: "card" },
        // Het adres van de pagina, ook bij Bijwerken (een link met een iets ander adres krijgt dit adres).
        field(t("Adres"), h("input", { name: "url", type: "url", required: true, value: draft.url })),
        field(t("Titel"), h("input", { name: "name", type: "text", maxlength: 2000, value: existing ? existing.name : draft.name || "", "data-autofocus": true })),
        field(t("Collectie"), select(options, VXLinks.preselect(existing, info.last, info.collections), { name: "collection" })),
        field(t("Tags"), tagsInput, t("Gescheiden door komma's")),
        chips,
        field(t("Beschrijving"), h("textarea", { name: "description", rows: 3, value: existing ? existing.description : draft.description || "" }))),
      err,
      h("div", { class: "row" },
        h("button", { type: "submit", class: "primary", value: "save" }, existing ? t("Bijwerken") : t("Bewaren in Links")),
        existing ? h("button", { type: "submit", value: "new" }, t("Als nieuwe link bewaren")) : null),
    );

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const asNew = e.submitter?.value === "new";
      const buttons = [...form.querySelectorAll("button[type=submit]")];
      for (const b of buttons) b.disabled = true;
      showError(err, null);
      const d = new FormData(form);
      try {
        const saved = await call("vx-links-save", {
          id: existing && !asNew ? existing.id : null,
          url: d.get("url"),
          name: d.get("name"),
          description: d.get("description"),
          collectionId: d.get("collection"),
          tags: d.get("tags"),
        });
        // Het formulier opnieuw, nu met "staat al in Links" en de melding (role=status) bovenaan.
        const done = existing && !asNew ? t("Bijgewerkt in Links.") : t("Bewaard in Links.");
        await VXP.show({ view: "links", draft: { url: saved.url, name: saved.name, description: saved.description }, done }, { keepStack: true });
      } catch (ex) {
        showError(err, ex);
        for (const b of buttons) b.disabled = false;
      }
    });
    return { title, node: form };
  };
})();
