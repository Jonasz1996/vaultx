// VaultX Invuller: het venster "Aanmelden met een passkey" (passkey.html), geopend door
// bg/passkey.js als een site om een passkey vraagt en de kluis er een heeft. Toont enkel wie en
// waar (namen); ondertekenen gebeurt in de achtergrond. Annuleren of sluiten = de site krijgt
// "niet toegestaan"; "Andere sleutel" geeft de vraag terug aan de browser.
(function () {
  "use strict";
  const { h, call, icon, errorBox, showError, field } = window.VXP;
  const { t } = VXI18n;
  const app = document.getElementById("app");
  const ref = new URLSearchParams(location.search).get("ref") || "";
  const KEEPALIVE_MS = 20_000;

  function shell(...children) {
    app.replaceChildren(
      h("div", { class: "shell" },
        h("header", { class: "top" }, h("img", { src: "icons/icon-48.png", alt: "", width: 22, height: 22 }), h("h1", {}, t("Aanmelden met een passkey"))),
        h("main", { class: "content pad" }, ...children)),
    );
  }

  function gone() {
    shell(h("p", { class: "muted" }, t("Deze vraag is verlopen of al beantwoord.")),
      h("div", { class: "row" }, h("button", { type: "button", onclick: () => window.close() }, t("Sluiten"))));
  }

  function who(m) {
    return m.userName || m.userDisplayName || m.name;
  }

  function render(req) {
    const err = errorBox();
    let chosen = 0;
    const pw = h("input", { type: "password", name: "password", autocomplete: "current-password" });
    const pwBox = field(t("Master password"), pw, t("Dit item vraagt je master password."));
    // .field zet display, dus niet via hidden.
    const showPw = (on) => {
      pwBox.style.display = on ? "" : "none";
      pw.required = on;
    };
    const syncPw = () => showPw(Boolean(req.matches[chosen]?.reprompt));
    const options = req.matches.map((m) =>
      h("label", { class: "passkey-choice" },
        h("input", { type: "radio", name: "passkey", value: String(m.n), checked: m.n === 0, onchange: () => { chosen = m.n; syncPw(); } }),
        h("span", { class: "passkey-text" },
          h("strong", {}, who(m)),
          h("small", { class: "muted" }, [m.userDisplayName && m.userDisplayName !== who(m) ? m.userDisplayName : null, m.name].filter(Boolean).join(" · ")))),
    );
    const useBtn = h("button", { type: "submit", class: "primary wide" }, icon("key", 16), t("Aanmelden"));
    const form = h("form", {},
      h("p", {}, t("{host} vraagt een passkey voor {rpId}.", { host: req.host, rpId: req.rpId })),
      req.matches.length > 1
        ? h("fieldset", { class: "choices" }, h("legend", { class: "muted small" }, t("Kies een passkey")), options)
        : h("div", { class: "card passkey-one" }, options),
      pwBox,
      err,
      useBtn);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      useBtn.disabled = true;
      showError(err, null);
      try {
        const res = await call("vx-passkey-answer", { ref, action: "use", n: chosen, password: pw.value || undefined });
        if (res?.needPassword) {
          showPw(true);
          pw.focus();
          useBtn.disabled = false;
          return;
        }
        window.close();
      } catch (ex) {
        showError(err, ex);
        useBtn.disabled = false;
        pw.value = "";
      }
    });
    const other = h("button", { type: "button", onclick: () => answer("fallback") }, t("Andere sleutel of dit apparaat"));
    const cancel = h("button", { type: "button", onclick: () => answer("cancel") }, t("Annuleren"));
    shell(form, h("div", { class: "row" }, other, cancel),
      h("p", { class: "muted small" }, t("De sleutel blijft in je kluis; VaultX Invuller ondertekent enkel deze aanmelding.")));
    syncPw();
    (pw.required ? pw : useBtn).focus();
  }

  async function answer(action) {
    try {
      await call("vx-passkey-answer", { ref, action });
    } finally {
      window.close();
    }
  }

  async function start() {
    try {
      const s = await call("vx-settings");
      VXI18n.setLang(VXI18n.detect(s?.language));
      document.documentElement.lang = VXI18n.getLang();
      document.documentElement.dataset.theme = s?.theme || "system";
    } catch {
      /* standaardtaal */
    }
    const req = await call("vx-passkey-request", { ref }).catch(() => ({ gone: true }));
    if (!req || req.gone) return gone();
    render(req);
    // De achtergrond wakker houden zolang het venster open is (service worker in Chrome).
    setInterval(() => {
      call("vx-passkey-request", { ref }).then((r) => r?.gone && window.close(), () => undefined);
    }, KEEPALIVE_MS);
  }

  start();
})();
