// Popupvenster, tabblad "Instellingen": account, beveiliging (vergrendelen, klembord), invullen,
// weergave (taal, thema, iconen), mappen, VaultX-profiel en info over de extensie.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { ext, h, call, icon, iconButton, errorBox, showError, select, confirmBox, askText, field, ago, fmtDate } = VXP;
  const { t, tn, nl } = VXI18n;

  const LOCK_AFTER = [
    [1, nl("1 minuut")],
    [5, nl("5 minuten")],
    [15, nl("15 minuten")],
    [30, nl("30 minuten")],
    [60, nl("1 uur")],
    [240, nl("4 uur")],
    [720, nl("12 uur")],
    [-2, nl("Als de computer vergrendelt")],
    [-1, nl("Als de browser sluit")],
  ];
  const CLIPBOARD = [
    [0, nl("Nooit")],
    [10, nl("10 seconden")],
    [20, nl("20 seconden")],
    [30, nl("30 seconden")],
    [60, nl("1 minuut")],
    [120, nl("2 minuten")],
    [300, nl("5 minuten")],
  ];

  async function setSettings(patch) {
    const s = await call("vx-set-settings", { settings: patch });
    VXP.settingsChanged(s);
    return s;
  }

  function card(title, ...children) {
    return h("section", { class: "card" }, h("h2", { class: "card-title" }, title), children);
  }

  // ---------------------------------------------------------------- VaultX-profiel

  async function profileBox() {
    let p;
    try {
      p = await call("vx-profile");
    } catch {
      return null;
    }
    if (!p.available) return null;
    const err = errorBox();
    const run = (opts) => async (e) => {
      e.target.disabled = true;
      showError(err, null);
      try {
        await call("vx-profile-sync", opts);
        await VXP.show({ view: "settings" });
      } catch (ex) {
        showError(err, ex);
        e.target.disabled = false;
      }
    };
    const info = p.syncedAt ? t("gesynchroniseerd {when}", { when: ago(p.syncedAt) }) : t("nog niet gesynchroniseerd");
    return card(
      t("VaultX-profiel"),
      h(
        "label",
        { class: "check small" },
        h("input", {
          type: "checkbox",
          checked: p.on,
          disabled: p.locked,
          title: p.locked ? t("Ingesteld door je beheerder") : null,
          onchange: (e) => setSettings({ profileSync: e.target.checked }).then(() => VXP.show({ view: "settings" })).catch((ex) => showError(err, ex)),
        }),
        ` ${t("Bladwijzers en instellingen syncen met VaultX")}`,
      ),
      p.on
        ? h("p", { class: "muted small" }, `${tn(p.bookmarks, "{n} bladwijzer", "{n} bladwijzers")} · ${info}${p.revision.bladwijzers ? ` · ${t("versie {n}", { n: p.revision.bladwijzers })}` : ""}`)
        : h("p", { class: "muted small" }, t("Versleuteld met je kluis: VaultX bewaart enkel een blob die alleen jouw browsers kunnen lezen.")),
      p.on && p.skipped ? h("p", { class: "muted small" }, t("{n} bladwijzer(s) kan deze browser niet tonen; ze blijven in VaultX voor je andere browsers.", { n: p.skipped })) : null,
      p.on && p.hold
        ? h("div", { class: "warn small", role: "alert" },
            t("Deze browser zou {removed} van de {total} bladwijzers in VaultX weghalen. Klopt dat?", { removed: p.hold.removed, total: p.hold.total }),
            h("div", { class: "row" },
              h("button", { type: "button", onclick: run({ confirm: true }) }, t("Toch doorvoeren")),
              h("button", { type: "button", onclick: run({ fromVaultX: true }) }, t("Terughalen uit VaultX"))))
        : null,
      p.on && p.error
        ? h("div", { class: "warn small", role: "alert" }, p.error,
            p.errorCode === "unreadable" ? h("div", { class: "row" }, h("button", { type: "button", onclick: run({ overwrite: true }) }, t("Deze browser naar VaultX schrijven"))) : null)
        : null,
      p.on
        ? h("div", { class: "row" },
            h("button", { type: "button", onclick: run({}) }, t("Profiel nu syncen")),
            h("button", { type: "button", onclick: () => VXP.go({ view: "profileVersions" }) }, t("Vorige versies")))
        : null,
      err,
    );
  }

  VXP.views.profileVersions = async () => {
    const err = errorBox();
    let list = [];
    try {
      list = await call("vx-profile-versions", { section: "bladwijzers" });
    } catch (ex) {
      showError(err, ex);
    }
    return {
      title: t("Vorige versies"),
      node: h("div", { class: "item-view" },
        h("p", { class: "small pad-x" }, t("Bewaarde versies van je bladwijzers, de nieuwste eerst. Terugzetten maakt er de nieuwste versie van, ook in je andere browsers.")),
        h("section", { class: "card" },
          list.map((v) =>
            h("div", { class: "line" },
              h("div", { class: "line-text" },
                h("div", { class: "value" }, t("Versie {n}", { n: v.revision })),
                h("div", { class: "label" }, [v.device, v.updated_at ? fmtDate(v.updated_at) : ""].filter(Boolean).join(" · "))),
              h("div", { class: "line-actions" }, h("button", {
                type: "button",
                class: "small-btn",
                onclick: async (e) => {
                  e.target.disabled = true;
                  try {
                    await call("vx-profile-restore", { section: "bladwijzers", revision: v.revision });
                    VXP.toast(t("Teruggezet"));
                    await VXP.back();
                  } catch (ex) {
                    showError(err, ex);
                    e.target.disabled = false;
                  }
                },
              }, t("Terugzetten")))))),
        err),
    };
  };

  // ---------------------------------------------------------------- mappen

  VXP.views.folders = async () => {
    const vault = await VXP.vault();
    const err = errorBox();
    const reload = async () => {
      await VXP.reloadVault();
      await VXP.show({ view: "folders" }, { keepStack: true });
    };
    const add = async () => {
      const name = await askText({ title: t("Nieuwe map"), label: t("Naam") });
      if (!name) return;
      try {
        await call("vx-folder-save", { name });
        await reload();
      } catch (ex) {
        showError(err, ex);
      }
    };
    const rows = vault.folders.map((f) => {
      const count = vault.items.filter((i) => i.folderId === f.id && !i.deleted).length;
      return h("div", { class: "line" },
        h("div", { class: "line-text" }, h("div", { class: "value" }, f.name), h("div", { class: "label" }, tn(count, "{n} item", "{n} items"))),
        h("div", { class: "line-actions" },
          iconButton("edit", t("Hernoemen"), async () => {
            const name = await askText({ title: t("Map hernoemen"), label: t("Naam"), value: f.name });
            if (!name || name === f.name) return;
            try {
              await call("vx-folder-save", { id: f.id, name });
              await reload();
            } catch (ex) {
              showError(err, ex);
            }
          }),
          iconButton("trash", t("Map verwijderen"), async () => {
            if (!(await confirmBox({ title: t("Map verwijderen?"), text: t("De items in \"{name}\" blijven, zonder map.", { name: f.name }), ok: t("Verwijderen"), danger: true }))) return;
            try {
              await call("vx-folder-delete", { id: f.id });
              await reload();
            } catch (ex) {
              showError(err, ex);
            }
          })));
    });
    return {
      title: t("Mappen"),
      actions: [iconButton("plus", t("Nieuwe map"), add)],
      node: h("div", { class: "item-view" },
        h("section", { class: "card" }, rows.length ? rows : h("p", { class: "muted small" }, t("Nog geen mappen."))),
        err),
    };
  };

  // ---------------------------------------------------------------- instellingen

  VXP.views.settings = async () => {
    const st = VXP.state;
    const status = await call("vx-status");
    st.status = status;
    const cfg = await call("vx-settings");
    st.settings = cfg;
    const err = errorBox();
    const locked = (k) => (cfg.locked || []).includes(k);

    const toggle = (key, label) =>
      h("label", { class: "check small" },
        h("input", {
          type: "checkbox",
          checked: Boolean(cfg[key]),
          disabled: locked(key),
          title: locked(key) ? t("Ingesteld door je beheerder") : null,
          onchange: (e) => setSettings({ [key]: e.target.checked }).catch((ex) => showError(err, ex)),
        }),
        ` ${label}`);
    // Keuzelijst; de labels zijn al vertaald (tr() voor tabellen met nl()).
    const tr = (list) => list.map(([v, l]) => [v, t(l)]);
    const choose = (key, label, options, number = true) => {
      const s = select(options, cfg[key], { disabled: locked(key) });
      s.addEventListener("change", () => setSettings({ [key]: number ? Number(s.value) : s.value }).catch((ex) => showError(err, ex)));
      return field(label, s);
    };

    const account = card(t("Account"),
      h("p", { class: "small" }, h("strong", {}, status.email), h("br"), h("span", { class: "muted" }, status.server)),
      h("p", { class: "small muted" }, [
        status.authentik.via === "authentik" ? t("Ontgrendeld met Authentik") : t("Ontgrendeld met je master password"),
        tn(status.count, "{n} item", "{n} items"),
        t("gesynchroniseerd {when}", { when: ago(status.syncedAt) }),
      ].join(" · ")),
      status.authentik.registered
        ? h("p", { class: "muted small" }, t("Ontgrendelen met Authentik staat aan op deze browser."))
        : status.authentik.message
          ? h("p", { class: "warn small" }, t("Ontgrendelen met Authentik: {message}", { message: status.authentik.message }))
          : null,
      h("div", { class: "row" },
        h("button", { type: "button", onclick: async (e) => {
          e.target.disabled = true;
          try {
            await call("vx-sync");
            await VXP.reloadVault();
            VXP.toast(t("Gesynchroniseerd"));
            await VXP.show({ view: "settings" });
          } catch (ex) {
            showError(err, ex);
            e.target.disabled = false;
          }
        } }, t("Nu synchroniseren")),
        h("button", { type: "button", onclick: () => call("vx-lock").then(VXP.refresh) }, t("Vergrendelen")),
        h("button", { type: "button", onclick: async () => {
          if (await confirmBox({ title: t("Afmelden?"), text: t("De extensie vergeet je kluis op deze browser. Daarna meld je opnieuw aan met je master password."), ok: t("Afmelden"), danger: true })) {
            await call("vx-logout");
            await VXP.refresh();
          }
        } }, t("Afmelden"))));

    const security = card(t("Beveiliging"),
      choose("lockAfter", t("Vergrendelen na"), tr(LOCK_AFTER)),
      choose("lockAction", t("Na de time-out"), tr([["lock", nl("Vergrendelen")], ["logout", nl("Afmelden")]]), false),
      choose("clearClipboard", t("Klembord leegmaken"), tr(CLIPBOARD)),
      h("p", { class: "muted small" }, t("Na een tijd zonder activiteit (dit venster of invullen). Ontgrendelen met Authentik opent de kluis daarna vanzelf weer, behalve als je zelf vergrendelde.")));

    const autofill = card(t("Invullen"),
      toggle("autofill", t("Automatisch invullen als het adres past")),
      toggle("autoEnter", t("Daarna zelf op Enter drukken")),
      toggle("notices", t("Meldingen in de pagina tonen (bv. inloggen lukte niet)")));

    const look = card(t("Weergave"),
      choose("language", t("Taal"), [["auto", t("Automatisch (taal van de browser)")], ["nl", "Nederlands"], ["en", "English"]], false),
      choose("theme", t("Thema"), tr([["system", nl("Systeem")], ["light", nl("Licht")], ["dark", nl("Donker")]]), false),
      toggle("showIcons", t("Website-iconen tonen (van je eigen VaultX)")),
      toggle("showCardsOnTab", t("Kaarten tonen op het tabblad Tab")),
      toggle("showIdentitiesOnTab", t("Identiteiten tonen op het tabblad Tab")));

    const vault = card(t("Kluis"),
      h("button", { type: "button", class: "nav-line", onclick: () => VXP.go({ view: "folders" }) }, icon("folder", 16), h("span", {}, t("Mappen")), icon("chevron", 14)),
      h("button", { type: "button", class: "nav-line", onclick: () => VXP.go({ view: "genHistory" }) }, icon("history", 16), h("span", {}, t("Geschiedenis van de generator")), icon("chevron", 14)),
      h("a", { class: "nav-line", href: `${status.server}/`, target: "_blank", rel: "noopener" }, icon("external", 16), h("span", {}, t("VaultX openen (importeren, rapporten, gedeelde kluizen)")), icon("chevron", 14)));

    const about = card(t("Over"),
      h("p", { class: "small" }, t("VaultX Invuller {version}", { version: status.version })),
      status.latestVersion
        ? h("p", { class: "warn small" }, t("Nieuwe versie {latest} beschikbaar (je hebt {version}).", { latest: status.latestVersion, version: status.version }), " ",
            h("a", { href: `${status.server}/browserextensies`, target: "_blank", rel: "noopener" }, t("Naar Browserextensies in VaultX")))
        : null);

    return { node: h("div", { class: "settings-view" }, account, security, autofill, look, vault, await profileBox(), about, err) };
  };
})();
