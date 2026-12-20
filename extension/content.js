// VaultX Invuller: in elke pagina (en elk frame). Zoekt loginformulieren en vraagt de
// achtergrond wat er mag. Die beslist op basis van de echte URL van dit frame (van de browser,
// niet van de pagina); hier komt enkel het ene item dat past.
//
// Drie stappen worden herkend:
//   password  een zichtbaar wachtwoordveld (met het gebruikersnaamveld ervoor)
//   username  enkel een gebruikersnaamveld (eerste stap van een login in twee stappen)
//   totp      een veld voor een eenmalige code (autocomplete="one-time-code", of otp/totp/code/
//             2fa/mfa in naam of label, met 6 tot 8 tekens)
//
// Verder (zoals de Bitwarden-extensie):
//   - een login die je zelf typte en verstuurt, gaat naar de achtergrond; die stelt voor om ze op
//     te slaan of het wachtwoord van het item bij te werken (badge en kaart in het popupvenster),
//     en na een geslaagde login vraagt het hoofdframe "Opslaan in VaultX?" in de pagina zelf
//   - kaarten en identiteiten invullen in een formulier (lib/formfill.js herkent de velden)
//   - een gegenereerd wachtwoord in het veld waar de cursor staat (contextmenu, sneltoets)
//   - "Alles kopiëren" (popupvenster): elke plak in een veld zet de volgende waarde op het klembord
(function () {
  "use strict";
  if (window.__vaultxInvuller) return;
  window.__vaultxInvuller = true;

  const ext = globalThis.browser ?? globalThis.chrome;
  // Teksten in de taal van de extensie (lib/i18n.js, als content script vóór dit bestand geladen);
  // de achtergrond geeft de taal mee in zijn antwoord.
  const i18n = globalThis.VXI18n;
  const t = (s, v) => (i18n ? i18n.t(s, v) : s);
  const RETRY_CHECK_MS = 4000;
  const handled = new WeakSet(); // velden waarvoor we al vroegen
  let busy = false;
  let menu = null;

  // ---------------------------------------------------------------- velden zoeken

  /** querySelectorAll, ook in open shadow roots (web components zoals Authentik). */
  function deepAll(root, selector, out = []) {
    for (const el of root.querySelectorAll(selector)) out.push(el);
    for (const el of root.querySelectorAll("*")) if (el.shadowRoot) deepAll(el.shadowRoot, selector, out);
    return out;
  }

  function visible(el) {
    if (!el.isConnected || el.disabled || el.readOnly) return false;
    if (el.type === "hidden") return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const st = getComputedStyle(el);
    return st.visibility !== "hidden" && st.display !== "none" && Number(st.opacity) > 0.05;
  }

  const TEXT_TYPES = new Set(["text", "email", "tel", ""]);
  const USER_HINT = /user|login|e-?mail|uid|ident|account|gebruiker|benutzer|utilisateur/i;
  const OTP_HINT = /otp|totp|code|2fa|mfa|token|verification|verificatie|tweestaps/i;
  const SEARCH_HINT = /search|zoek|query/i;

  function hints(el) {
    const label = el.labels && el.labels[0] ? el.labels[0].textContent : "";
    return [el.name, el.id, el.placeholder, el.getAttribute("aria-label"), label, el.className].join(" ");
  }

  function textInputs() {
    return deepAll(document, "input").filter((el) => TEXT_TYPES.has((el.getAttribute("type") || "").toLowerCase()) && visible(el));
  }

  function isOtp(el) {
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (ac === "one-time-code") return true;
    if (!OTP_HINT.test(hints(el))) return false;
    const max = Number(el.getAttribute("maxlength") || 0);
    const numeric = /numeric|decimal/.test(el.getAttribute("inputmode") || "") || /\\d|\[0-9\]/.test(el.getAttribute("pattern") || "");
    return (max >= 6 && max <= 8) || numeric;
  }

  function precedingUserField(pass, candidates) {
    const before = candidates.filter((el) => el.compareDocumentPosition(pass) & Node.DOCUMENT_POSITION_FOLLOWING);
    const sameForm = before.filter((el) => pass.form && el.form === pass.form);
    const pool = sameForm.length ? sameForm : before;
    const named = pool.filter((el) => (el.getAttribute("autocomplete") || "").includes("username") || USER_HINT.test(hints(el)));
    return (named.length ? named : pool).filter((el) => !SEARCH_HINT.test(hints(el))).pop() || null;
  }

  function isUsernameField(el) {
    return (el.getAttribute("autocomplete") || "").split(/\s+/).includes("username") ||
      (USER_HINT.test(hints(el)) && !SEARCH_HINT.test(hints(el)) && Boolean(el.form || el.closest("form")));
  }

  /** Wat staat er op de pagina? null als er geen loginstap is. */
  function detect() {
    const inputs = textInputs();
    const otp = inputs.find(isOtp);
    if (otp) return { stage: "totp", field: otp };
    const passwords = deepAll(document, "input[type=password]").filter(visible);
    const current = passwords.filter((el) => (el.getAttribute("autocomplete") || "") !== "new-password");
    if (current.length === 1 && passwords.length === 1) {
      const pass = current[0];
      return { stage: "password", field: pass, user: precedingUserField(pass, inputs.filter((e) => !isOtp(e))) };
    }
    if (passwords.length) return null; // registreren of wachtwoord wijzigen: niets doen
    const user = inputs.find(isUsernameField);
    return user ? { stage: "username", field: user } : null;
  }

  // ---------------------------------------------------------------- invullen

  function setValue(el, value) {
    el.focus();
    const proto = Object.getPrototypeOf(el);
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set ||
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    setter.call(el, value); // langs de setter van het prototype, zodat React het ziet
    el.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, inputType: "insertText", data: value }));
    el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
  }

  function key(el, type) {
    const ev = new KeyboardEvent(type, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true });
    el.dispatchEvent(ev);
    return ev.defaultPrevented;
  }

  const SUBMIT_TEXT = /log\s*in|sign\s*in|aanmelden|inloggen|anmelden|connexion|continue|verder|volgende|next|submit|verify|bevestig/i;

  function submitButton(el) {
    const scope = el.form || el.closest("form") || el.getRootNode();
    const buttons = [...scope.querySelectorAll("button, input[type=submit], [role=button]")].filter(visible);
    return buttons.find((b) => b.type === "submit") || buttons.find((b) => SUBMIT_TEXT.test(b.textContent || b.value || "")) || null;
  }

  /** "Enter": eerst als toets (voor apps die daarop letten), anders het formulier versturen. */
  async function pressEnter(el) {
    const url = location.href;
    const handledByPage = key(el, "keydown");
    key(el, "keypress");
    key(el, "keyup");
    if (handledByPage) return;
    await sleep(150);
    if (location.href !== url || !el.isConnected) return; // de pagina deed het zelf
    const form = el.form || el.closest("form");
    const button = submitButton(el);
    if (form) {
      if (button && form.contains(button) && button.type === "submit") form.requestSubmit(button);
      else form.requestSubmit();
    } else if (button) {
      button.click();
    }
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function fill(found, answer) {
    const { creds } = answer;
    if (found.stage === "totp") setValue(found.field, creds.totp);
    else if (found.stage === "username") setValue(found.field, creds.username || "");
    else {
      if (found.user && creds.username) setValue(found.user, creds.username);
      setValue(found.field, creds.password || "");
    }
    if (!answer.submit) return;
    await sleep(250);
    await pressEnter(found.field);
    // Blijft hetzelfde veld staan (een app zonder nieuwe pagina), dan nog eens vragen: de
    // achtergrond ziet dan dat het formulier terugkwam en meldt dat de login mislukte.
    const field = found.field;
    setTimeout(() => {
      if (field.isConnected && visible(field) && document.visibilityState !== "hidden") ask(true);
    }, RETRY_CHECK_MS);
  }

  // ---------------------------------------------------------------- vragen aan de achtergrond

  async function send(msg) {
    try {
      return await ext.runtime.sendMessage(msg);
    } catch {
      return null; // extensie herladen of achtergrond weg
    }
  }

  /** again: opnieuw vragen voor hetzelfde veld; explicit: je vroeg het zelf (sneltoets of popupvenster). */
  async function ask(again = false, explicit = false) {
    if (busy) return;
    const found = detect();
    if (!found) return;
    if (!again && handled.has(found.field)) return;
    // Iets dat de gebruiker zelf typte, overschrijven we niet: hoogstens het VaultX-icoon.
    const passive = !again && Boolean(found.field.value) && found.stage !== "totp";
    handled.add(found.field);
    busy = true;
    try {
      const answer = await send({ type: "vx-form", stage: found.stage, passive, explicit });
      if (!answer) return;
      if (answer.lang && i18n) i18n.setLang(answer.lang);
      if (answer.mode === "fill") await fill(found, answer);
      else if (answer.mode === "choose") showMenu(found, answer.items);
      else if (answer.mode === "icon") showBadge(found, answer);
      else if (answer.mode === "failed" && answer.notify) showBanner(answer.item);
    } finally {
      busy = false;
    }
  }

  // ---------------------------------------------------------------- keuzemenu en melding

  // Onze elementen in de pagina (een eigen <vaultx-invuller> van de pagina telt nooit mee) en wat
  // daarvan nu op het scherm staat (keuzemenu, VaultX-icoon, vraag, meldingen).
  const ours = new WeakSet();
  const live = new Set();

  // Ons element zelf, vanuit onze gesloten shadow root: een !important daar wint van alles wat de
  // pagina op <vaultx-invuller> zet, ook van haar eigen !important (CSS Cascade 4, "context"). De
  // pagina kan het zo niet doorzichtig, kleiner, verschoven, bijgesneden of overtekend maken.
  const HOST_CSS =
    ":host{all:initial!important;position:fixed!important;z-index:2147483647!important}" +
    ":host::before,:host::after{content:none!important;display:none!important}";

  function host(styles) {
    const el = document.createElement("vaultx-invuller");
    el.style.cssText = "all:initial;position:fixed;z-index:2147483647;";
    // In de top layer van de browser (popover; Chromium 114+, Firefox 125+): geen gewoon element van
    // de pagina kan erover liggen, hoe hoog zijn z-index ook is. Invuller ronde 2, punt 6.
    el.setAttribute("popover", "manual");
    const shadow = el.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = HOST_CSS + styles;
    const pos = document.createElement("style"); // de plaats, zie place()
    shadow.append(style, pos);
    document.documentElement.append(el);
    ours.add(el);
    let topLayer = false;
    try {
      el.showPopover();
      topLayer = true;
    } catch {
      /* te oude browser: enkel de z-index, zoals vroeger */
    }
    return guard({ el, shadow, pos, topLayer });
  }

  /** Zet `ui` op zijn plaats op het scherm: { left, top, right, bottom } in px. */
  function place(ui, at) {
    const css = Object.entries(at).map(([side, px]) => `${side}:${Math.round(px)}px!important`);
    ui.pos.textContent = `:host{${css.join(";")}}`;
  }

  // DOM-clickjacking (CERT VU#516608, DEF CON 33, augustus 2025): een pagina maakt de elementen van
  // een extensie onzichtbaar, of legt er iets over dat de klik doorlaat (pointer-events: none), en
  // lokt zo een klik uit. Een muisklik in het keuzemenu, op het VaultX-icoon of op "Opslaan in
  // VaultX?" telt daarom enkel als het element er al MIN_SHOWN_MS ongestoord staat:
  // - in de top layer en zoals wij het tekenen (de pagina haalde het er niet uit, <html> is zichtbaar);
  // - niet bedekt. Chromium ziet dat zelf (IntersectionObserver v2). Firefox kent dat niet: daar
  //   telt elk element dat de pagina zelf in de top layer zet (een popover, een modale <dialog>,
  //   volledig scherm), ook in een gesloten shadow root, als bedekking, net als een lopende view
  //   transition (die tekent een momentopname boven alles). Een login in een modale <dialog> kies
  //   je in Firefox dus met het toetsenbord;
  // - de extensie kijkt het elke GUARD_EVERY_MS na, en meteen als de muis over het element beweegt
  //   of erop drukt. Kon ze dat even niet (tabblad op de achtergrond, een pagina die de browser
  //   bezighoudt), dan begint de tijd opnieuw.
  // Met het toetsenbord (↓ en Enter) volstaat het eigen element.
  const MIN_SHOWN_MS = 500;
  const GUARD_EVERY_MS = 100;
  const GUARD_GAP_MS = 300;
  const ROOTS_EVERY_MS = 300;
  let guardTimer = 0;

  /** Welke selectors voor de top layer deze browser kent. */
  const TOP_LAYER = [":popover-open", ":modal", ":fullscreen"]
    .filter((sel) => {
      try {
        document.querySelector(sel);
        return true;
      } catch {
        return false;
      }
    })
    .join(",");

  /** Een lopende view transition (Chromium 125+; leeg als de browser de selector niet kent). */
  const VIEW_TRANSITION = (() => {
    try {
      document.documentElement.matches(":active-view-transition");
      return ":active-view-transition";
    } catch {
      return "";
    }
  })();

  /** De shadow root van een element van de pagina, ook een gesloten (enkel een extensie ziet die). */
  function shadowOf(el) {
    try {
      if ("openOrClosedShadowRoot" in el) return el.openOrClosedShadowRoot; // Firefox
      if (ext.dom && ext.dom.openOrClosedShadowRoot) return ext.dom.openOrClosedShadowRoot(el); // Chromium
      return el.shadowRoot;
    } catch {
      return null;
    }
  }

  // De document- en schaduwbomen van de pagina. Die allemaal overlopen kost wat: niet vaker dan
  // elke ROOTS_EVERY_MS, behalve bij een klik of de muis op ons element, en enkel zolang er iets
  // van ons op het scherm staat (in Chromium na de eerste melding van de browser niet meer).
  let roots = [document];
  let rootsAt = -Infinity;
  function pageRoots(now, fresh) {
    if (!fresh && now - rootsAt < ROOTS_EVERY_MS) return roots;
    rootsAt = now;
    const found = [document];
    for (let i = 0; i < found.length; i++) {
      for (const el of found[i].querySelectorAll("*")) {
        const root = ours.has(el) ? null : shadowOf(el);
        if (root) found.push(root);
      }
    }
    roots = found;
    return roots;
  }

  /** Heeft de pagina nu zelf iets in de top layer (open popover, modale dialog, volledig scherm)? */
  function pageTopLayer(now, fresh) {
    const full = document.fullscreenElement;
    if (full && !ours.has(full)) return true;
    if (!TOP_LAYER) return false;
    for (const root of pageRoots(now, fresh)) {
      for (const el of root.querySelectorAll(TOP_LAYER)) if (!ours.has(el)) return true;
    }
    return false;
  }

  /** Ziet de gebruiker `ui` nu misschien niet zoals wij het tonen? */
  function hiddenNow(ui, now, fresh) {
    if (document.hidden || !ui.el.isConnected) return true;
    if (!untouched(ui.el, true) || !untouched(document.documentElement, false)) return true;
    if (ui.topLayer && !ui.el.matches(":popover-open")) return true; // de pagina haalde het eruit
    if (VIEW_TRANSITION && document.documentElement.matches(VIEW_TRANSITION)) return true;
    if (ui.seesCover) return ui.covered; // Chromium: de browser zegt het zelf
    return pageTopLayer(now, fresh);
  }

  /** Eén controle: was `ui` verborgen, of keken we te lang niet, dan begint de tijd opnieuw. */
  function check(ui, now, fresh) {
    const hidden = hiddenNow(ui, now, fresh);
    if (hidden || now - ui.checkedAt > GUARD_GAP_MS) ui.shownAt = now;
    ui.checkedAt = now;
    return hidden;
  }

  function watchLive() {
    const now = performance.now();
    for (const ui of live) check(ui, now, false);
    if (!live.size && guardTimer) {
      clearInterval(guardTimer);
      guardTimer = 0;
    }
  }

  function guard(ui) {
    ui.shownAt = ui.checkedAt = performance.now();
    ui.covered = false;
    ui.seesCover = false;
    try {
      ui.io = new IntersectionObserver(
        (entries) => {
          for (const en of entries) {
            if (typeof en.isVisible !== "boolean") continue;
            ui.seesCover = true;
            ui.covered = !en.isVisible;
            // Enkel bij een verandering: bedekt, of weer zichtbaar. Vanaf nu begint de tijd.
            ui.shownAt = performance.now();
          }
        },
        { trackVisibility: true, delay: 100 },
      );
      ui.io.observe(ui.el);
    } catch {
      ui.io = null; // geen IntersectionObserver v2: dan de top layer nagaan
    }
    // De muis op ons element: meteen nakijken (een lokaas dat de klik doorlaat, laat ook de
    // muisbewegingen door), niet vaker dan elke GUARD_EVERY_MS.
    ui.pointerAt = -Infinity;
    const onPointer = (e) => {
      const now = performance.now();
      if (e.type !== "pointerdown" && now - ui.pointerAt < GUARD_EVERY_MS) return;
      ui.pointerAt = now;
      check(ui, now, true);
    };
    for (const type of ["pointermove", "pointerdown"]) ui.shadow.addEventListener(type, onPointer, true);
    live.add(ui);
    if (!guardTimer) guardTimer = setInterval(watchLive, GUARD_EVERY_MS);
    return ui;
  }

  function unguard(ui) {
    if (!ui) return;
    if (ui.io) ui.io.disconnect();
    live.delete(ui);
  }

  function untouched(el, all) {
    const st = getComputedStyle(el);
    if (st.opacity !== "1" || st.visibility !== "visible" || st.display === "none") return false;
    if (!all) return true;
    // Iets dat de pagina vóór of na de inhoud tekent (HOST_CSS verbiedt het al).
    for (const pseudo of ["::before", "::after"]) {
      const content = getComputedStyle(el, pseudo).content;
      if (content && content !== "none" && content !== "normal") return false;
    }
    return (
      st.filter === "none" &&
      st.clipPath === "none" &&
      (st.maskImage || "none") === "none" &&
      st.mixBlendMode === "normal" &&
      // Verkleind, gedraaid, verschoven, bijgesneden of overtekend door de pagina.
      (st.transform || "none") === "none" &&
      (st.scale || "none") === "none" &&
      (st.rotate || "none") === "none" &&
      (st.translate || "none") === "none" &&
      (st.zoom || "1") === "1" &&
      (st.contentVisibility || "visible") === "visible" &&
      (st.clip || "auto") === "auto" &&
      st.overflowX === "visible" &&
      st.overflowY === "visible" &&
      (st.contain || "none") === "none" &&
      st.outlineStyle === "none"
    );
  }

  /**
   * Telt deze klik op een knop in `ui`? "" = ja; "vroeg" = binnen MIN_SHOWN_MS na het tonen, of na
   * een moment dat het verborgen of bedekt was (stil negeren, nog eens klikken lukt); "verborgen" =
   * de pagina verbergt of bedekt het nu; "nep".
   */
  function clickProblem(ui, e) {
    if (!e || !e.isTrusted || !ui || !ui.el.isConnected) return "nep";
    if (!untouched(ui.el, true)) return "verborgen";
    if (e.detail === 0) return ""; // Enter of spatie op de knop met de focus
    const now = performance.now();
    if (check(ui, now, true)) return "verborgen";
    if (now - ui.shownAt < MIN_SHOWN_MS) return "vroeg";
    return "";
  }

  const MENU_CSS = `
    .box{font:13px/1.35 system-ui,sans-serif;background:#fff;color:#1b2333;border:1px solid #c9d2e3;border-radius:8px;
      box-shadow:0 6px 24px rgba(0,0,0,.18);min-width:220px;max-width:340px;overflow:hidden}
    .head{display:flex;align-items:center;gap:6px;padding:6px 10px;background:#2f5bea;color:#fff;font-weight:600}
    .head span{flex:1}.x{all:unset;cursor:pointer;padding:0 4px;color:#fff}
    button.item{all:unset;display:block;box-sizing:border-box;width:100%;padding:7px 10px;cursor:pointer;border-top:1px solid #eef1f7}
    button.item:hover,button.item:focus{background:#eef3ff}
    .name{font-weight:600}.user{color:#5b6476;font-size:12px}
    .hint{padding:7px 10px;border-top:1px solid #eef1f7;color:#8a4b00;font-size:12px}.hint[hidden]{display:none}
    label.auto{display:flex;gap:6px;align-items:center;padding:7px 10px;border-top:1px solid #eef1f7;color:#5b6476;font-size:12px;cursor:pointer}
    label.auto input{margin:0}`;

  function closeMenu() {
    if (menu) {
      unguard(menu);
      menu.el.remove();
      menu.field.removeEventListener("keydown", menu.onKey, true);
    }
    menu = null;
  }

  /**
   * Het keuzemenu onder het veld. opts.offerAuto: met het vinkje "Voortaan automatisch invullen op
   * deze site" (na een klik op het VaultX-icoon); opts.focus: meteen het eerste item kiezen (↓).
   */
  function showMenu(found, items, opts = {}) {
    closeMenu();
    if (!items.length) return;
    const ui = host(MENU_CSS);
    menu = ui;
    const r = found.field.getBoundingClientRect();
    place(menu, { left: Math.max(4, r.left), top: Math.min(window.innerHeight - 40, r.bottom + 4) });
    const box = document.createElement("div");
    box.className = "box";
    box.setAttribute("role", "menu");
    const head = document.createElement("div");
    head.className = "head";
    const title = document.createElement("span");
    title.textContent = t("VaultX: kies een login");
    head.append(title);
    const x = document.createElement("button");
    x.className = "x";
    x.textContent = "×";
    x.title = t("Sluiten");
    x.onclick = closeMenu;
    head.append(x);
    box.append(head);
    const hint = document.createElement("div");
    hint.className = "hint";
    hint.setAttribute("role", "status");
    hint.hidden = true;
    hint.textContent = t("Klik genegeerd: de pagina bedekt of verbergt dit menu. Kies met ↓ en Enter.");
    for (const item of items) {
      const b = document.createElement("button");
      b.className = "item";
      b.setAttribute("role", "menuitem");
      const n = document.createElement("div");
      n.className = "name";
      n.textContent = item.name;
      const u = document.createElement("div");
      u.className = "user";
      u.textContent = item.username || "";
      b.append(n, u);
      b.onclick = async (e) => {
        const problem = clickProblem(ui, e);
        if (problem === "verborgen") hint.hidden = false;
        if (problem) return;
        const auto = Boolean(autoBox && autoBox.checked);
        closeMenu();
        const answer = await send({ type: "vx-choose", itemId: item.id, stage: found.stage, auto });
        if (answer?.mode === "fill") await fill(found, answer);
      };
      box.append(b);
    }
    // Enkel samen met een gekozen item (een klik die het menu nagaat): het vinkje alleen doet niets.
    let autoBox = null;
    if (opts.offerAuto) {
      const label = document.createElement("label");
      label.className = "auto";
      autoBox = document.createElement("input");
      autoBox.type = "checkbox";
      label.append(autoBox, document.createTextNode(t("Voortaan automatisch invullen op deze site")));
      box.append(label);
    }
    box.append(hint);
    menu.shadow.append(box);
    // Met het toetsenbord: pijl omlaag vanuit het veld, pijlen in het menu, Enter kiest, Escape sluit.
    const buttons = [...box.querySelectorAll("button.item")];
    const move = (i) => buttons[(i + buttons.length) % buttons.length].focus();
    if (opts.focus) move(0);
    box.addEventListener("keydown", (e) => {
      const i = buttons.indexOf(menu && menu.shadow.activeElement);
      if (e.key === "ArrowDown") move(i + 1);
      else if (e.key === "ArrowUp") move(i - 1);
      else if (e.key === "Escape") {
        closeMenu();
        found.field.focus();
      } else return;
      e.preventDefault();
    });
    menu.field = found.field;
    menu.onKey = (e) => {
      if (e.key === "ArrowDown" && menu) {
        e.preventDefault();
        move(0);
      } else if (e.key === "Escape") closeMenu();
    };
    found.field.addEventListener("keydown", menu.onKey, true);
  }

  // ---------------------------------------------------------------- VaultX-icoon in het veld

  // Pas na een klik invullen (Invuller ronde 2, 14/12, punt 1): rechts in het veld een klein
  // VaultX-icoon. Een klik erop (of ↓ in het veld) opent het keuzemenu; een klik telt enkel zoals in
  // het keuzemenu (clickProblem). Tot je kiest, staat er niets in de pagina.
  const BADGE_SIZE = 20;
  const BADGE_CSS = `
    button{all:unset;box-sizing:border-box;display:flex;align-items:center;justify-content:center;width:${BADGE_SIZE}px;
      height:${BADGE_SIZE}px;border-radius:5px;background:#2f5bea;cursor:pointer;box-shadow:0 1px 3px rgba(0,0,0,.25)}
    button:hover,button:focus-visible{background:#2449c4;outline:2px solid #9db4ff;outline-offset:1px}
    svg{display:block;width:14px;height:14px}`;
  let badge = null;
  let badgeFrame = 0;

  function badgeIcon() {
    // Een sleutelgat: herkenbaar, zonder bestand uit de extensie (dat de pagina dan kan opvragen).
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("fill", "#fff");
    path.setAttribute("d", "M8 1.5a3.5 3.5 0 0 0-1.6 6.6L5.2 14h5.6L9.6 8.1A3.5 3.5 0 0 0 8 1.5z");
    svg.append(path);
    return svg;
  }

  function placeBadge() {
    if (!badge) return;
    const f = badge.field;
    if (!f.isConnected || !visible(f)) {
      removeBadge();
      return;
    }
    const r = f.getBoundingClientRect();
    const inset = Math.min(8, Math.max(2, (r.height - BADGE_SIZE) / 2));
    place(badge, { left: r.right - BADGE_SIZE - inset, top: r.top + (r.height - BADGE_SIZE) / 2 });
  }

  function moveBadge() {
    cancelAnimationFrame(badgeFrame);
    badgeFrame = requestAnimationFrame(placeBadge);
  }

  function removeBadge() {
    if (!badge) return;
    unguard(badge);
    badge.el.remove();
    badge.field.removeEventListener("keydown", badge.onKey, true);
    window.removeEventListener("scroll", moveBadge, true);
    window.removeEventListener("resize", moveBadge);
    badge = null;
  }

  function showBadge(found, answer) {
    removeBadge();
    if (!answer.items || !answer.items.length) return;
    const ui = host(BADGE_CSS);
    badge = ui;
    ui.field = found.field;
    const open = (focus) => showMenu(found, answer.items, { offerAuto: answer.offerAuto === true, focus });
    const b = document.createElement("button");
    b.type = "button";
    b.title = t("VaultX: login kiezen");
    b.setAttribute("aria-label", t("VaultX: login kiezen"));
    b.append(badgeIcon());
    b.onclick = (e) => {
      // Het icoon opent enkel het menu (dat kijkt elke klik zelf na). Te vroeg of nep: niets.
      // Verborgen of bedekt: toch openen, bovenaan in de top layer, zodat de uitleg in het menu
      // zichtbaar wordt in plaats van een klik die stil niets doet.
      const problem = clickProblem(ui, e);
      if (problem === "nep" || problem === "vroeg") return;
      if (menu) closeMenu();
      else open(false);
    };
    ui.shadow.append(b);
    ui.onKey = (e) => {
      if (e.key === "ArrowDown" && !menu && !e.altKey && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        open(true);
      }
    };
    found.field.addEventListener("keydown", ui.onKey, true);
    window.addEventListener("scroll", moveBadge, true);
    window.addEventListener("resize", moveBadge);
    placeBadge();
  }

  function showBanner(item) {
    const b = host(`.b{font:13px/1.4 system-ui,sans-serif;background:#fff4e5;color:#5a3b00;border:1px solid #f0b55a;
      border-radius:8px;padding:10px 12px;box-shadow:0 6px 24px rgba(0,0,0,.15);max-width:360px}
      .t{font-weight:600}.x{all:unset;float:right;cursor:pointer;margin-left:8px}`);
    // Voor schermlezers (en de test): de melding zonder itemnaam op het element zelf.
    b.el.setAttribute("role", "alert");
    b.el.setAttribute("aria-label", t("VaultX: inloggen lukte niet. Wachtwoord klopt niet meer?"));
    place(b, { top: 12, right: 12 });
    const div = document.createElement("div");
    div.className = "b";
    const x = document.createElement("button");
    x.className = "x";
    x.textContent = "×";
    const close = () => {
      unguard(b);
      b.el.remove();
    };
    x.onclick = close;
    const title = document.createElement("div");
    title.className = "t";
    title.textContent = t("VaultX: inloggen lukte niet");
    const p = document.createElement("div");
    p.textContent = item
      ? t("\"{name}\": wachtwoord klopt niet meer? VaultX probeert het niet opnieuw. Pas het item aan in je kluis.", { name: item.name })
      : t("Wachtwoord klopt niet meer? VaultX probeert het niet opnieuw. Pas het item aan in je kluis.");
    div.append(x, title, p);
    b.shadow.append(div);
    setTimeout(close, 30000);
  }


  // ---------------------------------------------------------------- "Alles kopiëren"

  // Het popupvenster zette gebruikersnaam, wachtwoord en verificatiecode klaar om na elkaar te
  // plakken (bg/kluis.js). De achtergrond hoort enkel dát er in een veld geplakt werd en hoeveel
  // tekens (om te zien of het was wat klaarstond), nooit wat. Iets anders kopiëren of knippen in
  // een pagina stopt de rij; dat blijft dan op het klembord staan.
  function pasteTarget(e) {
    const el = e.composedPath()[0];
    if (!el || el.nodeType !== 1) return false;
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") return !el.readOnly && !el.disabled;
    return el.isContentEditable === true;
  }

  document.addEventListener("paste", (e) => {
    if (!e.isTrusted || !pasteTarget(e)) return;
    let text = "";
    try {
      text = e.clipboardData ? e.clipboardData.getData("text/plain") : "";
    } catch {
      return;
    }
    send({ type: "vx-pasted", length: String(text || "").replace(/\r/g, "").length });
  }, true);
  for (const type of ["copy", "cut"]) {
    document.addEventListener(type, (e) => {
      if (e.isTrusted) send({ type: "vx-page-copy" });
    }, true);
  }

  /** Wat er nu klaarstaat om te plakken (enkel in het hoofdframe, zonder knoppen). */
  let queueToast = null;
  function showQueueToast(text) {
    if (queueToast) {
      clearTimeout(queueToast.timer);
      unguard(queueToast.ui);
      queueToast.ui.el.remove();
    }
    const ui = host(`.b{font:13px/1.4 system-ui,sans-serif;background:#1f2933;color:#fff;border-radius:8px;
      padding:8px 12px;box-shadow:0 6px 24px rgba(0,0,0,.2);max-width:360px}`);
    ui.el.setAttribute("role", "status");
    ui.el.setAttribute("aria-label", text);
    place(ui, { bottom: 16, right: 16 });
    const div = document.createElement("div");
    div.className = "b";
    div.textContent = text;
    ui.shadow.append(div);
    const done = () => {
      unguard(ui);
      ui.el.remove();
      if (queueToast && queueToast.ui === ui) queueToast = null;
    };
    queueToast = { ui, timer: setTimeout(done, 2500) };
  }

  // ---------------------------------------------------------------- meldingen met knoppen
  //
  // Rechtsonder een kleine melding met knoppen (bg/gezondheid.js: gelekt, zwak of hergebruikt
  // wachtwoord; bg/phishing.js: een kluiswachtwoord op een andere site). Enkel in het hoofdframe,
  // nooit een wachtwoord, en enkel een echte klik telt (zoals bij Opslaan in VaultX?). Wat een knop
  // doet, beslist de achtergrond (vx-notice-action met de naam van de knop).
  let notice = null;
  function closeNotice() {
    if (!notice) return;
    clearTimeout(notice.timer);
    unguard(notice.ui);
    notice.ui.el.remove();
    notice = null;
  }

  function showNotice(msg) {
    if (window !== window.top || !document.documentElement) return;
    // Dezelfde melding nog eens (bv. na het laden van de volgende pagina): enkel het nieuwe id, niet
    // opnieuw tekenen. Anders telt een klik net na het hertekenen niet (de eerste halve seconde).
    const key = JSON.stringify([msg.title, msg.text, msg.tone, msg.buttons]);
    if (notice && notice.key === key && notice.ui.el.isConnected) {
      notice.id = String(msg.id || "");
      return;
    }
    closeNotice();
    const warn = msg.tone === "danger" ? "#b42318" : "#b54708";
    const ui = host(`${PROMPT_CSS}.box{width:330px}.head{background:${warn}}`);
    ui.el.setAttribute("role", msg.tone === "danger" ? "alertdialog" : "status");
    ui.el.setAttribute("aria-label", String(msg.text || ""));
    place(ui, { bottom: 16, right: 16 });
    const make = (tag, cls, text) => {
      const el = document.createElement(tag);
      if (cls) el.className = cls;
      if (text != null) el.textContent = text;
      return el;
    };
    const act = (action) =>
      ext.runtime.sendMessage({ type: "vx-notice-action", id: notice?.id || "", action }).catch(() => undefined);
    const box = make("div", "box");
    const head = make("div", "head");
    const x = make("button", "x", "×");
    x.type = "button";
    x.title = String(msg.close || "");
    x.setAttribute("aria-label", x.title);
    head.append(make("span", "t", String(msg.title || "VaultX")), x);
    const body = make("div", "body");
    const note = make("p", "msg");
    note.hidden = true;
    const row = make("div", "row");
    for (const b of Array.isArray(msg.buttons) ? msg.buttons.slice(0, 3) : []) {
      const btn = make("button", b.primary ? "b p" : "b", String(b.label || ""));
      btn.type = "button";
      btn.addEventListener("click", (e) => {
        const problem = clickProblem(ui, e);
        if (problem) {
          if (problem === "verborgen") {
            note.textContent = t("Klik genegeerd: de pagina bedekt of verbergt deze vraag. Gebruik het VaultX-icoon in de werkbalk.");
            note.hidden = false;
          }
          return;
        }
        act(String(b.action || ""));
        closeNotice();
      });
      row.append(btn);
    }
    body.append(make("p", "who", String(msg.text || "")), note, row);
    box.append(head, body);
    ui.shadow.append(box);
    x.addEventListener("click", (e) => {
      if (!e.isTrusted) return;
      act("close");
      closeNotice();
    });
    notice = { ui, key, id: String(msg.id || ""), timer: msg.tone === "danger" ? 0 : setTimeout(closeNotice, 20000) };
  }

  // Een wachtwoord dat je zelf typte (niet door de Invuller ingevuld): de achtergrond kijkt of het
  // bij een item van een andere site hoort (bg/phishing.js). Bij het verlaten van het veld, zodat
  // de waarschuwing er staat voor je verstuurt; bij het versturen nog eens via vx-submitted.
  const typedSeen = new WeakMap();
  document.addEventListener("change", (e) => {
    if (!e.isTrusted) return;
    const el = e.composedPath()[0];
    if (!(el instanceof HTMLInputElement) || el.type !== "password") return;
    const v = el.value;
    if (!v || v.length < 4 || v.length > 2048 || typedSeen.get(el) === v) return;
    typedSeen.set(el, v);
    send({ type: "vx-typed-password", password: v }).catch(() => undefined);
  }, true);

  // ---------------------------------------------------------------- login opslaan of bijwerken

  /** Zichtbaar op het scherm (ook als de pagina het veld tijdens het versturen uitschakelt). */
  function shown(el) {
    if (!el.isConnected || el.type === "hidden") return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const st = getComputedStyle(el);
    return st.visibility !== "hidden" && st.display !== "none";
  }

  function formOf(el) {
    if (!el || !el.closest) return null;
    return el.form || el.closest("form");
  }

  /**
   * Wat er bij het versturen in de velden staat. Eén wachtwoordveld: een login (of een nieuw
   * wachtwoord bij autocomplete="new-password"); twee of drie: registreren (nieuw + bevestigen)
   * of het wachtwoord wijzigen (oud, nieuw, bevestigen). Zonder wachtwoordveld: de gebruikersnaam
   * van de eerste stap van een login in twee stappen.
   */
  function snapshot(origin) {
    const scope = formOf(origin);
    const inScope = (el) => !scope || el.form === scope || scope.contains(el);
    const all = deepAll(document, "input[type=password]").filter((el) => inScope(el) && shown(el));
    const filled = all.filter((el) => el.value);
    if (!filled.length) {
      if (all.length) return null;
      const user = textInputs().filter(inScope).find((el) => isUsernameField(el) && el.value);
      return user ? { stage: "username", username: user.value } : null;
    }
    const userEl = precedingUserField(filled[0], textInputs().filter((e) => !isOtp(e)));
    const username = userEl ? userEl.value : "";
    const v = filled.map((el) => el.value);
    const fields = filled; // enkel voor deze pagina (watchLogin), niet in het bericht
    if (filled.length === 1) {
      return (filled[0].getAttribute("autocomplete") || "") === "new-password"
        ? { stage: "password", username, password: "", newPassword: v[0], fields }
        : { stage: "password", username, password: v[0], fields };
    }
    if (filled.length === 2) {
      return v[0] === v[1]
        ? { stage: "password", username, password: "", newPassword: v[0], fields }
        : { stage: "password", username, password: v[0], newPassword: v[1], fields };
    }
    if (filled.length === 3 && v[1] === v[2]) return { stage: "password", username, password: v[0], newPassword: v[1], fields };
    return null;
  }

  let lastReport = { sig: "", at: 0 };
  function report(origin) {
    let snap = null;
    try {
      snap = snapshot(origin);
    } catch {
      snap = null;
    }
    if (!snap) return;
    const { fields, ...data } = snap;
    const sig = JSON.stringify(data);
    if (sig === lastReport.sig && Date.now() - lastReport.at < 3000) return;
    lastReport = { sig, at: Date.now() };
    send({ type: "vx-submitted", ...data }).then((answer) => {
      // Een voorstel: blijft deze pagina staan (een app zonder nieuwe pagina), dan kijken of het
      // loginformulier verdwijnt. Gaat de pagina weg, dan vraagt de volgende pagina het zelf.
      if (answer && answer.proposal && fields) watchLogin(fields);
    });
  }

  const BUTTONS = "button, input[type=submit], input[type=button], input[type=image], [role=button]";
  // Enkel wat de gebruiker zelf doet (isTrusted): de extensie drukt zelf ook op Enter.
  document.addEventListener("submit", (e) => report(e.target), true);
  document.addEventListener("keydown", (e) => {
    if (!e.isTrusted || e.key !== "Enter" || e.isComposing) return;
    const el = e.composedPath()[0];
    if (el instanceof HTMLInputElement && (el.type === "password" || isUsernameField(el))) report(el);
  }, true);
  document.addEventListener("click", (e) => {
    if (!e.isTrusted) return;
    const el = e.composedPath().find((x) => x instanceof Element && x.matches(BUTTONS));
    if (!el) return;
    const label = (el.textContent || el.value || el.getAttribute("aria-label") || "").trim();
    if (el.type === "submit" || SUBMIT_TEXT.test(label)) report(el);
  }, true);

  // ---------------------------------------------------------------- kaarten en identiteiten

  const SKIP_TYPES = new Set(["hidden", "password", "checkbox", "radio", "submit", "button", "file", "image", "reset", "range", "color"]);

  function labelText(el) {
    const l = el.labels && el.labels[0];
    if (l) {
      const c = l.cloneNode(true);
      for (const x of c.querySelectorAll("select, input, textarea")) x.remove();
      return c.textContent.trim();
    }
    const by = el.getAttribute("aria-labelledby");
    const root = el.getRootNode();
    if (by && root.getElementById) return by.split(/\s+/).map((id) => root.getElementById(id)?.textContent || "").join(" ").trim();
    return "";
  }

  function fillFields(kind, values) {
    const fill = globalThis.VXFormFill;
    if (!fill) return 0;
    const els = deepAll(document, "input, select, textarea").filter(
      (el) => visible(el) && !(el.tagName === "INPUT" && SKIP_TYPES.has((el.getAttribute("type") || "").toLowerCase())),
    );
    const descs = els.map((el) => ({
      tag: el.tagName.toLowerCase(),
      type: (el.getAttribute("type") || "").toLowerCase(),
      autocomplete: el.getAttribute("autocomplete") || "",
      hints: [el.name, el.id, labelText(el), el.placeholder, el.getAttribute("aria-label"), el.title].filter(Boolean),
      maxLength: el.maxLength > 0 ? el.maxLength : 0,
      options: el.tagName === "SELECT" ? [...el.options].map((o) => ({ value: o.value, text: o.text })) : undefined,
    }));
    const todo = fill.plan(descs, kind, values);
    for (const { index, value } of todo) {
      const el = els[index];
      if (el.tagName === "SELECT") {
        el.value = value;
        el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
        el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
      } else {
        setValue(el, value);
      }
    }
    return todo.length;
  }

  /** Het veld met de cursor, als het een tekst- of wachtwoordveld is. */
  function focusedField() {
    if (!document.hasFocus()) return null;
    let el = document.activeElement;
    while (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
    const ok = (el instanceof HTMLInputElement && ["", "text", "password", "email", "search"].includes((el.getAttribute("type") || "").toLowerCase())) ||
      el instanceof HTMLTextAreaElement;
    return ok && !el.readOnly && !el.disabled ? el : null;
  }

  /** maxlength, minlength, pattern en passwordrules van het veld met de cursor (enkel tekst, geen waarde). */
  function focusedFieldRules() {
    const el = focusedField();
    if (!el) return null;
    const attr = (n) => String(el.getAttribute(n) || "").slice(0, 1000);
    return {
      maxLength: el.maxLength > 0 ? el.maxLength : 0,
      minLength: el.minLength > 0 ? el.minLength : 0,
      pattern: el instanceof HTMLInputElement ? attr("pattern") : "",
      passwordrules: attr("passwordrules"),
      password: el instanceof HTMLInputElement && el.type === "password",
    };
  }

  /** Een gegenereerd wachtwoord in het veld met de cursor (en een leeg bevestigingsveld erna). */
  function insertValue(value) {
    const el = focusedField();
    if (!el) return;
    setValue(el, value);
    if (el.type === "password") {
      const next = deepAll(el.form || document, "input[type=password]")
        .filter((x) => x !== el && !x.value && visible(x))
        .find((x) => el.compareDocumentPosition(x) & Node.DOCUMENT_POSITION_FOLLOWING);
      if (next) setValue(next, value);
    }
  }

  // ---------------------------------------------------------------- opslaan in VaultX? (in de pagina)

  // Zoals de Bitwarden-extensie: na een geslaagde login met iets dat nog niet in de kluis staat,
  // rechtsboven "Opslaan in VaultX?" (Opslaan, Niet nu, Nooit voor deze site), of "Wachtwoord
  // bijwerken in VaultX?" bij een ander wachtwoord. Enkel in het hoofdframe, nooit het wachtwoord,
  // neemt de focus niet over, en enkel een echte klik telt (isTrusted). De achtergrond beslist of
  // de vraag mag komen en bewaart; deze pagina toont enkel.
  const PROMPT_CSS = `
    .box{font:13px/1.4 system-ui,sans-serif;background:#fff;color:#1b2333;border:1px solid #c9d2e3;border-radius:10px;
      box-shadow:0 8px 28px rgba(0,0,0,.2);width:340px;max-width:calc(100vw - 24px);overflow:hidden}
    .head{display:flex;align-items:center;gap:8px;padding:8px 8px 8px 12px;background:#2f5bea;color:#fff;font-weight:600}
    .head .t{flex:1}
    .x{all:unset;cursor:pointer;padding:0 6px;font-size:18px;line-height:1;color:#fff;border-radius:4px}
    .x:focus-visible{outline:2px solid #fff}
    .body{padding:10px 12px 12px}
    .who{margin:0 0 10px;overflow-wrap:anywhere}
    .msg{margin:0 0 10px;color:#8a4b00}
    .msg.ok{color:#05603a;font-weight:600}
    .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
    button.b{all:unset;box-sizing:border-box;cursor:pointer;padding:6px 12px;border-radius:6px;border:1px solid #c9d2e3;
      background:#fff;color:#1b2333;font-weight:600}
    button.b:hover{background:#eef3ff}
    button.b:focus-visible{outline:2px solid #2f5bea;outline-offset:1px}
    button.p{background:#2f5bea;border-color:#2f5bea;color:#fff}
    button.p:hover{background:#2449c7}
    button.l{border-color:transparent;background:transparent;color:#2f5bea;font-weight:400;padding:6px 4px;text-decoration:underline}
    button.l:hover{background:transparent}
    button.b[disabled]{opacity:.6;cursor:default}`;
  const PROMPT_DONE_MS = 4000; // "Opgeslagen in VaultX"
  const PROMPT_INFO_MS = 12000; // een uitleg (via het icoon, verlopen …): langer om te lezen
  const PROMPT_RECHECK_MS = 3000;
  let savePrompt = null; // { el, id, state: "open" | "busy" | "done", shownAt }

  function closeSavePrompt() {
    if (savePrompt) {
      unguard(savePrompt.ui);
      savePrompt.el.remove();
    }
    savePrompt = null;
  }

  function promptText(view) {
    const user = view.username || "";
    if (view.kind === "update") {
      if (!view.itemName) return t("Nieuw wachtwoord voor {host}", { host: view.host });
      return user
        ? t("Nieuw wachtwoord voor \"{name}\" ({user})", { name: view.itemName, user })
        : t("Nieuw wachtwoord voor \"{name}\"", { name: view.itemName });
    }
    return user ? t("{user} op {host}", { user, host: view.host }) : t("Login voor {host}", { host: view.host });
  }

  function showSavePrompt(view) {
    if (!view || !view.id || window !== window.top || !document.documentElement) return;
    if (savePrompt && savePrompt.id === view.id) return; // staat er al
    closeSavePrompt();
    const update = view.kind === "update";
    const ui = host(PROMPT_CSS);
    const me = { el: ui.el, ui, id: view.id, state: "open", shownAt: Date.now() };
    savePrompt = me;
    // Voor schermlezers (en de test): wat er gevraagd wordt, op het element zelf.
    ui.el.setAttribute("role", "dialog");
    ui.el.setAttribute("aria-label", update ? t("VaultX: wachtwoord bijwerken?") : t("VaultX: login opslaan?"));
    place(ui, { top: 12, right: 12 });
    const make = (tag, cls, text) => {
      const el = document.createElement(tag);
      if (cls) el.className = cls;
      if (text != null) el.textContent = text;
      return el;
    };
    const box = make("div", "box");
    const head = make("div", "head");
    const x = make("button", "x", "×");
    x.type = "button";
    x.title = t("Niet nu");
    x.setAttribute("aria-label", t("Niet nu"));
    head.append(make("span", "t", update ? t("Wachtwoord bijwerken in VaultX?") : t("Opslaan in VaultX?")), x);
    const body = make("div", "body");
    const msg = make("p", "msg");
    msg.setAttribute("role", "status");
    msg.hidden = true;
    const row = make("div", "row");
    const buttons = [x];
    const button = (cls, text, choice) => {
      const b = make("button", `b ${cls}`.trim(), text);
      b.type = "button";
      b.addEventListener("click", (e) => {
        const problem = clickProblem(ui, e);
        if (!problem) answer(choice);
        else if (problem === "verborgen" && me.state === "open") say(t("Klik genegeerd: de pagina bedekt of verbergt deze vraag. Gebruik het VaultX-icoon in de werkbalk."), false);
      });
      buttons.push(b);
      row.append(b);
    };
    button("p", update ? t("Bijwerken") : t("Opslaan"), "save");
    button("", t("Niet nu"), "later");
    if (!update) button("l", t("Nooit voor deze site"), "never");
    x.addEventListener("click", (e) => {
      if (!e.isTrusted) return;
      if (me.state === "done") closeSavePrompt();
      else answer("later");
    });
    box.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || !e.isTrusted) return;
      e.preventDefault();
      answer("later");
    });
    body.append(make("p", "who", promptText(view)), msg, row);
    box.append(head, body);
    ui.shadow.append(box);

    const say = (text, ok) => {
      msg.textContent = text;
      msg.className = ok ? "msg ok" : "msg";
      msg.hidden = false;
    };
    const finish = (text, ok) => {
      me.state = "done";
      row.remove();
      x.disabled = false; // × sluit nu enkel nog
      say(text, ok);
      setTimeout(() => {
        if (savePrompt === me) closeSavePrompt();
      }, ok ? PROMPT_DONE_MS : PROMPT_INFO_MS);
    };
    async function answer(choice) {
      if (me.state !== "open") return;
      me.state = "busy";
      for (const b of buttons) b.disabled = true;
      const r = await send({ type: "vx-save-prompt-answer", id: view.id, choice });
      if (savePrompt !== me) return;
      if (r && r.saved) return finish(update ? t("Bijgewerkt in VaultX") : t("Opgeslagen in VaultX"), true);
      if (r && r.needPopup) return finish(t("Dit item vraagt eerst je master password. Werk het bij via het VaultX-icoon in de werkbalk."), false);
      if (r && r.gone) return finish(t("Dit voorstel is verlopen"), false);
      if (r && r.status === 423) return finish(t("De kluis is vergrendeld. Ontgrendel ze via het VaultX-icoon in de werkbalk; daar staat de vraag ook."), false);
      if (r && r.ok) return closeSavePrompt();
      // Fout (VaultX onbereikbaar ...): de knoppen blijven, opnieuw proberen kan.
      me.state = "open";
      for (const b of buttons) b.disabled = false;
      say(t("Lukte niet: {error}", { error: (r && r.error) || t("geen antwoord van de extensie") }), false);
    }
  }

  /** Mag de vraag komen? Het hoofdframe vraagt het na het laden, en kort daarna nog eens. */
  async function askSavePrompt() {
    let found = null;
    try {
      found = detect();
    } catch {
      found = null;
    }
    const open = savePrompt && savePrompt.state === "open" ? savePrompt.id : null;
    const r = await send({ type: "vx-save-prompt-get", login: found?.stage === "password", otp: found?.stage === "totp" });
    if (r && r.lang && i18n) i18n.setLang(r.lang);
    if (r && r.view) showSavePrompt(r.view);
    else if (open && savePrompt && savePrompt.id === open && savePrompt.state === "open") closeSavePrompt();
  }

  // Verschijnt het loginformulier kort na de vraag toch (een app die het later tekent), dan lukte
  // de login niet: nog eens vragen, de achtergrond zegt dan nee en de vraag gaat weg.
  function recheckSavePrompt() {
    if (!savePrompt || savePrompt.state !== "open" || Date.now() - savePrompt.shownAt > PROMPT_RECHECK_MS) return;
    let found = null;
    try {
      found = detect();
    } catch {
      found = null;
    }
    if (found && found.stage === "password") askSavePrompt();
  }

  // Een app zonder nieuwe pagina (SPA): na het versturen verdwijnt het loginformulier. Zijn de
  // velden even weg, zonder een nieuw loginformulier of een veld voor een code, dan lukte de login.
  const WATCH_MS = 15000;
  const WATCH_MAX_MS = 3 * 60_000; // met een tweestapscode tussenin
  const WATCH_STEP_MS = 400;
  const WATCH_SETTLE_MS = 1200;
  let watcher = null;
  function watchLogin(fields) {
    clearInterval(watcher);
    const start = Date.now();
    let until = start + WATCH_MS;
    let since = 0;
    watcher = setInterval(() => {
      const now = Date.now();
      if (now > until) {
        clearInterval(watcher);
        watcher = null;
        return;
      }
      let found = null;
      try {
        found = detect();
      } catch {
        found = null;
      }
      if (found && found.stage === "totp") until = Math.min(start + WATCH_MAX_MS, now + WATCH_MS);
      const gone = fields.every((el) => !shown(el));
      if (!gone || (found && (found.stage === "password" || found.stage === "totp"))) {
        since = 0;
        return;
      }
      if (!since) since = now;
      if (now - since < WATCH_SETTLE_MS) return;
      clearInterval(watcher);
      watcher = null;
      send({ type: "vx-login-done" });
    }, WATCH_STEP_MS);
  }

  // ---------------------------------------------------------------- starten

  let timer = null;
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      placeBadge();
      ask(false);
      recheckSavePrompt();
    }, 300);
  }

  ext.runtime.onMessage.addListener((msg, sender, reply) => {
    if (msg?.type === "vx-fill-now") {
      const found = detect();
      if (found) handled.delete(found.field);
      ask(true, true);
    } else if (msg?.type === "vx-fill-fields" && (msg.kind === "card" || msg.kind === "identity")) {
      let filled = 0;
      try {
        filled = fillFields(msg.kind, msg.values || {});
      } catch {
        filled = 0;
      }
      reply({ filled });
    } else if (msg?.type === "vx-field-rules") {
      // Wat het veld met de cursor aanvaardt, voor de generator. Enkel het frame met de focus
      // antwoordt; de andere zwijgen (dan wint het juiste frame).
      const rules = focusedFieldRules();
      if (rules) reply(rules);
    } else if (msg?.type === "vx-insert" && typeof msg.value === "string") {
      insertValue(msg.value);
    } else if (msg?.type === "vx-save-prompt" && msg.view && window === window.top) {
      if (msg.lang && i18n) i18n.setLang(msg.lang);
      showSavePrompt(msg.view);
    } else if (msg?.type === "vx-notice" && typeof msg.text === "string" && window === window.top) {
      showNotice(msg);
    } else if (msg?.type === "vx-queue-toast" && typeof msg.text === "string" && window === window.top) {
      showQueueToast(msg.text);
    } else if (msg?.type === "vx-save-prompt-close" && window === window.top) {
      // Beantwoord in het popupvenster (of verlopen). Niet als je hier net zelf antwoordde.
      if (savePrompt && savePrompt.state === "open") closeSavePrompt();
    }
  });

  // De pagina Browserextensies van VaultX vraagt of de extensie er is en welke versie. De
  // achtergrond antwoordt enkel op het adres van VaultX dat in de extensie staat (andere sites
  // zien niets), en enkel in het hoofdframe.
  if (window === window.top) {
    window.addEventListener("message", (e) => {
      if (e.source !== window || e.data?.type !== "vaultx-invuller-ping") return;
      ext.runtime.sendMessage({ type: "vx-hello" }).then((r) => {
        if (r?.version) window.postMessage({ type: "vaultx-invuller-pong", version: r.version, browser: r.browser, profile: r.profile }, location.origin);
      }, () => undefined);
    });
  }

  document.addEventListener("pointerdown", (e) => {
    const path = e.composedPath();
    if (menu && !path.includes(menu.el) && !(badge && path.includes(badge.el))) closeMenu();
  }, true);
  new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["type", "style", "class", "hidden"] });
  schedule();
  // Net ingelogd? Even wachten: een app tekent een (fout)formulier soms pas na het laden.
  if (window === window.top) setTimeout(askSavePrompt, 700);
})();
