// Popupvenster van VaultX Invuller: aanmelden, ontgrendelen (master password, pincode of
// Authentik) en daarna de kluis zoals in de Bitwarden-extensie, met tabbladen Tab (invullen op
// deze pagina), Kluis (zoeken, filters, items), Send, Generator en Instellingen. De schermen
// staan in popup/; dit bestand is het geraamte.
// Geheimen blijven in de achtergrond tot je een item opent (en dan enkel dat item).
(function () {
  "use strict";
  const VXP = window.VXP;
  const { ext, h, call, icon, iconButton, errorBox, showError, field } = VXP;
  const { t, nl } = VXI18n;
  const app = document.getElementById("app");
  const params = new URLSearchParams(location.search);
  const popout = params.has("popout");
  // Vanuit het contextmenu of een sneltoets: meteen dit item (na het ontgrendelen).
  let startItem = params.get("item");
  // Vanuit het contextmenu "Bewaren in Links" (bg/links.js): dat formulier, na het ontgrendelen.
  let startLinks = params.has("links");
  if (popout) document.documentElement.classList.add("popout");

  VXP.state = { status: null, settings: null, vault: null, server: "", route: null, stack: [], ui: {} };
  let cleanups = [];

  /** Opruimen bij een ander scherm (timers van TOTP-codes en zo). */
  VXP.onCleanup = (fn) => cleanups.push(fn);
  function runCleanups() {
    for (const f of cleanups.splice(0)) {
      try {
        f();
      } catch {
        /* negeren */
      }
    }
  }

  function applyLook(settings) {
    VXI18n.setLang(VXI18n.detect(settings?.language));
    document.documentElement.lang = VXI18n.getLang();
    document.documentElement.dataset.theme = settings?.theme || "system";
    document.title = "VaultX Invuller";
  }

  async function saveUi(patch) {
    VXP.state.ui = { ...VXP.state.ui, ...patch };
    try {
      await ext.storage.session.set({ ui: VXP.state.ui });
    } catch {
      /* geen sessieopslag: dan begint het venster gewoon op Tab */
    }
  }
  VXP.saveUi = saveUi;

  // ---------------------------------------------------------------- kluis in het geheugen van het venster

  VXP.vault = async (force = false) => {
    if (!VXP.state.vault || force) {
      VXP.state.vault = await call("vx-vault");
      VXP.state.server = VXP.state.vault.server || VXP.state.server;
    }
    return VXP.state.vault;
  };
  VXP.reloadVault = () => VXP.vault(true);

  // ---------------------------------------------------------------- aanmelden en ontgrendelen

  /**
   * Een nieuwere versie op VaultX (client-apps 14/12, punt 1): bovenaan elk scherm, ook vergrendeld,
   * met waar je ze haalt. De achtergrond kijkt bij elke synchronisatie en om de 6 uur.
   */
  function updateBanner(status) {
    if (!status?.latestVersion) return null;
    return h("p", { class: "warn small update-banner", role: "status" },
      t("Nieuwe versie {latest} beschikbaar (je hebt {version}).", { latest: status.latestVersion, version: status.version }), " ",
      h("a", { href: `${status.server}/browserextensies`, target: "_blank", rel: "noopener" }, t("Naar Browserextensies in VaultX")));
  }

  function bare(node) {
    runCleanups();
    app.replaceChildren(
      h("div", { class: "shell" },
        h("header", { class: "top" }, h("img", { src: "icons/icon-48.png", alt: "", width: 22, height: 22 }), h("h1", {}, "VaultX Invuller")),
        h("main", { class: "content pad" }, updateBanner(VXP.state.status), node)),
    );
    const first = app.querySelector("input:not([type=checkbox]):not([value]), input[autofocus]");
    if (first) first.focus();
  }

  function setupView(status, twoFactor) {
    const err = errorBox();
    const form = h(
      "form",
      {},
      status.signedOut ? h("p", { class: "warn small" }, status.signedOut) : null,
      h("p", { class: "muted" }, t("Meld je één keer aan met je VaultX-kluis (e-mail en master password).")),
      field(t("Adres van VaultX"), h("input", { name: "server", type: "url", required: true, placeholder: "https://vaultx.example.be", value: status.server || "", readonly: status.serverLocked === true })),
      field(t("E-mail"), h("input", { name: "email", type: "email", required: true, autocomplete: "username", value: status.email || "" })),
      field(t("Master password"), h("input", { name: "password", type: "password", required: true, autocomplete: "current-password" })),
      twoFactor
        ? [
            field(twoFactor.authenticator ? t("Code uit je authenticator-app (of herstelcode)") : t("Herstelcode"), h("input", { name: "code", type: "text", required: true, autocomplete: "one-time-code", inputmode: "numeric" })),
            h("label", { class: "check" }, h("input", { type: "checkbox", name: "remember" }), t("Dit apparaat 30 dagen onthouden")),
          ]
        : null,
      err,
      h("button", { class: "primary wide", type: "submit" }, t("Aanmelden")),
    );
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      btn.disabled = true;
      btn.textContent = t("Bezig…");
      showError(err, null);
      const d = new FormData(form);
      try {
        const res = await call("vx-login", {
          server: d.get("server"),
          email: d.get("email"),
          password: d.get("password"),
          code: d.get("code") || undefined,
          remember: d.get("remember") === "on",
        });
        if (res.twoFactor) {
          if (res.securityKeyOnly) throw new Error(t("Je kluis vraagt een beveiligingssleutel. Gebruik je herstelcode of zet ook een authenticator-app aan."));
          bare(setupView({ server: d.get("server"), email: d.get("email") }, res));
          return;
        }
        await refresh();
      } catch (ex) {
        showError(err, ex);
        btn.disabled = false;
        btn.textContent = t("Aanmelden");
      }
    });
    return form;
  }

  function lockedView(status, withPassword = false) {
    const err = errorBox();
    const usePin = Boolean(status.pin?.usable) && !withPassword;
    const form = h(
      "form",
      {},
      h("p", { class: "lead" }, icon("lock"), " ", t("Kluis vergrendeld.")),
      status.lockReason ? h("p", { class: "warn small" }, status.lockReason) : null,
      h("p", { class: "muted small" }, t("{email} op {server}", { email: status.email, server: status.server })),
      status.authentik.registered && !status.manualLock
        ? h("p", { class: "small" }, t("Ontgrendelen met Authentik lukte nu niet."), " ", status.authentik.message ? h("span", { class: "muted" }, status.authentik.message) : null)
        : null,
      usePin
        ? field(t("Pincode"), h("input", { name: "pin", type: "password", inputmode: "numeric", required: true, autofocus: true, autocomplete: "off" }))
        : field(t("Master password"), h("input", { name: "password", type: "password", required: true, autofocus: true, autocomplete: "current-password" })),
      status.pin?.set && !status.pin.usable && !withPassword
        ? h("p", { class: "muted small" }, t("Na het opnieuw starten van de browser vraagt VaultX eerst je master password; daarna werkt de pincode weer."))
        : null,
      status.authentik.afterRestart
        ? h("p", { class: "muted small" }, t("Na het opnieuw starten van de browser opent Authentik de kluis pas weer na één keer je master password of pincode."))
        : null,
      err,
      h("button", { class: "primary wide", type: "submit" }, t("Ontgrendelen")),
      h(
        "div",
        { class: "row" },
        usePin ? h("button", { type: "button", onclick: () => bare(lockedView(status, true)) }, t("Master password gebruiken")) : null,
        status.bio?.usable
          ? h("button", { type: "button", onclick: () => call("vx-bio-open", { mode: "unlock" }).then(() => window.close()) }, icon("key", 14), " ", t("Vingerafdruk of Windows Hello"))
          : null,
        status.authentik.registered
          ? h("button", { type: "button", onclick: () => call("vx-unlock-authentik").then(refresh) }, status.manualLock ? t("Ontgrendelen met Authentik") : t("Opnieuw met Authentik"))
          : null,
        h("button", { type: "button", onclick: () => call("vx-logout").then(refresh) }, t("Afmelden")),
      ),
    );
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      btn.disabled = true;
      btn.textContent = t("Bezig…");
      const d = new FormData(form);
      try {
        if (usePin) await call("vx-pin-unlock", { pin: d.get("pin") });
        else await call("vx-unlock", { password: d.get("password") });
        await refresh();
      } catch (ex) {
        showError(err, ex);
        btn.disabled = false;
        btn.textContent = t("Ontgrendelen");
        // Pincode gewist na te veel pogingen: terug naar het master password.
        if (usePin) {
          const st = await call("vx-status").catch(() => null);
          if (st && !st.pin?.usable) {
            bare(lockedView(st, true));
            const box = app.querySelector(".error");
            if (box) showError(box, ex);
          }
        }
      }
    });
    return form;
  }

  // ---------------------------------------------------------------- ontgrendeld: tabbladen

  const TOP = [
    ["tab", "tab", nl("Tab")],
    ["vault", "vault", nl("Kluis")],
    ["send", "send", nl("Send")],
    ["generator", "dice", nl("Generator")],
    ["settings", "gear", nl("Instellingen")],
  ];
  const TOP_VIEWS = new Set(TOP.map(([v]) => v));

  async function headerActions() {
    const acts = [];
    if (!popout) {
      acts.push(iconButton("popout", t("In een eigen venster openen"), () => {
        ext.windows.create({ url: ext.runtime.getURL("popup.html?popout=1"), type: "popup", width: 420, height: 640 });
        window.close();
      }));
    }
    acts.push(iconButton("sync", t("Nu synchroniseren"), async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.classList.add("spin");
      try {
        await call("vx-sync");
        await VXP.reloadVault();
        VXP.toast(t("Gesynchroniseerd"));
        await show(VXP.state.route, { keepStack: true });
      } catch (ex) {
        VXP.toast(ex.message, "err");
      } finally {
        btn.disabled = false;
        btn.classList.remove("spin");
      }
    }));
    acts.push(iconButton("lock", t("Vergrendelen"), () => call("vx-lock").then(refresh)));
    return acts;
  }

  /**
   * Een scherm tonen. route = { view, ... }. Schermen geven { node, title?, actions? }; een
   * scherm met een titel krijgt een terugknop (de vorige route).
   */
  async function show(route, { push = false, keepStack = false } = {}) {
    const st = VXP.state;
    if (push && st.route) st.stack.push(st.route);
    else if (!keepStack && TOP_VIEWS.has(route.view)) st.stack = [];
    st.route = route;
    const view = VXP.views[route.view];
    if (!view) return show({ view: "tab" });
    let out;
    try {
      out = await view(route);
    } catch (ex) {
      if (ex.status === 423) return undefined;
      out = { node: h("p", { class: "error pad", role: "alert" }, ex.message || String(ex)) };
    }
    if (st.route !== route) return undefined; // intussen een ander scherm gekozen
    runCleanups();
    for (const f of out.cleanups || []) cleanups.push(f);
    const sub = !TOP_VIEWS.has(route.view);
    const top = sub
      ? h("header", { class: "top sub" },
          iconButton("back", t("Terug"), () => back()),
          h("h1", {}, out.title || ""),
          h("div", { class: "actions" }, out.actions || []))
      : h("header", { class: "top" },
          h("img", { src: "icons/icon-48.png", alt: "", width: 22, height: 22 }),
          h("h1", {}, "VaultX"),
          h("div", { class: "actions" }, await headerActions()));
    const active = sub ? (st.stack.find((r) => TOP_VIEWS.has(r.view)) || { view: st.ui.top || "vault" }).view : route.view;
    const nav = h(
      "nav",
      { class: "tabs", "aria-label": t("Onderdelen") },
      TOP.map(([v, ic, label]) =>
        h("button", { type: "button", class: v === active ? "on" : "", "aria-current": v === active ? "page" : null, onclick: () => go({ view: v }) }, icon(ic, 20), h("span", {}, t(label))),
      ),
    );
    const content = h("main", { class: "content" }, updateBanner(VXP.state.status), out.node);
    app.replaceChildren(h("div", { class: "shell" }, top, content, nav));
    if (TOP_VIEWS.has(route.view)) saveUi({ top: route.view });
    const focus = content.querySelector("[data-autofocus]");
    if (focus) focus.focus();
    return undefined;
  }

  function go(route) {
    return show(route, { push: !TOP_VIEWS.has(route.view) });
  }

  function back() {
    const prev = VXP.state.stack.pop();
    return show(prev || { view: VXP.state.ui.top || "vault" }, { keepStack: true });
  }

  /** Na een wijziging: kluis opnieuw laden en het vorige scherm tonen (of een ander). */
  async function afterChange(route) {
    await VXP.reloadVault();
    const st = VXP.state;
    if (route) {
      // Het scherm eronder (het oude item) maakt plaats voor de nieuwe route; een lijst blijft staan.
      const prev = st.stack.pop();
      if (prev && TOP_VIEWS.has(prev.view)) st.stack.push(prev);
      st.route = null;
      return show(route, { keepStack: true });
    }
    return back();
  }

  async function refresh() {
    const [status, settings] = await Promise.all([call("vx-status"), call("vx-settings").catch(() => ({}))]);
    VXP.state.status = status;
    VXP.state.settings = settings;
    VXP.state.server = status.server;
    VXP.state.vault = null;
    applyLook(settings);
    if (!status.configured) return bare(setupView(status));
    if (!status.unlocked) return bare(lockedView(status));
    try {
      VXP.state.ui = (await ext.storage.session.get("ui")).ui || {};
    } catch {
      VXP.state.ui = {};
    }
    if (startItem) {
      const id = startItem;
      startItem = null;
      VXP.state.stack = [{ view: "vault" }];
      VXP.state.route = null;
      return show({ view: "item", id }, { keepStack: true });
    }
    if (startLinks) {
      startLinks = false;
      const draft = await call("vx-links-draft").catch(() => null);
      if (draft) {
        VXP.state.stack = [{ view: "tab" }];
        VXP.state.route = null;
        return show({ view: "links", draft }, { keepStack: true });
      }
    }
    return show({ view: VXP.state.ui.top && TOP_VIEWS.has(VXP.state.ui.top) ? VXP.state.ui.top : "tab" });
  }

  /** Instellingen gewijzigd: taal en kleuren meteen toepassen. */
  VXP.settingsChanged = (settings) => {
    const before = `${VXP.state.settings?.language}|${VXP.state.settings?.theme}`;
    VXP.state.settings = settings;
    applyLook(settings);
    if (before !== `${settings.language}|${settings.theme}`) show(VXP.state.route, { keepStack: true });
  };

  Object.assign(VXP, { show, go, back, afterChange, refresh });

  refresh().catch((e) => bare(h("p", { class: "error" }, e.message)));
})();
