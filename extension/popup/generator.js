// Popupvenster, tabblad "Generator": wachtwoord, wachtzin of gebruikersnaam, met de
// geschiedenis (versleuteld bewaard), zoals de Bitwarden-extensie.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { ext, h, call, icon, iconButton, copy, confirmBox, select, fmtDate } = VXP;
  const { t, nl } = VXI18n;

  const KINDS = [["password", nl("Wachtwoord")], ["passphrase", nl("Wachtzin")], ["username", nl("Gebruikersnaam")]];
  const USER_TYPES = [["word", nl("Willekeurig woord")], ["plus", nl("E-mail met plus-adres")], ["catchall", nl("Catch-all e-mail")]];

  async function loadOptions() {
    return VXGenerator.normalize((await ext.storage.local.get("genOptions")).genOptions);
  }

  function colored(value) {
    return [...value].map((ch) => (/[0-9]/.test(ch) ? h("span", { class: "d" }, ch) : /[^A-Za-z0-9]/.test(ch) ? h("span", { class: "s" }, ch) : ch));
  }

  VXP.views.generator = async () => {
    const opts = await loadOptions();
    const vault = await VXP.vault().catch(() => ({}));
    if (!opts.username.email) opts.username.email = vault.email || "";
    let value = "";
    const out = h("div", { class: "gen-output mono", "aria-live": "polite", "data-testid": "generated" });
    const strength = h("div", { class: "muted small" });
    const optionsBox = h("div", { class: "gen-options" });

    const save = () => ext.storage.local.set({ genOptions: opts });
    function regenerate() {
      value = VXGenerator.generate(opts);
      out.replaceChildren(...(value ? colored(value) : [h("span", { class: "muted" }, t("Vul eerst je e-mailadres of domein in."))]));
      const bits = VXGenerator.bits(opts);
      strength.textContent = bits ? t("Sterkte: ongeveer {bits} bits", { bits }) : "";
    }
    const change = () => {
      save();
      regenerate();
    };

    const check = (obj, key, label) => {
      const c = h("input", { type: "checkbox", checked: Boolean(obj[key]) });
      c.addEventListener("change", () => {
        obj[key] = c.checked;
        change();
      });
      return h("label", { class: "check" }, c, label);
    };
    const number = (obj, key, label, min, max) => {
      const n = h("input", { type: "number", min, max, value: obj[key], class: "num", "aria-label": label });
      n.addEventListener("change", () => {
        obj[key] = Math.max(min, Math.min(max, Math.round(Number(n.value)) || min));
        n.value = obj[key];
        change();
      });
      return h("label", { class: "inline" }, h("span", {}, label), n);
    };

    function renderOptions() {
      const nodes = [];
      if (opts.kind === "password") {
        const p = opts.password;
        const range = h("input", { type: "range", min: 5, max: 128, value: p.length, "aria-label": t("Lengte") });
        const num = h("input", { type: "number", min: 5, max: 128, value: p.length, class: "num", "aria-label": t("Lengte") });
        const setLen = (v) => {
          p.length = Math.max(5, Math.min(128, Math.round(Number(v)) || 20));
          range.value = p.length;
          num.value = p.length;
          change();
        };
        range.addEventListener("input", () => setLen(range.value));
        num.addEventListener("change", () => setLen(num.value));
        nodes.push(h("label", { class: "inline" }, h("span", {}, t("Lengte")), range, num));
        nodes.push(h("div", { class: "checks two" },
          check(p, "upper", "A-Z"), check(p, "lower", "a-z"), check(p, "digits", "0-9"), check(p, "symbols", "!@#$%^&*")));
        nodes.push(h("div", { class: "two" }, number(p, "minDigits", t("Minimum cijfers"), 0, 9), number(p, "minSymbols", t("Minimum symbolen"), 0, 9)));
        nodes.push(check(p, "avoidAmbiguous", t("Geen tekens die op elkaar lijken (I, l, 1, O, 0)")));
      } else if (opts.kind === "passphrase") {
        const f = opts.passphrase;
        const sep = h("input", { type: "text", maxlength: 3, value: f.separator, class: "num", "aria-label": t("Scheidingsteken") });
        sep.addEventListener("input", () => {
          f.separator = sep.value.slice(0, 3);
          change();
        });
        nodes.push(number(f, "words", t("Aantal woorden"), 3, 20));
        nodes.push(h("label", { class: "inline" }, h("span", {}, t("Scheidingsteken")), sep));
        nodes.push(check(f, "capitalize", t("Hoofdletters")), check(f, "number", t("Cijfer toevoegen")));
      } else {
        const u = opts.username;
        const type = select(USER_TYPES.map(([v, l]) => [v, t(l)]), u.type, { "aria-label": t("Soort") });
        type.addEventListener("change", () => {
          u.type = type.value;
          change();
          renderOptions();
        });
        nodes.push(VXP.field(t("Soort"), type));
        if (u.type === "word") {
          nodes.push(check(u, "capitalize", t("Hoofdletter")), check(u, "number", t("Cijfers toevoegen")));
        } else if (u.type === "plus") {
          const email = h("input", { type: "email", value: u.email, "aria-label": t("E-mailadres") });
          email.addEventListener("change", () => {
            u.email = email.value.trim();
            change();
          });
          nodes.push(VXP.field(t("E-mailadres"), email, t("Wordt jij+willekeurig@domein; je mail komt gewoon bij jou aan.")));
        } else {
          const domain = h("input", { type: "text", value: u.domain, placeholder: "example.com", "aria-label": t("Domein") });
          domain.addEventListener("change", () => {
            u.domain = domain.value.trim();
            change();
          });
          nodes.push(VXP.field(t("Domein"), domain, t("Voor een domein dat alle mail naar jou stuurt (catch-all).")));
        }
      }
      optionsBox.replaceChildren(...nodes);
    }

    const kindBar = h("div", { class: "segmented", role: "tablist" },
      KINDS.map(([k, label]) => {
        const b = h("button", { type: "button", role: "tab", "aria-selected": String(opts.kind === k), class: opts.kind === k ? "on" : "", onclick: () => {
          opts.kind = k;
          for (const x of kindBar.children) {
            const on = x === b;
            x.classList.toggle("on", on);
            x.setAttribute("aria-selected", String(on));
          }
          renderOptions();
          change();
        } }, t(label));
        return b;
      }));

    renderOptions();
    regenerate();
    return {
      node: h("div", { class: "generator-view pad" },
        kindBar,
        h("div", { class: "gen-box" }, out,
          h("div", { class: "gen-actions" },
            iconButton("sync", t("Opnieuw genereren"), () => regenerate()),
            iconButton("copy", t("Kopiëren"), async () => {
              if (!value) return;
              await call("vx-gen-history-add", { value, kind: opts.kind }).catch(() => undefined);
              await copy(value, t(KINDS.find(([k]) => k === opts.kind)[1]));
            }))),
        strength,
        h("section", { class: "card" }, h("h2", { class: "card-title" }, t("Opties")), optionsBox),
        h("button", { type: "button", class: "link", onclick: () => VXP.go({ view: "genHistory" }) }, icon("history", 14), " ", t("Geschiedenis"))),
    };
  };

  VXP.views.genHistory = async () => {
    const list = await call("vx-gen-history");
    const node = h("div", { class: "item-view" },
      list.length
        ? h("section", { class: "card" },
            list.map((e) =>
              h("div", { class: "line" },
                h("div", { class: "line-text" }, h("div", { class: "value mono" }, e.value), h("div", { class: "label" }, fmtDate(e.at))),
                h("div", { class: "line-actions" }, iconButton("copy", t("Kopiëren"), () => copy(e.value)))),
            ))
        : h("p", { class: "muted pad" }, t("Nog niets gegenereerd.")),
      h("p", { class: "muted small pad-x" }, t("Versleuteld met je kluis bewaard (hoogstens 100), enkel in deze browser.")));
    const actions = list.length
      ? [iconButton("trash", t("Geschiedenis wissen"), async () => {
          if (!(await confirmBox({ title: t("Geschiedenis wissen?"), text: t("Alle gegenereerde waarden in deze lijst zijn daarna weg."), ok: t("Wissen"), danger: true }))) return;
          await call("vx-gen-history-clear");
          VXP.show({ view: "genHistory" }, { keepStack: true });
        })]
      : [];
    return { title: t("Geschiedenis van de generator"), actions, node };
  };
})();
