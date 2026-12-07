// Popupvenster: een item aanmaken, bewerken of klonen (alle types: login, kaart, identiteit,
// notitie, SSH-sleutel), en de bijlagen van een item. Zoals de Bitwarden-extensie; de achtergrond
// versleutelt alles voor het naar VaultX gaat.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { ext, h, call, icon, iconButton, loadItem, confirmBox, errorBox, showError, field, select, bytesToB64 } = VXP;
  const { t, nl } = VXI18n;

  const BRANDS = ["Visa", "Mastercard", "American Express", "Discover", "Diners Club", "JCB", "Maestro", "UnionPay", "RuPay", "Bancontact"];
  // Waarden zoals de Bitwarden-apps ze bewaren (Mr, Mrs, ...); het label in de taal van de extensie.
  const TITLES = [["", ""], ["Mr", nl("Dhr.")], ["Mrs", nl("Mevr.")], ["Ms", nl("Mej.")], ["Mx", nl("Mx.")], ["Dr", nl("Dr.")]];
  VXP.TITLE_LABELS = Object.fromEntries(TITLES.filter(([v]) => v));
  const FIELD_TYPES = [[0, nl("Tekst")], [1, nl("Verborgen")], [2, nl("Ja of nee")]];
  const MATCHES = [["", nl("Standaard (zelfde host)")], [0, nl("Basisdomein")], [1, nl("Host")], [2, nl("Begint met")], [3, nl("Exact")], [4, nl("Reguliere expressie")], [5, nl("Nooit")]];

  function emptyItem(type, prefill = {}) {
    return {
      id: null,
      type: [1, 2, 3, 4, 5].includes(type) ? type : 1,
      name: prefill.name || "",
      notes: "",
      folderId: prefill.folderId || null,
      organizationId: prefill.organizationId || null,
      favorite: Boolean(prefill.favorite),
      reprompt: false,
      login: { username: prefill.username || "", password: prefill.password || "", totp: "", uris: [{ uri: prefill.uri || "", match: null }] },
      card: Object.fromEntries(["cardholderName", "brand", "number", "expMonth", "expYear", "code"].map((k) => [k, ""])),
      identity: Object.fromEntries(Object.keys(VXP.IDENTITY_LABELS).map((k) => [k, ""])),
      sshKey: { privateKey: "", publicKey: "", keyFingerprint: "" },
      fields: [],
      passwordHistory: [],
      attachments: [],
      collectionIds: prefill.collectionId ? [prefill.collectionId] : [],
    };
  }

  async function generatorOptions() {
    return VXGenerator.normalize((await ext.storage.local.get("genOptions")).genOptions);
  }

  /** Vingerafdruk (SHA256:...) van een publieke OpenSSH-sleutel, zoals ssh-keygen -l. */
  async function sshFingerprint(publicKey) {
    const parts = String(publicKey || "").trim().split(/\s+/);
    if (parts.length < 2) return "";
    try {
      const bin = atob(parts[1]);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
      return `SHA256:${btoa(String.fromCharCode(...digest)).replace(/=+$/, "")}`;
    } catch {
      return "";
    }
  }

  /** Een invoerveld dat zijn waarde meteen in het model zet. */
  function bound(obj, key, attrs = {}, tag = "input") {
    const el = h(tag, { ...attrs, value: obj[key] ?? "" });
    el.addEventListener("input", () => {
      obj[key] = el.value;
    });
    return el;
  }

  /** Wachtwoordveld met tonen en genereren. */
  function secretInput(obj, key, label, { generate } = {}) {
    const input = bound(obj, key, { type: "password", autocomplete: "new-password", spellcheck: "false", class: "mono" });
    const reveal = iconButton("eye", t("Tonen"), () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      reveal.replaceChildren(icon(show ? "eyeoff" : "eye"));
    });
    const gen = generate
      ? iconButton("dice", t("Genereren"), async () => {
          if (obj[key] && !(await confirmBox({ title: t("Wachtwoord vervangen?"), text: t("Het huidige wachtwoord gaat naar de wachtwoordgeschiedenis van het item."), ok: t("Vervangen") }))) return;
          const opts = await generatorOptions();
          const value = VXGenerator.generate({ ...opts, kind: opts.kind === "username" ? "password" : opts.kind });
          obj[key] = value;
          input.value = value;
          input.type = "text";
          reveal.replaceChildren(icon("eyeoff"));
          call("vx-gen-history-add", { value, kind: opts.kind === "passphrase" ? "passphrase" : "password" }).catch(() => undefined);
        })
      : null;
    return field(label, h("div", { class: "input-row" }, input, reveal, gen));
  }

  function urisEditor(login) {
    const wrap = h("div", { class: "uris" });
    const render = () => {
      wrap.replaceChildren(
        ...login.uris.map((u, i) => {
          const input = h("input", { type: "text", value: u.uri, placeholder: "https://…", "aria-label": t("Website {n}", { n: i + 1 }), spellcheck: "false" });
          input.addEventListener("input", () => {
            u.uri = input.value;
          });
          const match = select(MATCHES.map(([v, l]) => [v, t(l)]), u.match ?? "", { "aria-label": t("Herkennen"), class: "mini" });
          match.addEventListener("change", () => {
            u.match = match.value === "" ? null : Number(match.value);
          });
          return h("div", { class: "uri-row" }, input, match, iconButton("x", t("Website verwijderen"), () => {
            login.uris.splice(i, 1);
            render();
          }));
        }),
        h("button", { type: "button", class: "link small", onclick: () => {
          login.uris.push({ uri: "", match: null });
          render();
          wrap.querySelectorAll("input")[login.uris.length - 1]?.focus();
        } }, icon("plus", 14), " ", t("Website toevoegen")),
      );
    };
    render();
    return h("div", { class: "field" }, h("span", {}, t("Websites")), wrap,
      h("small", { class: "muted" }, t("VaultX vult in op exact dezelfde host en poort (strenger dan Bitwarden); Basisdomein en Host betekenen hier hetzelfde.")));
  }

  function fieldsEditor(m) {
    const wrap = h("div", { class: "custom-fields" });
    const render = () => {
      wrap.replaceChildren(
        ...m.fields.map((f, i) => {
          if (f.type === 3) {
            return h("div", { class: "cf-row" }, h("span", { class: "muted small" }, t("{name}: gekoppeld veld (bewerk dit in de webkluis)", { name: f.name })));
          }
          const type = select(FIELD_TYPES.map(([v, l]) => [v, t(l)]), f.type, { "aria-label": t("Soort veld"), class: "mini" });
          const name = h("input", { type: "text", value: f.name, placeholder: t("Naam"), "aria-label": t("Naam van veld {n}", { n: i + 1 }) });
          name.addEventListener("input", () => {
            f.name = name.value;
          });
          let value;
          if (f.type === 2) {
            value = h("input", { type: "checkbox", checked: f.value === "true", "aria-label": t("Waarde van veld {n}", { n: i + 1 }) });
            value.addEventListener("change", () => {
              f.value = value.checked ? "true" : "false";
            });
          } else {
            value = h("input", { type: f.type === 1 ? "password" : "text", value: f.value, placeholder: t("Waarde"), "aria-label": t("Waarde van veld {n}", { n: i + 1 }), autocomplete: "off" });
            value.addEventListener("input", () => {
              f.value = value.value;
            });
          }
          type.addEventListener("change", () => {
            f.type = Number(type.value);
            if (f.type === 2) f.value = f.value === "true" ? "true" : "false";
            render();
          });
          return h("div", { class: "cf-row" }, type, name, value, iconButton("x", t("Veld verwijderen"), () => {
            m.fields.splice(i, 1);
            render();
          }));
        }),
        h("button", { type: "button", class: "link small", onclick: () => {
          m.fields.push({ name: "", value: "", type: 0, linkedId: null });
          render();
        } }, icon("plus", 14), " ", t("Veld toevoegen")),
      );
    };
    render();
    return h("section", { class: "card" }, h("h2", { class: "card-title" }, t("Eigen velden")), wrap);
  }

  VXP.views.edit = async (route) => {
    const vault = await VXP.vault();
    let m;
    let isNew = true;
    if (route.id) {
      m = await loadItem(route.id);
      if (!m) {
        setTimeout(() => VXP.back(), 0);
        return { title: "", node: h("div") };
      }
      m = structuredClone(m);
      isNew = false;
    } else if (route.clone) {
      const src = await loadItem(route.clone);
      if (!src) {
        setTimeout(() => VXP.back(), 0);
        return { title: "", node: h("div") };
      }
      m = { ...structuredClone(src), id: null, name: t("{name} - kopie", { name: src.name }), attachments: [], passwordHistory: [] };
    } else {
      m = emptyItem(route.type, route.prefill || {});
    }
    if (m.type === 1 && !m.login.uris.length) m.login.uris.push({ uri: "", match: null });
    const err = errorBox();
    const parts = [];

    // --- algemeen
    const general = [field(t("Naam"), bound(m, "name", { type: "text", required: true, "data-autofocus": "" }))];
    const writableOrgs = vault.orgs.filter((o) => o.open && vault.collections.some((c) => c.organizationId === o.id && !c.readOnly));
    const colsBox = h("div", { class: "checks" });
    const folderField = h("div");
    const renderPlace = () => {
      if (m.organizationId) {
        folderField.replaceChildren();
        const cols = vault.collections.filter((c) => c.organizationId === m.organizationId && (!c.readOnly || (m.collectionIds || []).includes(c.id)));
        colsBox.replaceChildren(
          h("span", { class: "field-label" }, t("Collecties")),
          ...cols.map((c) => h("label", { class: "check" }, h("input", { type: "checkbox", value: c.id, checked: (m.collectionIds || []).includes(c.id), disabled: c.readOnly }), c.name)),
        );
      } else {
        colsBox.replaceChildren();
        const sel = select([["", t("Geen map")], ...vault.folders.map((f) => [f.id, f.name])], m.folderId || "", { "aria-label": t("Map") });
        sel.addEventListener("change", () => {
          m.folderId = sel.value || null;
        });
        folderField.replaceChildren(field(t("Map"), sel));
      }
    };
    if (isNew && writableOrgs.length) {
      const owner = select([["", t("Mijn kluis")], ...writableOrgs.map((o) => [o.id, o.name])], m.organizationId || "", { "aria-label": t("Eigenaar") });
      owner.addEventListener("change", () => {
        m.organizationId = owner.value || null;
        const first = vault.collections.find((c) => c.organizationId === m.organizationId && !c.readOnly);
        m.collectionIds = first ? [first.id] : [];
        renderPlace();
      });
      general.push(field(t("Eigenaar"), owner));
      if (m.organizationId && !(m.collectionIds || []).length) {
        const first = vault.collections.find((c) => c.organizationId === m.organizationId && !c.readOnly);
        m.collectionIds = first ? [first.id] : [];
      }
    }
    renderPlace();
    general.push(folderField, colsBox);
    parts.push(h("section", { class: "card" }, h("h2", { class: "card-title" }, t(VXP.TYPE_NAMES[m.type])), general));

    // --- per type
    if (m.type === 1) {
      const user = bound(m.login, "username", { type: "text", autocomplete: "off", spellcheck: "false" });
      const genUser = iconButton("dice", t("Gebruikersnaam genereren"), async () => {
        const opts = await generatorOptions();
        if (!opts.username.email) opts.username.email = VXP.state.vault?.email || "";
        const value = VXGenerator.username(opts.username);
        if (!value) return VXP.toast(t("Stel de gebruikersnaam eerst in bij Generator."), "err");
        m.login.username = value;
        user.value = value;
        return undefined;
      });
      parts.push(h("section", { class: "card" },
        field(t("Gebruikersnaam"), h("div", { class: "input-row" }, user, genUser)),
        secretInput(m.login, "password", t("Wachtwoord"), { generate: true }),
        field(t("Verificatiecode (TOTP)"), bound(m.login, "totp", { type: "text", spellcheck: "false", autocomplete: "off", placeholder: t("Sleutel of otpauth://-link") })),
        urisEditor(m.login)));
    } else if (m.type === 3) {
      const c = m.card;
      const brand = select([["", "-"], ...BRANDS.map((b) => [b, b]), ...(c.brand && !BRANDS.includes(c.brand) ? [[c.brand, c.brand]] : [])], c.brand, { "aria-label": t("Merk") });
      brand.addEventListener("change", () => {
        c.brand = brand.value;
      });
      const month = select([["", "-"], ...Array.from({ length: 12 }, (_, i) => [String(i + 1), String(i + 1).padStart(2, "0")])], String(Number(c.expMonth) || ""), { "aria-label": t("Vervalmaand") });
      month.addEventListener("change", () => {
        c.expMonth = month.value;
      });
      parts.push(h("section", { class: "card" },
        field(t("Naam van de kaarthouder"), bound(c, "cardholderName", { type: "text", autocomplete: "off" })),
        field(t("Merk"), brand),
        field(t("Nummer"), bound(c, "number", { type: "text", inputmode: "numeric", autocomplete: "off", class: "mono" })),
        h("div", { class: "two" }, field(t("Vervalmaand"), month), field(t("Vervaljaar"), bound(c, "expYear", { type: "text", inputmode: "numeric", placeholder: "2030", autocomplete: "off" }))),
        secretInput(c, "code", t("Beveiligingscode"))));
    } else if (m.type === 4) {
      const i = m.identity;
      const title = select(TITLES.map(([v, l]) => [v, l ? t(l) : "-"]).concat(i.title && !TITLES.some(([v]) => v === i.title) ? [[i.title, i.title]] : []), i.title, { "aria-label": t("Aanspreking") });
      title.addEventListener("change", () => {
        i.title = title.value;
      });
      const f = (k, attrs = {}) => field(t(VXP.IDENTITY_LABELS[k]), bound(i, k, { type: "text", autocomplete: "off", ...attrs }));
      parts.push(h("section", { class: "card" },
        field(t("Aanspreking"), title), f("firstName"), f("middleName"), f("lastName"), f("username"), f("company"),
        f("ssn"), f("passportNumber"), f("licenseNumber"), f("email", { type: "email" }), f("phone", { type: "tel" })));
      parts.push(h("section", { class: "card" }, h("h2", { class: "card-title" }, t("Adres")),
        f("address1"), f("address2"), f("address3"), h("div", { class: "two" }, f("postalCode"), f("city")), f("state"), f("country")));
    } else if (m.type === 5) {
      const s = m.sshKey;
      const pub = bound(s, "publicKey", { rows: 3, class: "mono", spellcheck: "false" }, "textarea");
      const fp = bound(s, "keyFingerprint", { type: "text", class: "mono", spellcheck: "false" });
      pub.addEventListener("change", async () => {
        if (!s.keyFingerprint) {
          s.keyFingerprint = await sshFingerprint(s.publicKey);
          fp.value = s.keyFingerprint;
        }
      });
      parts.push(h("section", { class: "card" },
        field(t("Private key"), bound(s, "privateKey", { rows: 5, class: "mono", spellcheck: "false" }, "textarea")),
        field(t("Publieke sleutel"), pub),
        field(t("Vingerafdruk"), fp)));
    }

    parts.push(h("section", { class: "card" }, field(t("Notities"), bound(m, "notes", { rows: 4 }, "textarea"))));
    parts.push(fieldsEditor(m));

    const opts = [];
    if (!m.organizationId) {
      const fav = h("input", { type: "checkbox", checked: m.favorite });
      fav.addEventListener("change", () => {
        m.favorite = fav.checked;
      });
      opts.push(h("label", { class: "check" }, fav, t("Favoriet")));
    }
    const rp = h("input", { type: "checkbox", checked: m.reprompt });
    rp.addEventListener("change", () => {
      m.reprompt = rp.checked;
    });
    opts.push(h("label", { class: "check" }, rp, t("Master password opnieuw vragen")));
    parts.push(h("section", { class: "card" }, h("h2", { class: "card-title" }, t("Opties")), opts,
      !isNew ? h("button", { type: "button", class: "link small", onclick: () => VXP.go({ view: "attachments", id: m.id }) }, icon("clip", 14), " ", t("Bijlagen ({n})", { n: (m.attachments || []).length })) : null));

    const saveBtn = h("button", { type: "submit", class: "primary" }, t("Opslaan"));
    parts.push(err, h("div", { class: "row pad-x bottom-actions" }, h("button", { type: "button", onclick: () => VXP.back() }, t("Annuleren")), saveBtn));

    const form = h("form", { class: "edit-view", novalidate: true }, parts);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      showError(err, null);
      if (!String(m.name || "").trim()) {
        showError(err, new Error(t("Geef het item een naam")));
        form.querySelector("[data-autofocus]")?.focus();
        return;
      }
      const collectionIds = [...colsBox.querySelectorAll("input:checked")].map((x) => x.value);
      if (m.organizationId && !collectionIds.length) {
        showError(err, new Error(t("Kies minstens één collectie")));
        return;
      }
      saveBtn.disabled = true;
      try {
        const res = await call("vx-item-save", { item: m, collectionIds });
        VXP.toast(t("Opgeslagen"));
        await VXP.afterChange({ view: "item", id: res.id });
      } catch (ex) {
        showError(err, ex);
        saveBtn.disabled = false;
      }
    });
    return { title: isNew ? t("Nieuw item") : t("Item bewerken"), node: form };
  };

  // ---------------------------------------------------------------- bijlagen

  VXP.views.attachments = async (route) => {
    const item = await loadItem(route.id);
    if (!item) {
      setTimeout(() => VXP.back(), 0);
      return { title: "", node: h("div") };
    }
    const err = errorBox();
    const fileInput = h("input", { type: "file", "aria-label": t("Bestand kiezen") });
    const upload = h("button", { type: "button", class: "primary", disabled: true }, icon("upload", 16), " ", t("Uploaden"));
    fileInput.addEventListener("change", () => {
      upload.disabled = !fileInput.files?.length;
    });
    upload.addEventListener("click", async () => {
      const file = fileInput.files?.[0];
      if (!file) return;
      upload.disabled = true;
      showError(err, null);
      try {
        const data = bytesToB64(new Uint8Array(await file.arrayBuffer()));
        await call("vx-attachment-add", { id: item.id, fileName: file.name, data });
        VXP.toast(t("Bijlage toegevoegd"));
        await VXP.reloadVault();
        VXP.show({ view: "attachments", id: item.id }, { keepStack: true });
      } catch (ex) {
        showError(err, ex);
        upload.disabled = false;
      }
    });
    const rows = item.attachments.map((a) =>
      h("div", { class: "line" },
        h("div", { class: "line-text" }, h("div", { class: "value" }, a.fileName), h("div", { class: "label" }, a.sizeName || "")),
        item.edit
          ? h("div", { class: "line-actions" }, iconButton("trash", t("Bijlage verwijderen"), async () => {
              if (!(await confirmBox({ title: t("Bijlage verwijderen?"), text: t("\"{name}\" is daarna weg.", { name: a.fileName }), ok: t("Verwijderen"), danger: true }))) return;
              try {
                await call("vx-attachment-delete", { id: item.id, attachmentId: a.id });
                await VXP.reloadVault();
                VXP.show({ view: "attachments", id: item.id }, { keepStack: true });
              } catch (ex) {
                showError(err, ex);
              }
            }))
          : null),
    );
    return {
      title: t("Bijlagen"),
      node: h("div", { class: "item-view" },
        h("section", { class: "card" }, h("h2", { class: "card-title" }, item.name), rows.length ? rows : h("p", { class: "muted small" }, t("Nog geen bijlagen."))),
        item.edit ? h("section", { class: "card" }, h("h2", { class: "card-title" }, t("Bijlage toevoegen")), fileInput,
          h("p", { class: "muted small" }, t("Versleuteld in de extensie, voor het naar VaultX gaat. Hoogstens 100 MB.")), h("div", { class: "row" }, upload)) : null,
        err),
    };
  };
})();
