// Popupvenster: één item bekijken, zoals de Bitwarden-extensie. Kopiëren, tonen, de live
// verificatiecode, websites openen, bijlagen downloaden, wachtwoordgeschiedenis; en bewerken,
// klonen, delen, naar de prullenbak, terugzetten of definitief verwijderen.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { h, call, icon, iconButton, copy, loadItem, confirmBox, fmtDate, download, b64ToBytes, askMasterPassword, modal, errorBox, showError, select } = VXP;
  const { t, tn, nl } = VXI18n;

  const MATCH_NAMES = {
    0: nl("Basisdomein"),
    1: nl("Host"),
    2: nl("Begint met"),
    3: nl("Exact"),
    4: nl("Reguliere expressie"),
    5: nl("Nooit"),
  };
  const IDENTITY_LABELS = {
    title: nl("Aanspreking"),
    firstName: nl("Voornaam"),
    middleName: nl("Tweede voornaam"),
    lastName: nl("Achternaam"),
    username: nl("Gebruikersnaam"),
    company: nl("Bedrijf"),
    email: nl("E-mail"),
    phone: nl("Telefoon"),
    ssn: nl("Rijksregisternummer"),
    passportNumber: nl("Paspoortnummer"),
    licenseNumber: nl("Rijbewijsnummer"),
    address1: nl("Adres 1"),
    address2: nl("Adres 2"),
    address3: nl("Adres 3"),
    postalCode: nl("Postcode"),
    city: nl("Gemeente"),
    state: nl("Provincie of staat"),
    country: nl("Land"),
  };
  const LINKED = { 100: nl("Gebruikersnaam"), 101: nl("Wachtwoord") };
  const HEALTH_LABELS = { gelekt: nl("gelekt"), zwak: nl("zwak"), hergebruikt: nl("hergebruikt") };
  VXP.MATCH_NAMES = MATCH_NAMES;
  VXP.IDENTITY_LABELS = IDENTITY_LABELS;

  const MASK = "••••••••••";

  /** Een regel: label, waarde en knoppen (tonen, kopiëren, openen). */
  function line(label, value, { secret = false, copyAs, mono = false, multiline = false, extra = [] } = {}) {
    if (!value) return null;
    const val = h("div", { class: `value${mono ? " mono" : ""}${multiline ? " multi" : ""}` }, secret ? MASK : value);
    const buttons = [];
    if (secret) {
      let shown = false;
      const b = iconButton("eye", t("Tonen"), () => {
        shown = !shown;
        val.textContent = shown ? value : MASK;
        val.classList.toggle("revealed", shown);
        b.replaceChildren(icon(shown ? "eyeoff" : "eye"));
        b.title = shown ? t("Verbergen") : t("Tonen");
        b.setAttribute("aria-label", b.title);
      });
      buttons.push(b);
    }
    buttons.push(...extra);
    if (copyAs !== false) buttons.push(iconButton("copy", t("{what} kopiëren", { what: copyAs || label }), () => copy(value, copyAs || label)));
    return h("div", { class: "line" }, h("div", { class: "line-text" }, h("div", { class: "label" }, label), val), h("div", { class: "line-actions" }, buttons));
  }

  function box(title, ...rows) {
    const content = rows.flat().filter(Boolean);
    if (!content.length) return null;
    return h("section", { class: "card" }, title ? h("h2", { class: "card-title" }, title) : null, content);
  }

  function totpLine(secret, cleanups) {
    const code = h("span", { class: "mono big" }, "…");
    const left = h("span", { class: "countdown" });
    let current = "";
    const tick = async () => {
      const c = await VXTotp.totpCode(secret).catch(() => null);
      if (!c) {
        code.textContent = t("ongeldige sleutel");
        return;
      }
      current = c.code;
      code.textContent = c.code.length === 6 ? `${c.code.slice(0, 3)} ${c.code.slice(3)}` : c.code;
      left.textContent = t("{s} s", { s: c.remaining });
      left.classList.toggle("low", c.remaining <= 5);
    };
    tick();
    const timer = setInterval(tick, 1000);
    cleanups.push(() => clearInterval(timer));
    return h(
      "div",
      { class: "line" },
      h("div", { class: "line-text" }, h("div", { class: "label" }, t("Verificatiecode (TOTP)")), h("div", { class: "value" }, code, " ", left)),
      h("div", { class: "line-actions" }, iconButton("copy", t("Verificatiecode kopiëren"), () => current && copy(current, t("Verificatiecode")))),
    );
  }

  function launchable(uri) {
    const s = String(uri || "").trim();
    try {
      const u = new URL(/^[a-z][a-z0-9+.-]*:/i.test(s) ? s : `https://${s}`);
      return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
    } catch {
      return null;
    }
  }

  async function downloadAttachment(item, a) {
    let r = await call("vx-attachment-get", { id: item.id, attachmentId: a.id });
    if (r?.needPassword) {
      r = await askMasterPassword({ onPassword: (password) => call("vx-attachment-get", { id: item.id, attachmentId: a.id, password }) });
      if (!r) return;
    }
    download(r.fileName || a.fileName, b64ToBytes(r.data));
  }

  /** Persoonlijk item naar een gedeelde kluis: kluis en collecties kiezen. */
  async function shareDialog(item, vault) {
    const orgs = vault.orgs.filter((o) => o.open && vault.collections.some((c) => c.organizationId === o.id && !c.readOnly));
    if (!orgs.length) {
      await confirmBox({ title: t("Naar een gedeelde kluis"), text: t("Je hebt geen gedeelde kluis met een collectie waarin je mag schrijven."), ok: t("OK") });
      return false;
    }
    return modal((close) => {
      const err = errorBox();
      const orgSel = select(orgs.map((o) => [o.id, o.name]), orgs[0].id, { "aria-label": t("Gedeelde kluis") });
      const cols = h("div", { class: "checks" });
      const renderCols = () =>
        cols.replaceChildren(
          ...vault.collections
            .filter((c) => c.organizationId === orgSel.value && !c.readOnly)
            .map((c, i) => h("label", { class: "check" }, h("input", { type: "checkbox", value: c.id, checked: i === 0 }), c.name)),
        );
      orgSel.addEventListener("change", renderCols);
      renderCols();
      const btn = h("button", { type: "submit", class: "primary" }, t("Verplaatsen"));
      const form = h("form", {},
        h("h2", {}, t("Naar een gedeelde kluis")),
        h("p", { class: "small muted" }, t("\"{name}\" gaat naar de gedeelde kluis en is daarna niet meer enkel van jou. Bijlagen gaan mee.", { name: item.name })),
        VXP.field(t("Gedeelde kluis"), orgSel),
        h("div", { class: "field" }, h("span", {}, t("Collecties")), cols),
        err,
        h("div", { class: "row end" }, h("button", { type: "button", onclick: () => close(false) }, t("Annuleren")), btn));
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        btn.disabled = true;
        showError(err, null);
        try {
          const collectionIds = [...cols.querySelectorAll("input:checked")].map((x) => x.value);
          await call("vx-item-share", { id: item.id, organizationId: orgSel.value, collectionIds });
          close(true);
        } catch (ex) {
          showError(err, ex);
          btn.disabled = false;
        }
      });
      return form;
    }, { label: t("Naar een gedeelde kluis") });
  }

  VXP.views.item = async (route) => {
    const item = await loadItem(route.id);
    if (!item) {
      setTimeout(() => VXP.back(), 0);
      return { title: "", node: h("div") };
    }
    const vault = await VXP.vault();
    const cleanups = [];
    const org = item.organizationId ? vault.orgs.find((o) => o.id === item.organizationId) : null;
    const folder = item.folderId ? vault.folders.find((f) => f.id === item.folderId) : null;
    const cols = vault.collections.filter((c) => (item.collectionIds || []).includes(c.id));
    const deleted = Boolean(item.deletedDate);
    const hidden = !item.viewPassword;
    const sections = [];

    sections.push(
      h("section", { class: "card head-card" },
        VXP.itemIcon({ type: item.type, icon: item.type === 1 ? (item.login.uris.map((u) => hostOfUri(u.uri)).find(Boolean) || null) : null }),
        h("div", { class: "head-text" },
          h("div", { class: "title" }, item.name || t("(zonder naam)")),
          h("div", { class: "muted small" }, [t(VXP.TYPE_NAMES[item.type]), org ? org.name : t("Mijn kluis"), folder ? folder.name : "", cols.map((c) => c.name).join(", ")].filter(Boolean).join(" · "))),
        item.broken ? h("p", { class: "warn small" }, t("Een deel van dit item is niet te ontsleutelen.")) : null),
    );
    if (deleted) sections.push(h("p", { class: "warn small" }, t("In de prullenbak sinds {date}.", { date: fmtDate(item.deletedDate) })));
    else if (item.archivedDate) sections.push(h("p", { class: "muted small" }, t("Gearchiveerd sinds {date}: VaultX vult het niet in.", { date: fmtDate(item.archivedDate) })));
    if (hidden) sections.push(h("p", { class: "muted small" }, t("Je mag het wachtwoord van dit item niet zien (gedeelde kluis), wel invullen.")));
    // Wachtwoordgezondheid (bg/gezondheid.js): gelekt, zwak of hergebruikt, met Wachtwoord wijzigen.
    if (item.type === 1 && !deleted && !hidden) {
      const health = await call("vx-item-health", { id: item.id }).catch(() => null);
      if (health?.problems?.length) {
        const words = health.problems.map((p) => t(HEALTH_LABELS[p] || p)).join(", ");
        sections.push(h("div", { class: "warn small health" },
          h("p", {}, t("Wachtwoord: {problems}.", { problems: words })),
          health.changeUrl
            ? h("button", { type: "button", class: "small-btn", onclick: () => VXP.ext.tabs.create({ url: health.changeUrl }) }, icon("external", 14), " ", t("Wachtwoord wijzigen"))
            : null));
      }
    }

    if (item.type === 1) {
      const l = item.login;
      sections.push(box(null,
        line(t("Gebruikersnaam"), l.username),
        hidden ? null : line(t("Wachtwoord"), l.password, { secret: true, mono: true }),
        hidden || !l.totp ? null : totpLine(l.totp, cleanups),
        l.passkeys ? h("div", { class: "line" }, h("div", { class: "line-text" }, h("div", { class: "label" }, t("Passkey")), h("div", { class: "value" }, tn(l.passkeys, "{n} passkey bewaard", "{n} passkeys bewaard")))) : null));
      if (!hidden && !deleted && VXP.canCopyAll({ username: l.username, hasPassword: Boolean(l.password), hasTotp: Boolean(l.totp) })) {
        sections.push(h("div", { class: "row pad-x" },
          h("button", { type: "button", class: "small-btn", title: t("Na elkaar plakken: elke plak in de pagina zet het volgende klaar"), onclick: () => VXP.copyAll(item.id, item) },
            icon("copyall", 16), " ", t("Alles kopiëren"))));
      }
      if (l.uris.length) {
        sections.push(box(tn(l.uris.length, "Website", "Websites"),
          l.uris.map((u) => {
            const href = launchable(u.uri);
            return line(u.match != null && MATCH_NAMES[u.match] ? `${t("Website")} (${t(MATCH_NAMES[u.match])})` : t("Website"), u.uri, {
              copyAs: t("Website"),
              extra: href ? [iconButton("external", t("Openen"), () => VXP.ext.tabs.create({ url: href }))] : [],
            });
          })));
      }
    } else if (item.type === 3) {
      const c = item.card;
      sections.push(box(null,
        line(t("Naam van de kaarthouder"), c.cardholderName),
        line(t("Merk"), c.brand),
        line(t("Nummer"), c.number, { secret: true, mono: true }),
        line(t("Vervaldatum"), [c.expMonth, c.expYear].filter(Boolean).join(" / "), { copyAs: t("Vervaldatum") }),
        line(t("Beveiligingscode"), c.code, { secret: true, mono: true })));
    } else if (item.type === 4) {
      const i = item.identity;
      const title = i.title && VXP.TITLE_LABELS && VXP.TITLE_LABELS[i.title] ? t(VXP.TITLE_LABELS[i.title]) : i.title;
      const name = [title, i.firstName, i.middleName, i.lastName].filter(Boolean).join(" ");
      const address = [i.address1, i.address2, i.address3, [i.postalCode, i.city].filter(Boolean).join(" "), i.state, i.country].filter(Boolean).join("\n");
      sections.push(box(null,
        line(t("Naam"), name),
        ["username", "company", "email", "phone", "ssn", "passportNumber", "licenseNumber"].map((k) => line(t(IDENTITY_LABELS[k]), i[k], { secret: k === "ssn" || k === "passportNumber" })),
        line(t("Adres"), address, { multiline: true })));
    } else if (item.type === 5) {
      const s = item.sshKey;
      sections.push(box(null,
        line(t("Private key"), s.privateKey, { secret: true, mono: true, multiline: true }),
        line(t("Publieke sleutel"), s.publicKey, { mono: true, multiline: true }),
        line(t("Vingerafdruk"), s.keyFingerprint, { mono: true })));
    }

    if (item.notes) sections.push(box(t("Notities"), line(t("Notities"), item.notes, { multiline: true, copyAs: t("Notities") })));

    if (item.fields.length) {
      sections.push(box(t("Eigen velden"),
        item.fields.map((f) => {
          if (f.type === 2) return h("div", { class: "line" }, h("div", { class: "line-text" }, h("div", { class: "label" }, f.name), h("div", { class: "value" }, f.value === "true" ? t("ja") : t("nee"))));
          if (f.type === 3) return h("div", { class: "line" }, h("div", { class: "line-text" }, h("div", { class: "label" }, f.name), h("div", { class: "value muted" }, `→ ${LINKED[f.linkedId] ? t(LINKED[f.linkedId]) : t("gekoppeld veld")}`)));
          if (f.type === 1 && hidden) return null;
          return line(f.name || t("(zonder naam)"), f.value, { secret: f.type === 1, copyAs: f.name || t("Waarde") });
        })));
    }

    if (item.attachments.length) {
      sections.push(box(t("Bijlagen"),
        item.attachments.map((a) =>
          h("div", { class: "line" },
            h("div", { class: "line-text" }, h("div", { class: "value" }, a.fileName), h("div", { class: "label" }, a.sizeName || "")),
            h("div", { class: "line-actions" }, iconButton("download", t("Downloaden"), async (e) => {
              const b = e.currentTarget;
              b.disabled = true;
              try {
                await downloadAttachment(item, a);
              } catch (ex) {
                VXP.toast(ex.message, "err");
              } finally {
                b.disabled = false;
              }
            }))))));
    }

    if (item.passwordHistory.length && !hidden) {
      sections.push(
        h("details", { class: "card" },
          h("summary", {}, t("Wachtwoordgeschiedenis ({n})", { n: item.passwordHistory.length })),
          item.passwordHistory.map((p) => line(fmtDate(p.lastUsedDate) || t("vroeger"), p.password, { secret: true, mono: true, copyAs: t("Wachtwoord") }))),
      );
    }

    sections.push(
      h("p", { class: "muted small pad-x" },
        [
          item.revisionDate ? t("Bijgewerkt {date}", { date: fmtDate(item.revisionDate) }) : "",
          item.creationDate ? t("Aangemaakt {date}", { date: fmtDate(item.creationDate) }) : "",
          item.type === 1 && item.login.passwordRevisionDate ? t("Wachtwoord gewijzigd {date}", { date: fmtDate(item.login.passwordRevisionDate) }) : "",
        ].filter(Boolean).join(" · ")),
    );

    // Knoppen onderaan.
    const buttons = [];
    if (deleted) {
      if (item.edit) {
        buttons.push(h("button", { type: "button", class: "primary", onclick: async () => {
          await call("vx-item-restore", { id: item.id });
          VXP.toast(t("Teruggezet"));
          await VXP.afterChange({ view: "item", id: item.id });
        } }, icon("restore", 16), " ", t("Terugzetten")));
        buttons.push(h("button", { type: "button", class: "danger", onclick: async () => {
          if (!(await confirmBox({ title: t("Definitief verwijderen?"), text: t("\"{name}\" is daarna echt weg, ook in VaultX en je andere apps.", { name: item.name }), ok: t("Definitief verwijderen"), danger: true }))) return;
          await call("vx-item-delete", { id: item.id, permanent: true });
          VXP.toast(t("Definitief verwijderd"));
          await VXP.afterChange();
        } }, icon("trash", 16), " ", t("Definitief verwijderen")));
      }
    } else {
      if (item.edit && !hidden) {
        buttons.push(h("button", { type: "button", onclick: () => VXP.go({ view: "edit", clone: item.id }) }, icon("copy", 16), " ", t("Klonen")));
        if (!item.organizationId && vault.orgs.some((o) => o.open)) {
          buttons.push(h("button", { type: "button", onclick: async () => {
            if (await shareDialog(item, vault)) {
              VXP.toast(t("Verplaatst naar de gedeelde kluis"));
              await VXP.afterChange({ view: "item", id: item.id });
            }
          } }, icon("share", 16), " ", t("Delen")));
        }
      }
      if (item.edit) {
        buttons.push(h("button", { type: "button", class: "danger", onclick: async () => {
          if (!(await confirmBox({ title: t("Naar de prullenbak?"), text: t("\"{name}\" gaat naar de prullenbak. Je kan het daar terugzetten.", { name: item.name }), ok: t("Verwijderen"), danger: true }))) return;
          await call("vx-item-delete", { id: item.id });
          VXP.toast(t("Naar de prullenbak"));
          await VXP.afterChange();
        } }, icon("trash", 16), " ", t("Verwijderen")));
      }
    }
    if (buttons.length) sections.push(h("div", { class: "row pad-x bottom-actions" }, buttons));

    const actions = [];
    if (!deleted && !item.organizationId) {
      const star = iconButton("star", item.favorite ? t("Geen favoriet meer") : t("Favoriet maken"), async () => {
        await call("vx-item-favorite", { id: item.id, favorite: !item.favorite });
        await VXP.reloadVault();
        VXP.show({ view: "item", id: item.id }, { keepStack: true });
      }, { class: item.favorite ? "on" : "", "aria-pressed": String(item.favorite) });
      actions.push(star);
    }
    if (!deleted && item.edit && !hidden) actions.push(iconButton("edit", t("Bewerken"), () => VXP.go({ view: "edit", id: item.id })));

    return { title: t("Item bekijken"), actions, node: h("div", { class: "item-view" }, sections), cleanups };
  };

  /** Host van een URI voor het icoon. */
  function hostOfUri(uri) {
    const s = String(uri || "").trim();
    try {
      const u = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(s) ? s : `https://${s}`);
      return u.protocol === "http:" || u.protocol === "https:" ? u.hostname : null;
    } catch {
      return null;
    }
  }
})();
