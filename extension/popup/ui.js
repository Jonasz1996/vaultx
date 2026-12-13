// Popupvenster van VaultX Invuller: gedeelde bouwstenen (elementen, iconen, kopiëren, dialogen).
// De andere scripts in popup/ hangen hun schermen aan window.VXP; popup.js start het geheel.
(function () {
  "use strict";
  const ext = globalThis.browser ?? globalThis.chrome;
  const { t, tn, nl } = VXI18n;
  const VXP = (window.VXP = window.VXP || { views: {} });

  /** Bericht naar de achtergrond; een fout komt terug als Error (met status). */
  async function call(type, extra = {}) {
    const res = await ext.runtime.sendMessage({ type, ...extra });
    if (res && res.error) {
      const err = new Error(res.error);
      err.status = res.status;
      // Intussen vergrendeld (time-out): terug naar het ontgrendelscherm.
      if (res.status === 423 && VXP.refresh) setTimeout(() => VXP.refresh(), 0);
      throw err;
    }
    return res;
  }

  const SVG = "http://www.w3.org/2000/svg";

  function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "class") el.className = v;
      else if (k === "value" && (tag === "input" || tag === "textarea" || tag === "select")) el.value = v;
      else if (k === "checked" && tag === "input") el.checked = Boolean(v);
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, v);
    }
    for (const c of children.flat(Infinity)) if (c != null && c !== false) el.append(c);
    return el;
  }

  // Eenvoudige lijniconen (24x24, eigen tekening).
  const ICONS = {
    lock: "M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 7 0v3",
    unlock: "M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 6.8-1.2",
    popout: "M14 4h6v6 M20 4l-9 9 M18 14v6H4V6h6",
    sync: "M20 11a8 8 0 0 0-14.3-4.6L4 8 M4 4v4h4 M4 13a8 8 0 0 0 14.3 4.6L20 16 M20 20v-4h-4",
    search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13z M15.2 15.2 20 20",
    star: "M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8-5.2-2.8-5.2 2.8 1-5.8-4.3-4.1 5.9-.8z",
    copy: "M9 9h11v11H9z M5 15H4V4h11v1",
    copyall: "M9 9h11v11H9z M5 15H4V4h11v1 M12 12.5h5 M12 16.5h5",
    eye: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
    eyeoff: "M3 3l18 18 M10.6 5.6A9.9 9.9 0 0 1 12 5.5c6 0 9.5 6.5 9.5 6.5a17 17 0 0 1-3 3.7 M6.4 7.4A16.8 16.8 0 0 0 2.5 12S6 18.5 12 18.5a9.6 9.6 0 0 0 4.3-1 M9.9 9.9a3 3 0 0 0 4.2 4.2",
    external: "M14 4h6v6 M20 4l-8 8 M18 13v7H4V6h7",
    plus: "M12 5v14 M5 12h14",
    edit: "M4 20h4L19 9l-4-4L4 16z M13.5 6.5l4 4",
    trash: "M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v6 M14 11v6",
    archive: "M3 4h18v4H3z M5 8v12h14V8 M10 12h4",
    restore: "M4 12a8 8 0 1 0 2.3-5.6L4 8.5 M4 4v4.5h4.5",
    folder: "M3 6h6l2 2h10v11H3z",
    key: "M14.5 13.5a5 5 0 1 0-4-4L3 17v3h3v-2h2v-2h2z M16.5 7.5h.01",
    card: "M3 6h18v12H3z M3 10h18 M6 15h4",
    id: "M4 5h16v14H4z M9 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M6 16c.5-2 1.8-3 3-3s2.5 1 3 3 M14 9h4 M14 13h4",
    note: "M6 3h9l4 4v14H6z M15 3v4h4 M9 12h7 M9 16h7",
    ssh: "M4 5h16v14H4z M7 10l3 2-3 2 M12 15h5",
    globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M3 12h18 M12 3c2.5 2.5 3.5 5.5 3.5 9s-1 6.5-3.5 9c-2.5-2.5-3.5-5.5-3.5-9s1-6.5 3.5-9z",
    dice: "M5 5h14v14H5z M9 9h.01 M15 9h.01 M12 12h.01 M9 15h.01 M15 15h.01",
    gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M19.4 13.5l1.6 1.2-2 3.4-1.9-.7a7 7 0 0 1-2 1.2L14.8 21h-4l-.3-2.4a7 7 0 0 1-2-1.2l-1.9.7-2-3.4 1.6-1.2a7 7 0 0 1 0-2.6L4.6 9.7l2-3.4 1.9.7a7 7 0 0 1 2-1.2L10.8 3h4l.3 2.4a7 7 0 0 1 2 1.2l1.9-.7 2 3.4-1.6 1.2a7 7 0 0 1 0 2.6z",
    tab: "M3 5h18v14H3z M3 9h18 M6 7h.01 M9 7h.01",
    vault: "M4 4h16v16H4z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M12 9V7 M12 17v-2 M9 12H7 M17 12h-2",
    back: "M15 5l-7 7 7 7",
    chevron: "M9 5l7 7-7 7",
    download: "M12 4v11 M7 10l5 5 5-5 M4 20h16",
    upload: "M12 16V5 M7 10l5-5 5 5 M4 20h16",
    clip: "M20 11.5l-8 8a5 5 0 0 1-7-7l8.5-8.5a3.3 3.3 0 0 1 4.7 4.7L9.7 17a1.7 1.7 0 0 1-2.4-2.4L15 7",
    check: "M5 12.5l4.5 4.5L19 7.5",
    x: "M6 6l12 12 M18 6L6 18",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 7v5l3 2",
    send: "M21 3L3 10.5l7 2.5 2.5 7z M21 3l-11 10",
    filter: "M4 5h16l-6 7.5V19l-4 1.5v-8z",
    share: "M8 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M22 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M22 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M7.6 10.6l8.8-3.5 M7.6 13.4l8.8 3.5",
    user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M4 21c1-4 4-6 8-6s7 2 8 6",
    fill: "M4 12h11 M11 8l4 4-4 4 M19 4v16",
    history: "M4 12a8 8 0 1 0 2.3-5.6L4 8.5 M4 4v4.5h4.5 M12 8v4l3 2",
  };

  function icon(name, size = 18) {
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("class", "icon");
    for (const d of (ICONS[name] || ICONS.note).split(/ (?=M)/)) {
      const p = document.createElementNS(SVG, "path");
      p.setAttribute("d", d);
      svg.append(p);
    }
    return svg;
  }

  /** Knop met enkel een icoon (de naam voor schermlezers en als tooltip). */
  function iconButton(name, label, onclick, extra = {}) {
    const { class: cls, ...rest } = extra;
    return h("button", { type: "button", title: label, "aria-label": label, onclick, ...rest, class: `icon-btn ${cls || ""}`.trim() }, icon(name));
  }

  // ---------------------------------------------------------------- meldingen

  let toastTimer = null;
  function toast(text, kind = "ok") {
    let box = document.getElementById("toast");
    if (!box) {
      box = h("div", { id: "toast", role: "status", "aria-live": "polite" });
      document.body.append(box);
    }
    box.textContent = text;
    box.className = `toast show ${kind}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      box.className = "toast";
    }, 2200);
  }

  function errorBox() {
    return h("p", { class: "error", role: "alert", hidden: true });
  }

  function showError(box, err) {
    box.textContent = err ? err.message || String(err) : "";
    box.hidden = !err;
  }

  // ---------------------------------------------------------------- kopiëren

  /** Naar het klembord; de achtergrond maakt het daarna leeg (Instellingen > Klembord leegmaken). */
  async function copy(text, what) {
    try {
      await navigator.clipboard.writeText(String(text ?? ""));
    } catch {
      const area = h("textarea", { class: "offscreen" });
      area.value = String(text ?? "");
      document.body.append(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    call("vx-copied").catch(() => undefined);
    toast(what ? t("{what} gekopieerd", { what }) : t("Gekopieerd"));
  }

  /** Eén veld van een login kopiëren (lijst, Tab). Een verificatiecode pas op het moment zelf. */
  async function copyField(id, which) {
    const item = await loadItem(id);
    if (!item) return undefined;
    if (which === "username") return copy(item.login.username, t("Gebruikersnaam"));
    if (which === "password") return copy(item.login.password, t("Wachtwoord"));
    const code = await VXTotp.totpCode(item.login.totp);
    if (code) return copy(code.code, t("Verificatiecode"));
    return undefined;
  }

  const COPY_KIND_NAMES = { username: nl("gebruikersnaam"), password: nl("wachtwoord"), totp: nl("verificatiecode") };

  /** "Alles kopiëren" heeft zin vanaf twee van gebruikersnaam, wachtwoord en verificatiecode. */
  const canCopyAll = (i) => [i.username, i.hasPassword, i.hasTotp].filter(Boolean).length >= 2;

  /**
   * "Alles kopiëren": gebruikersnaam, wachtwoord en verificatiecode na elkaar op het klembord
   * (lib/copyqueue.js, bg/kluis.js). De eerste staat er meteen; elke plak in een veld van een
   * webpagina zet de volgende klaar. Na de laatste, of na een minuut, is het klembord weer leeg.
   */
  async function copyAll(id, opened = null) {
    const item = opened || (await loadItem(id));
    if (!item || item.type !== 1) return;
    if (!item.viewPassword) {
      toast(t("Je mag het wachtwoord van dit item niet zien (gedeelde kluis), wel invullen."), "err");
      return;
    }
    try {
      const r = await call("vx-copy-queue", { steps: VXCopyQueue.stepsFor(item.login) });
      const list = r.kinds.map((k) => t(COPY_KIND_NAMES[k])).join(", ");
      toast(t("Plak {n}× na elkaar in de pagina: {list}", { n: r.kinds.length, list }));
    } catch (err) {
      toast(err.message || String(err), "err");
    }
  }

  // ---------------------------------------------------------------- datums

  function fmtDate(v) {
    if (!v) return "";
    const d = new Date(v);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString(VXI18n.locale(), { dateStyle: "medium", timeStyle: "short" });
  }

  function ago(ts) {
    if (!ts) return t("nog nooit");
    const min = Math.round((Date.now() - ts) / 60000);
    if (min < 1) return t("zonet");
    if (min < 60) return tn(min, "{n} min geleden", "{n} min geleden");
    return fmtDate(ts);
  }

  // ---------------------------------------------------------------- dialogen

  /**
   * Een dialoog boven het scherm (geen window.confirm: dat werkt niet in elk popupvenster).
   * build(close) geeft de inhoud; close(waarde) sluit en lost de belofte op.
   */
  function modal(build, { label } = {}) {
    return new Promise((resolve) => {
      const back = h("div", { class: "modal-back" });
      const box = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": label || "" });
      const close = (value) => {
        back.remove();
        document.removeEventListener("keydown", onKey, true);
        resolve(value);
      };
      const onKey = (e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          close(null);
        }
      };
      document.addEventListener("keydown", onKey, true);
      box.append(build(close));
      back.append(box);
      document.body.append(back);
      const first = box.querySelector("input, textarea, select, button.primary");
      if (first) first.focus();
    });
  }

  function confirmBox({ title, text, ok, danger = false }) {
    return modal(
      (close) =>
        h(
          "div",
          {},
          h("h2", {}, title),
          text ? h("p", {}, text) : null,
          h(
            "div",
            { class: "row end" },
            h("button", { type: "button", onclick: () => close(false) }, t("Annuleren")),
            h("button", { type: "button", class: danger ? "primary danger" : "primary", onclick: () => close(true) }, ok || t("OK")),
          ),
        ),
      { label: title },
    ).then(Boolean);
  }

  /**
   * Master password vragen (item met "opnieuw vragen", exporteren). onPassword(pw) doet het werk;
   * gooit die een fout (fout wachtwoord), dan blijft de dialoog open met de melding.
   */
  function askMasterPassword({ title, text, onPassword }) {
    return modal(
      (close) => {
        const err = errorBox();
        const input = h("input", { type: "password", name: "master", autocomplete: "current-password", required: true, "aria-label": t("Master password") });
        const btn = h("button", { type: "submit", class: "primary" }, t("Bevestigen"));
        const form = h(
          "form",
          {},
          h("h2", {}, title || t("Master password opnieuw")),
          h("p", { class: "small muted" }, text || t("Dit item vraagt je master password opnieuw.")),
          h("label", {}, h("span", {}, t("Master password")), input),
          err,
          h("div", { class: "row end" }, h("button", { type: "button", onclick: () => close(null) }, t("Annuleren")), btn),
        );
        form.addEventListener("submit", async (e) => {
          e.preventDefault();
          btn.disabled = true;
          showError(err, null);
          try {
            close(await onPassword(input.value));
          } catch (ex) {
            showError(err, ex);
            btn.disabled = false;
            input.select();
          }
        });
        return form;
      },
      { label: title || t("Master password opnieuw") },
    );
  }

  /** Een vraag om tekst (map maken of hernoemen). */
  function askText({ title, label, value = "", ok }) {
    return modal(
      (close) => {
        const input = h("input", { type: "text", value, required: true, "aria-label": label });
        const form = h(
          "form",
          {},
          h("h2", {}, title),
          h("label", {}, h("span", {}, label), input),
          h("div", { class: "row end" }, h("button", { type: "button", onclick: () => close(null) }, t("Annuleren")), h("button", { type: "submit", class: "primary" }, ok || t("Opslaan"))),
        );
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          if (input.value.trim()) close(input.value.trim());
        });
        return form;
      },
      { label: title },
    );
  }

  /**
   * Een item openen (vx-item). Vraagt het master password als het item dat wil. Geeft null als je
   * annuleert.
   */
  async function loadItem(id) {
    const r = await call("vx-item", { id });
    if (!r.needPassword) return r.item;
    const item = await askMasterPassword({
      onPassword: async (password) => (await call("vx-item", { id, password })).item,
    });
    return item || null;
  }

  // ---------------------------------------------------------------- velden

  function field(label, input, hint) {
    return h("label", { class: "field" }, h("span", {}, label), input, hint ? h("small", { class: "muted" }, hint) : null);
  }

  function select(options, value, attrs = {}) {
    return h(
      "select",
      attrs,
      options.map(([v, label]) => h("option", { value: String(v), selected: String(v) === String(value) }, label)),
    );
  }

  /** Bytes naar base64 in stukken (grote bijlagen). */
  function bytesToB64(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(bin);
  }

  function b64ToBytes(s) {
    const bin = atob(s);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function download(fileName, bytes, type = "application/octet-stream") {
    const url = URL.createObjectURL(new Blob([bytes], { type }));
    const a = h("a", { href: url, download: fileName || "download" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }

  /**
   * Het tabblad waarvoor het venster werkt. Vanuit de knop in de werkbalk: het actieve tabblad.
   * In een eigen venster of tabblad (popout): het tabblad dat je laatst gebruikte, buiten dit
   * venster zelf (zoals de popout van Bitwarden).
   */
  async function activeTab() {
    const self = ext.tabs.getCurrent ? await Promise.resolve(ext.tabs.getCurrent()).catch(() => null) : null;
    if (!self) {
      const [tab] = await ext.tabs.query({ active: true, lastFocusedWindow: true });
      return tab;
    }
    const win = ext.windows ? await Promise.resolve(ext.windows.getLastFocused({ windowTypes: ["normal"] })).catch(() => null) : null;
    const inWin = (x) => Boolean(win && x.windowId === win.id);
    const tabs = (await ext.tabs.query({ windowType: "normal" })).filter((x) => x.id !== self.id && /^https?:/i.test(x.url || ""));
    tabs.sort((a, b) => Number(inWin(b)) - Number(inWin(a)) || Number(b.active) - Number(a.active) || (b.lastAccessed || 0) - (a.lastAccessed || 0));
    return tabs[0] || null;
  }

  /** Website-icoon van je eigen VaultX (Instellingen > Website-iconen), anders een icoon per type. */
  const TYPE_ICON = { 1: "globe", 2: "note", 3: "card", 4: "id", 5: "ssh" };
  function itemIcon(s) {
    const fallback = h("span", { class: "item-icon" }, icon(TYPE_ICON[s.type] || "note", 20));
    const st = VXP.state || {};
    if (!s.icon || !st.settings?.showIcons || !st.server) return fallback;
    const img = h("img", { class: "item-icon", alt: "", width: 20, height: 20, loading: "lazy", src: `${st.server}/icons/${encodeURIComponent(s.icon)}/icon.png` });
    img.addEventListener("error", () => img.replaceWith(fallback));
    return img;
  }

  Object.assign(VXP, {
    ext,
    call,
    h,
    icon,
    iconButton,
    toast,
    errorBox,
    showError,
    copy,
    copyField,
    canCopyAll,
    copyAll,
    fmtDate,
    ago,
    modal,
    confirmBox,
    askMasterPassword,
    askText,
    loadItem,
    field,
    select,
    bytesToB64,
    b64ToBytes,
    download,
    activeTab,
    itemIcon,
    TYPE_ICON,
  });
})();
