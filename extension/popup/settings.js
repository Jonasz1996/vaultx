// Popupvenster, tabblad "Instellingen": account, beveiliging (vergrendelen, pincode, klembord),
// invullen (opslaan, contextmenu, sites zonder vraag), weergave (taal, thema, iconen, badge),
// mappen, exporteren, sneltoetsen, VaultX-profiel en info over de extensie.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { ext, h, call, icon, iconButton, errorBox, showError, select, confirmBox, askText, field, ago, fmtDate, modal } = VXP;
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
    // Bladwijzers zijn een optionele toestemming. Vragen in de klik zelf, vóór elke await: Firefox
    // aanvaardt de vraag enkel rechtstreeks vanuit een handeling van de gebruiker.
    const askBookmarks = () => ext.permissions.request({ permissions: ["bookmarks"] }).catch(() => false);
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
          onchange: (e) => {
            const on = e.target.checked;
            (on && !p.bookmarksAllowed ? askBookmarks() : Promise.resolve(true))
              .then(() => setSettings({ profileSync: on }))
              .then(() => VXP.show({ view: "settings" }))
              .catch((ex) => showError(err, ex));
          },
        }),
        ` ${t("Bladwijzers en instellingen syncen met VaultX")}`,
      ),
      p.on && !p.bookmarksAllowed
        ? h("div", { class: "muted small" },
            t("Zonder toestemming voor je bladwijzers synct VaultX enkel de instellingen van de extensie."), " ",
            h("button", { type: "button", onclick: () => {
              askBookmarks()
                .then((ok) => (ok ? call("vx-profile-sync", {}) : null))
                .then(() => VXP.show({ view: "settings" }))
                .catch((ex) => showError(err, ex));
            } }, t("Bladwijzers ook syncen")))
        : null,
      p.on
        ? h("p", { class: "muted small" }, `${p.bookmarksAllowed ? `${tn(p.bookmarks, "{n} bladwijzer", "{n} bladwijzers")} · ` : ""}${info}${p.revision.bladwijzers ? ` · ${t("versie {n}", { n: p.revision.bladwijzers })}` : ""}`)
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

  // ---------------------------------------------------------------- bladwijzerbalk in Links

  /** Plugin links-bladwijzerbalk: de balk van deze browser = een collectie in Links (bg/bar.js). */
  async function barBox() {
    let b;
    try {
      b = await call("vx-bar");
    } catch {
      return null;
    }
    if (!b.available || (!b.pluginOn && !b.on)) return null;
    const err = errorBox();
    const run = (opts) => async (e) => {
      e.target.disabled = true;
      showError(err, null);
      try {
        await call("vx-bar-sync", opts);
        await VXP.show({ view: "settings" });
      } catch (ex) {
        showError(err, ex);
        e.target.disabled = false;
      }
    };
    const info = b.syncedAt ? t("gesynchroniseerd {when}", { when: ago(b.syncedAt) }) : t("nog niet gesynchroniseerd");
    return card(
      t("Bladwijzerbalk in Links"),
      h(
        "label",
        { class: "check small" },
        h("input", {
          type: "checkbox",
          checked: b.on,
          disabled: b.locked,
          title: b.locked ? t("Ingesteld door je beheerder") : null,
          onchange: (e) => {
            const on = e.target.checked;
            // Vragen in de klik zelf, vóór elke await (Firefox).
            (on && !b.bookmarksAllowed ? ext.permissions.request({ permissions: ["bookmarks"] }).catch(() => false) : Promise.resolve(true))
              .then((ok) => (ok ? setSettings({ barSync: on }) : null))
              .then(() => VXP.show({ view: "settings" }))
              .catch((ex) => showError(err, ex));
          },
        }),
        ` ${t("Bladwijzerbalk syncen met een collectie in Links")}`,
      ),
      b.on
        ? h("p", { class: "muted small" }, `${tn(b.bookmarks, "{n} bladwijzer", "{n} bladwijzers")}${b.name ? ` · ${t("collectie {name}", { name: b.name })}` : ""} · ${info}`)
        : h("p", { class: "muted small" }, t("Je balk staat dan ook in Links: bewerken kan op beide plaatsen. Niet end-to-end versleuteld, zoals de rest van Links.")),
      b.on && b.localOnly ? h("p", { class: "muted small" }, t("{n} onderdeel/onderdelen (bookmarklets, scheidingslijnen) blijven enkel in deze browser.", { n: b.localOnly })) : null,
      b.on && b.hold
        ? h("div", { class: "warn small", role: "alert" },
            t("Deze browser zou {removed} van de {total} bladwijzers in Links weghalen. Klopt dat?", { removed: b.hold.removed, total: b.hold.total }),
            h("div", { class: "row" },
              h("button", { type: "button", onclick: run({ confirm: true }) }, t("Toch doorvoeren")),
              h("button", { type: "button", onclick: run({ fromVaultX: true }) }, t("Terughalen uit Links"))))
        : null,
      b.on && b.error ? h("div", { class: "warn small", role: "alert" }, b.error) : null,
      b.on ? h("div", { class: "row" }, h("button", { type: "button", onclick: run({}) }, t("Balk nu syncen"))) : null,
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


  // ---------------------------------------------------------------- pincode

  /** Pincode instellen: dialoog met de pincode en "master password na herstart". */
  function askPin() {
    return modal(
      (close) => {
        const err = errorBox();
        const pin = h("input", { type: "password", inputmode: "numeric", autocomplete: "off", required: true, "aria-label": t("Pincode") });
        const restart = h("input", { type: "checkbox", checked: true });
        const btn = h("button", { type: "submit", class: "primary" }, t("Instellen"));
        const form = h("form", {},
          h("h2", {}, t("Ontgrendelen met pincode")),
          h("p", { class: "small muted" }, t("Ontgrendel deze browser met een pincode in plaats van je master password. Na 5 foute pincodes is de pincode weg.")),
          h("label", {}, h("span", {}, t("Pincode")), pin),
          h("label", { class: "check small" }, restart, ` ${t("Master password vragen na het opnieuw starten van de browser")}`),
          h("p", { class: "small muted" }, t("Zonder dit vinkje overleeft de pincode een herstart van de browser. De versleutelde sleutel staat dan op schijf, dus dan heeft de pincode minstens 6 cijfers.")),
          err,
          h("div", { class: "row end" }, h("button", { type: "button", onclick: () => close(null) }, t("Annuleren")), btn));
        form.addEventListener("submit", async (e) => {
          e.preventDefault();
          // Zelfde regel als de achtergrond (bg/beveiliging.js), hier al zonder te wachten op Argon2id.
          if (!restart.checked && !/^\d{6,}$/.test(pin.value)) {
            showError(err, new Error(t("Een pincode die een herstart overleeft, heeft minstens 6 cijfers (enkel cijfers).")));
            pin.focus();
            return;
          }
          btn.disabled = true;
          showError(err, null);
          try {
            close(await call("vx-pin-set", { pin: pin.value, ephemeral: restart.checked }));
          } catch (ex) {
            showError(err, ex);
            btn.disabled = false;
          }
        });
        return form;
      },
      { label: t("Ontgrendelen met pincode") },
    );
  }

  /** Ontgrendelen met vingerafdruk, Windows Hello of Touch ID (bg/biometrie.js). */
  function bioBox(status, err) {
    const bio = status.bio || {};
    if (!bio.set) {
      return h("div", {},
        h("button", { type: "button", onclick: () => call("vx-bio-open", { mode: "setup" }).catch((ex) => showError(err, ex)) }, t("Ontgrendelen met vingerafdruk instellen")),
        h("p", { class: "muted small" }, t("Windows Hello, Touch ID, je telefoon of een beveiligingssleutel. Werkt ook na het opnieuw starten van de browser.")));
    }
    return h("div", {},
      h("p", { class: "small" }, icon("check", 14), " ", bio.usable
        ? t("Ontgrendelen met vingerafdruk staat aan op deze browser.")
        : t("Je master password of sleutel veranderde: ontgrendelen met vingerafdruk is uitgezet. Ontgrendel met je master password en stel het opnieuw in.")),
      h("button", { type: "button", onclick: async () => {
        try {
          await call("vx-bio-remove");
          VXP.toast(t("Ontgrendelen met vingerafdruk uitgezet"));
          await VXP.show({ view: "settings" });
        } catch (ex) {
          showError(err, ex);
        }
      } }, t("Uitzetten")));
  }

  function pinBox(status, err) {
    const pin = status.pin || {};
    if (!pin.set) {
      return h("button", { type: "button", onclick: async () => {
        if (await askPin()) {
          VXP.toast(t("Pincode ingesteld"));
          await VXP.show({ view: "settings" });
        }
      } }, t("Ontgrendelen met pincode instellen"));
    }
    return h("div", {},
      h("p", { class: "small" }, icon("check", 14), " ",
        pin.ephemeral ? t("Ontgrendelen met pincode staat aan (master password na het opnieuw starten van de browser).") : t("Ontgrendelen met pincode staat aan, ook na het opnieuw starten van de browser.")),
      pin.tooShort
        ? [
            h("p", { class: "warn small" }, t("Je pincode heeft geen 6 cijfers en werkt daarom enkel nog tot de browser opnieuw start. Stel een nieuwe pincode van minstens 6 cijfers in als hij een herstart moet overleven.")),
            h("button", { type: "button", onclick: async () => {
              if (await askPin()) {
                VXP.toast(t("Pincode ingesteld"));
                await VXP.show({ view: "settings" });
              }
            } }, t("Nieuwe pincode instellen")),
            " ",
          ]
        : null,
      h("button", { type: "button", onclick: async () => {
        try {
          await call("vx-pin-remove");
          VXP.toast(t("Pincode weggehaald"));
          await VXP.show({ view: "settings" });
        } catch (ex) {
          showError(err, ex);
        }
      } }, t("Pincode weghalen")));
  }

  // ---------------------------------------------------------------- sites zonder vraag om op te slaan

  VXP.views.neverDomains = async () => {
    const err = errorBox();
    const { domains } = await call("vx-never-domains");
    const save = async (list) => {
      try {
        await call("vx-set-never-domains", { domains: list });
        await VXP.show({ view: "neverDomains" }, { keepStack: true });
      } catch (ex) {
        showError(err, ex);
      }
    };
    const add = async () => {
      const d = await askText({ title: t("Site toevoegen"), label: t("Domein (bv. voorbeeld.be)") });
      if (d) await save([...domains, d]);
    };
    return {
      title: t("Nooit vragen om op te slaan"),
      actions: [iconButton("plus", t("Site toevoegen"), add)],
      node: h("div", { class: "item-view" },
        h("p", { class: "small muted pad-x" }, t("Op deze sites (en hun subdomeinen) vraagt VaultX nooit om een login op te slaan of bij te werken.")),
        h("section", { class: "card" },
          domains.length
            ? domains.map((d) => h("div", { class: "line" },
                h("div", { class: "line-text" }, h("div", { class: "value" }, d)),
                h("div", { class: "line-actions" }, iconButton("trash", t("Weghalen"), () => save(domains.filter((x) => x !== d))))))
            : h("p", { class: "muted small" }, t("Nog geen sites."))),
        err),
    };
  };

  // ---------------------------------------------------------------- automatisch of na een klik, per site

  VXP.views.siteModes = async () => {
    const err = errorBox();
    const { sites } = await call("vx-site-modes");
    const forget = async (origin) => {
      try {
        await call("vx-forget-site-mode", { origin });
        await VXP.show({ view: "siteModes" }, { keepStack: true });
      } catch (ex) {
        showError(err, ex);
      }
    };
    return {
      title: t("Keuze per site"),
      node: h("div", { class: "item-view" },
        h("p", { class: "small muted pad-x" }, t("Sites waar je zelf koos hoe VaultX invult. Weghalen: de site volgt weer de instelling voor nieuwe sites.")),
        h("section", { class: "card" },
          sites.length
            ? sites.map((x) => h("div", { class: "line" },
                h("div", { class: "line-text" },
                  h("div", { class: "value" }, x.origin),
                  h("div", { class: "label" }, x.mode === "auto" ? t("Automatisch invullen") : t("Pas na een klik"))),
                h("div", { class: "line-actions" }, iconButton("trash", t("Weghalen"), () => forget(x.origin)))))
            : h("p", { class: "muted small" }, t("Nog geen sites."))),
        err),
    };
  };

  // ---------------------------------------------------------------- sneltoetsen

  async function shortcutsBox() {
    let list = [];
    try {
      list = await call("vx-shortcuts");
    } catch {
      return null;
    }
    if (!list.length) return null;
    const NAMES = { _execute_action: nl("Dit venster openen"), autofill_login: nl("Login invullen op deze pagina"), generate_password: nl("Wachtwoord genereren en kopiëren"), lock_vault: nl("Kluis vergrendelen") };
    const firefox = /Firefox\//.test(navigator.userAgent);
    const edge = /Edg\//.test(navigator.userAgent);
    return card(t("Sneltoetsen"),
      list.map((c) => h("div", { class: "line" },
        h("div", { class: "line-text" }, h("div", { class: "value" }, NAMES[c.name] ? t(NAMES[c.name]) : c.description || c.name)),
        h("div", { class: "line-actions" }, h("kbd", {}, c.shortcut || t("niet ingesteld"))))),
      firefox
        ? h("p", { class: "muted small" }, t("Wijzigen: about:addons > tandwiel > Sneltoetsen voor extensies beheren."))
        : h("button", { type: "button", onclick: () => ext.tabs.create({ url: edge ? "edge://extensions/shortcuts" : "chrome://extensions/shortcuts" }) }, t("Sneltoetsen wijzigen")));
  }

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
          : status.authentik.afterRestart
            ? h("p", { class: "muted small" }, t("Na het opnieuw starten van de browser opent Authentik de kluis pas weer na één keer je master password of pincode."))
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
      h("p", { class: "muted small" }, t("Na een tijd zonder activiteit (dit venster of invullen). Ontgrendelen met Authentik opent de kluis daarna vanzelf weer, behalve als je zelf vergrendelde.")),
      pinBox(status, err),
      bioBox(status, err));

    const autofill = card(t("Invullen"),
      toggle("autofill", t("Op nieuwe sites automatisch invullen")),
      h("p", { class: "muted small" }, t("Uit: pas invullen na een klik op het VaultX-icoon in het veld, zodat een script op de pagina niets kan lezen voor je kiest. Per site te kiezen op Tab of in het keuzemenu.")),
      h("button", { type: "button", class: "nav-line", onclick: () => VXP.go({ view: "siteModes" }) }, icon("globe", 16), h("span", {}, t("Keuze per site")), icon("chevron", 14)),
      toggle("autoEnter", t("Daarna zelf op Enter drukken")),
      toggle("notices", t("Meldingen in de pagina tonen (bv. inloggen lukte niet)")),
      toggle("askAdd", t("Vragen om nieuwe logins op te slaan")),
      toggle("askUpdate", t("Vragen om gewijzigde wachtwoorden bij te werken")),
      toggle("askInPage", t("Die vragen ook in de pagina zelf tonen")),
      toggle("contextMenu", t("VaultX in het contextmenu (rechtermuisknop)")),
      toggle("healthWarnings", t("Melden als een ingevuld wachtwoord gelekt, zwak of hergebruikt is")),
      toggle("phishWarnings", t("Waarschuwen als je een kluiswachtwoord intypt op een andere site")),
      toggle("passkeys", t("Aanmelden met een passkey uit de kluis")),
      h("p", { class: "muted small" }, t("Gebruikt de Bitwarden-extensie in deze browser ook passkeys? Zet het dan in één van beide uit.")),
      h("button", { type: "button", class: "nav-line", onclick: () => VXP.go({ view: "neverDomains" }) }, icon("x", 16), h("span", {}, t("Nooit vragen om op te slaan")), icon("chevron", 14)));

    const look = card(t("Weergave"),
      choose("language", t("Taal"), [["auto", t("Automatisch (taal van de browser)")], ["nl", "Nederlands"], ["en", "English"]], false),
      choose("theme", t("Thema"), tr([["system", nl("Systeem")], ["light", nl("Licht")], ["dark", nl("Donker")]]), false),
      toggle("showIcons", t("Website-iconen tonen (van je eigen VaultX)")),
      toggle("showCardsOnTab", t("Kaarten tonen op het tabblad Tab")),
      toggle("showIdentitiesOnTab", t("Identiteiten tonen op het tabblad Tab")),
      toggle("badgeCount", t("Aantal passende logins op het icoon van de extensie")));

    const vault = card(t("Kluis"),
      h("button", { type: "button", class: "nav-line", onclick: () => VXP.go({ view: "folders" }) }, icon("folder", 16), h("span", {}, t("Mappen")), icon("chevron", 14)),
      h("button", { type: "button", class: "nav-line", onclick: () => VXP.go({ view: "genHistory" }) }, icon("history", 16), h("span", {}, t("Geschiedenis van de generator")), icon("chevron", 14)),
      h("button", { type: "button", class: "nav-line", onclick: () => VXP.go({ view: "export" }) }, icon("download", 16), h("span", {}, t("Kluis exporteren")), icon("chevron", 14)),
      h("a", { class: "nav-line", href: `${status.server}/`, target: "_blank", rel: "noopener" }, icon("external", 16), h("span", {}, t("VaultX openen (importeren, rapporten, gedeelde kluizen)")), icon("chevron", 14)));

    // Een nieuwere versie staat bovenaan elk scherm (popup.js, updateBanner).
    const about = card(t("Over"), h("p", { class: "small" }, t("VaultX Invuller {version}", { version: status.version })));

    return { node: h("div", { class: "settings-view" }, account, security, autofill, look, vault, await profileBox(), await barBox(), await shortcutsBox(), about, err) };
  };
})();
