// Popupvenster, tabblad "Tab": logins voor de pagina die open staat (invullen, kopiëren), en
// kaarten en identiteiten (Instellingen > Weergave), zoals de Bitwarden-extensie.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { h, call, icon, iconButton, copy, loadItem, askMasterPassword } = VXP;
  const { t } = VXI18n;

  /** Invullen op het tabblad (met master password als het item dat vraagt), dan sluiten. */
  async function fillItem(tab, itemId) {
    let r = await call("vx-fill-tab", { tabId: tab.id, itemId });
    if (r?.needPassword) {
      r = await askMasterPassword({ onPassword: (password) => call("vx-fill-tab", { tabId: tab.id, itemId, password }) });
      if (!r) return;
    }
    if (!document.documentElement.classList.contains("popout")) window.close();
  }

  async function copyField(id, which) {
    const item = await loadItem(id);
    if (!item) return;
    if (which === "username") return copy(item.login.username, t("Gebruikersnaam"));
    if (which === "password") return copy(item.login.password, t("Wachtwoord"));
    const code = await VXTotp.totpCode(item.login.totp);
    if (code) return copy(code.code, t("Verificatiecode"));
    return undefined;
  }

  function hostOf(url) {
    try {
      const u = new URL(url || "");
      return /^https?:$/.test(u.protocol) ? u : null;
    } catch {
      return null;
    }
  }

  function section(title, ...children) {
    return h("section", { class: "section" }, h("h2", { class: "section-title" }, title), children);
  }

  VXP.views.tab = async () => {
    const st = VXP.state;
    const status = st.status || {};
    const tab = await VXP.activeTab();
    const page = hostOf(tab?.url);
    let logins = [];
    try {
      logins = tab && page ? await call("vx-tab-items", { tabId: tab.id }) : [];
    } catch {
      logins = [];
    }
    const vault = await VXP.vault();
    const live = vault.items.filter((i) => !i.deleted);
    const nodes = [];

    if (status.latestVersion) {
      nodes.push(
        h("p", { class: "warn small" }, t("Nieuwe versie {latest} beschikbaar (je hebt {version}).", { latest: status.latestVersion, version: status.version }), " ",
          h("a", { href: `${status.server}/browserextensies`, target: "_blank", rel: "noopener" }, t("Naar Browserextensies in VaultX"))),
      );
    }

    const loginRows = logins.map((i) =>
      h(
        "li",
        { class: "item-row" },
        h("button", { type: "button", class: "item-main", onclick: () => VXP.go({ view: "item", id: i.id }) },
          VXP.itemIcon({ type: 1, icon: page ? page.hostname : null }),
          h("span", { class: "who" },
            h("span", { class: "name" }, i.name),
            h("span", { class: "sub muted" }, [i.username || "", i.preferred ? t("standaard op deze site") : ""].filter(Boolean).join(" · ")))),
        h("span", { class: "row-actions" },
          i.username ? iconButton("user", t("Gebruikersnaam kopiëren"), () => copyField(i.id, "username")) : null,
          iconButton("key", t("Wachtwoord kopiëren"), () => copyField(i.id, "password")),
          i.hasTotp ? iconButton("clock", t("Verificatiecode kopiëren"), () => copyField(i.id, "totp")) : null,
          h("button", { type: "button", class: "small-btn", onclick: () => fillItem(tab, i.id), title: i.reprompt ? t("Dit item vraagt het master password opnieuw") : null }, t("Invullen"))),
      ),
    );
    nodes.push(
      section(
        page ? t("Logins voor {host}", { host: page.host }) : t("Logins voor deze pagina"),
        loginRows.length
          ? h("ul", { class: "items" }, loginRows)
          : h("p", { class: "muted small pad-x" }, page ? t("Geen login voor deze pagina (exact dezelfde host en poort als een adres in het item).") : t("Op deze pagina vult VaultX niets in.")),
        logins.some((i) => i.preferred)
          ? h("button", { type: "button", class: "link small pad-x", onclick: () => call("vx-forget-site", { tabId: tab.id }).then(() => VXP.show({ view: "tab" })) }, t("Keuze voor deze site vergeten"))
          : null,
        page
          ? h("div", { class: "pad-x" }, h("button", {
              type: "button",
              class: "small-btn",
              onclick: () => VXP.go({ view: "edit", type: 1, prefill: { name: page.hostname, uri: page.origin } }),
            }, icon("plus", 16), " ", t("Login toevoegen voor deze site")))
          : null,
      ),
    );

    const other = (type, title) => {
      const list = live.filter((i) => i.type === type);
      if (!list.length) return null;
      return section(
        title,
        h("ul", { class: "items" },
          list.map((i) =>
            h("li", { class: "item-row" },
              h("button", { type: "button", class: "item-main", onclick: () => VXP.go({ view: "item", id: i.id }) },
                VXP.itemIcon(i),
                h("span", { class: "who" }, h("span", { class: "name" }, i.name), h("span", { class: "sub muted" }, i.sub || ""))),
              VXP.fillForm ? h("span", { class: "row-actions" }, h("button", { type: "button", class: "small-btn", onclick: () => VXP.fillForm(tab, i.id) }, t("Invullen"))) : null),
          )),
      );
    };
    if (st.settings?.showCardsOnTab) nodes.push(other(3, t("Kaarten")));
    if (st.settings?.showIdentitiesOnTab) nodes.push(other(4, t("Identiteiten")));
    return { node: h("div", { class: "tab-view" }, nodes) };
  };

  // In een eigen venster volgt "Tab" het tabblad dat je in de browser kiest of laadt.
  if (new URLSearchParams(location.search).has("popout") && VXP.ext.tabs.onActivated) {
    let timer = null;
    const again = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (VXP.state.route && VXP.state.route.view === "tab") VXP.show({ view: "tab" });
      }, 200);
    };
    VXP.ext.tabs.onActivated.addListener(again);
    VXP.ext.tabs.onUpdated.addListener((id, change) => {
      if (change.url || change.status === "complete") again();
    });
  }
})();
