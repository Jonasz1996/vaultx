// Popupvenster, tabblad "Send": tekst of een bestand delen met een link, zoals in de
// Bitwarden-extensie. De achtergrond (bg/send.js) versleutelt; de sleutel zit enkel in de link.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { h, call, icon, iconButton, copy, confirmBox, errorBox, showError, field, select, fmtDate, bytesToB64, modal } = VXP;
  const { t, tn, nl } = VXI18n;

  const HOUR = 3600_000;
  const DAY = 24 * HOUR;
  const DELETION = [[HOUR, nl("1 uur")], [DAY, nl("1 dag")], [2 * DAY, nl("2 dagen")], [3 * DAY, nl("3 dagen")], [7 * DAY, nl("7 dagen")], [14 * DAY, nl("14 dagen")], [30 * DAY, nl("30 dagen")]];
  const EXPIRATION = [[0, nl("Nooit")], [HOUR, nl("1 uur")], [DAY, nl("1 dag")], [2 * DAY, nl("2 dagen")], [3 * DAY, nl("3 dagen")], [7 * DAY, nl("7 dagen")], [30 * DAY, nl("30 dagen")]];
  const SEND_FILE_MAX_MB = 100;

  /** Waarom een Send niet (meer) opengaat, of "". */
  function stateOf(s) {
    const now = Date.now();
    if (s.disabled) return t("uitgeschakeld");
    if (s.expirationDate && new Date(s.expirationDate).getTime() <= now) return t("verlopen");
    if (s.maxAccessCount && s.accessCount >= s.maxAccessCount) return t("maximum bereikt");
    if (s.deletionDate && new Date(s.deletionDate).getTime() <= now) return t("verwijderd");
    return "";
  }

  // ---------------------------------------------------------------- lijst

  VXP.views.send = async () => {
    const res = await call("vx-sends");
    const st = VXP.state;
    const ui = st.ui.send || { q: "", type: "" };
    const nodes = [];
    if (!res.enabled) {
      nodes.push(h("div", { class: "empty pad" }, h("p", {}, t("Send staat uit in VaultX.")), h("p", { class: "muted small" }, t("Een beheerder zet het aan in VaultX: Instellingen > Plugins > Send."))));
      return { node: h("div", { class: "send-view" }, nodes) };
    }
    if (res.offline) nodes.push(h("p", { class: "warn small pad-x" }, t("VaultX is niet bereikbaar: dit is de lijst van de laatste synchronisatie.")));
    const search = h("input", { type: "search", class: "search", placeholder: t("Zoeken in Sends"), "aria-label": t("Zoeken in Sends"), value: ui.q, "data-autofocus": "" });
    const kind = select([["", t("Alle soorten")], ["0", t("Tekst")], ["1", t("Bestand")]], ui.type, { "aria-label": t("Soort"), class: "mini" });
    const list = h("ul", { class: "items" });
    const counter = h("p", { class: "muted small pad-x", "aria-live": "polite" });

    const render = () => {
      const q = search.value.trim().toLowerCase();
      const rows = res.sends.filter((s) => (kind.value === "" || String(s.type) === kind.value) && (!q || `${s.name} ${s.notes}`.toLowerCase().includes(q)));
      counter.textContent = tn(rows.length, "{n} Send", "{n} Sends");
      list.replaceChildren(
        ...rows.map((s) => {
          const state = stateOf(s);
          const sub = [
            state,
            s.password ? t("wachtwoord") : "",
            s.deletionDate ? t("weg op {date}", { date: fmtDate(s.deletionDate) }) : "",
            s.maxAccessCount ? t("{count} van {max} keer geopend", { count: s.accessCount, max: s.maxAccessCount }) : tn(s.accessCount, "{n} keer geopend", "{n} keer geopend"),
          ].filter(Boolean).join(" · ");
          return h("li", { class: "item-row" },
            h("button", { type: "button", class: "item-main", onclick: () => VXP.go({ view: "sendEdit", id: s.id }) },
              h("span", { class: "item-icon" }, icon(s.type === 1 ? "clip" : "note", 20)),
              h("span", { class: "who" }, h("span", { class: "name" }, s.name), h("span", { class: "sub muted" }, sub))),
            h("span", { class: "row-actions" },
              iconButton("copy", t("Link kopiëren"), () => copy(s.link, t("Link")))));
        }),
      );
      if (!rows.length) list.append(h("li", { class: "muted small pad" }, res.sends.length ? t("Geen Sends gevonden.") : t("Nog geen Sends. Deel tekst of een bestand met een link die vanzelf verdwijnt.")));
      VXP.saveUi({ send: { q: search.value, type: kind.value } });
    };
    search.addEventListener("input", render);
    kind.addEventListener("change", render);
    render();
    const newSend = async () => {
      const type = await modal((close) =>
        h("div", {},
          h("h2", {}, t("Nieuwe Send")),
          h("div", { class: "choices" },
            h("button", { type: "button", onclick: () => close(0) }, icon("note"), " ", t("Tekst")),
            h("button", { type: "button", onclick: () => close(1) }, icon("clip"), " ", t("Bestand"))),
          h("div", { class: "row end" }, h("button", { type: "button", onclick: () => close(null) }, t("Annuleren")))),
      { label: t("Nieuwe Send") });
      if (type === 0 || type === 1) VXP.go({ view: "sendEdit", type });
    };
    nodes.push(
      h("div", { class: "toolbar" },
        h("div", { class: "search-row" }, h("span", { class: "search-icon" }, icon("search", 16)), search,
          iconButton("plus", t("Nieuwe Send"), newSend, { class: "accent" })),
        h("div", { class: "filter-row" }, kind)),
      counter,
      list,
    );
    return { node: h("div", { class: "send-view" }, nodes) };
  };

  // ---------------------------------------------------------------- nieuw of bewerken

  VXP.views.sendEdit = async (route) => {
    let existing = null;
    if (route.id) {
      const res = await call("vx-sends");
      existing = res.sends.find((s) => s.id === route.id) || null;
      if (!existing) throw new Error(t("Send niet gevonden"));
    }
    const type = existing ? existing.type : route.type === 1 ? 1 : 0;
    const err = errorBox();
    const name = h("input", { type: "text", required: true, value: existing?.name || "", "data-autofocus": "" });
    const text = h("textarea", { rows: 5 }, existing?.text || "");
    const hidden = h("input", { type: "checkbox", checked: Boolean(existing?.hidden) });
    const file = h("input", { type: "file", "aria-label": t("Bestand kiezen") });
    const keep = [["", t("Ongewijzigd")]];
    const deletion = select(existing ? keep.concat(DELETION.map(([v, l]) => [v, t(l)])) : DELETION.map(([v, l]) => [v, t(l)]), existing ? "" : 7 * DAY);
    const expiration = select(existing ? keep.concat(EXPIRATION.map(([v, l]) => [v, t(l)])) : EXPIRATION.map(([v, l]) => [v, t(l)]), existing ? "" : 0);
    const maxAccess = h("input", { type: "number", min: 1, step: 1, inputmode: "numeric", value: existing?.maxAccessCount || "" });
    const password = h("input", { type: "password", autocomplete: "new-password", placeholder: existing?.password ? t("Ongewijzigd") : "" });
    const notes = h("textarea", { rows: 3 }, existing?.notes || "");
    const hideEmail = h("input", { type: "checkbox", checked: Boolean(existing?.hideEmail) });
    const disabled = h("input", { type: "checkbox", checked: Boolean(existing?.disabled) });
    const copyAfter = h("input", { type: "checkbox", checked: true });
    const save = h("button", { type: "submit", class: "primary" }, t("Opslaan"));

    const when = (sel, current) => {
      if (sel.value === "") return current || null;
      const ms = Number(sel.value);
      return ms ? new Date(Date.now() + ms).toISOString() : null;
    };

    const form = h(
      "form",
      { class: "edit-form" },
      h("section", { class: "card" },
        field(t("Naam"), name),
        type === 0
          ? [field(t("Tekst"), text), h("label", { class: "check small" }, hidden, ` ${t("Tekst standaard verbergen")}`)]
          : existing
            ? h("p", { class: "small" }, icon("clip", 14), " ", existing.fileName, existing.sizeName ? h("span", { class: "muted" }, ` (${existing.sizeName})`) : null)
            : field(t("Bestand"), file, t("Hoogstens {mb} MB. Het bestand gaat versleuteld naar VaultX.", { mb: SEND_FILE_MAX_MB }))),
      h("section", { class: "card" },
        h("h2", { class: "card-title" }, t("Opties")),
        field(t("Verwijderdatum"), deletion, existing?.deletionDate ? t("Nu: {date}", { date: fmtDate(existing.deletionDate) }) : t("Dan verdwijnt de Send voorgoed (hoogstens 31 dagen).")),
        field(t("Vervaldatum"), expiration, existing?.expirationDate ? t("Nu: {date}", { date: fmtDate(existing.expirationDate) }) : t("Daarna opent de link niet meer.")),
        field(t("Maximum aantal keer openen"), maxAccess, existing ? tn(existing.accessCount, "Nu {n} keer geopend", "Nu {n} keer geopend") : null),
        field(t("Wachtwoord"), password, t("Ontvangers geven dit wachtwoord om de Send te openen.")),
        existing?.password
          ? h("button", { type: "button", class: "link small", onclick: async () => {
              if (!(await confirmBox({ title: t("Wachtwoord weghalen?"), text: t("Iedereen met de link kan de Send dan openen."), ok: t("Weghalen"), danger: true }))) return;
              try {
                await call("vx-send-remove-password", { id: existing.id });
                VXP.toast(t("Wachtwoord weggehaald"));
                await VXP.show(VXP.state.route, { keepStack: true });
              } catch (ex) {
                showError(err, ex);
              }
            } }, t("Wachtwoord weghalen"))
          : null,
        field(t("Notities"), notes, t("Enkel voor jou, niet voor de ontvanger.")),
        h("label", { class: "check small" }, hideEmail, ` ${t("Mijn e-mailadres verbergen voor ontvangers")}`),
        h("label", { class: "check small" }, disabled, ` ${t("Uitschakelen: niemand kan de Send openen")}`),
        h("label", { class: "check small" }, copyAfter, ` ${t("Link kopiëren na opslaan")}`)),
      err,
      h("div", { class: "row end pad-x" },
        existing
          ? h("button", { type: "button", class: "danger", onclick: async () => {
              if (!(await confirmBox({ title: t("Send verwijderen?"), text: t("De link werkt daarna niet meer."), ok: t("Verwijderen"), danger: true }))) return;
              try {
                await call("vx-send-delete", { id: existing.id });
                VXP.toast(t("Send verwijderd"));
                await VXP.back();
              } catch (ex) {
                showError(err, ex);
              }
            } }, t("Verwijderen"))
          : null,
        h("button", { type: "button", onclick: () => VXP.back() }, t("Annuleren")),
        save),
    );

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      showError(err, null);
      save.disabled = true;
      try {
        const max = maxAccess.value.trim() ? Number(maxAccess.value) : null;
        if (max !== null && (!Number.isInteger(max) || max < 1)) throw new Error(t("Het maximum aantal keer openen moet minstens 1 zijn"));
        const send = {
          id: existing?.id || null,
          type,
          name: name.value,
          text: text.value,
          hidden: hidden.checked,
          notes: notes.value,
          password: password.value,
          maxAccessCount: max,
          deletionDate: when(deletion, existing?.deletionDate),
          expirationDate: when(expiration, existing?.expirationDate),
          hideEmail: hideEmail.checked,
          disabled: disabled.checked,
        };
        let upload;
        if (type === 1 && !existing) {
          const f = file.files && file.files[0];
          if (!f) throw new Error(t("Kies een bestand"));
          if (f.size > SEND_FILE_MAX_MB * 1024 * 1024) throw new Error(t("Bestanden mogen maximaal {mb} MB zijn", { mb: SEND_FILE_MAX_MB }));
          upload = { fileName: f.name, data: bytesToB64(new Uint8Array(await f.arrayBuffer())) };
        }
        const res = await call("vx-send-save", { send, file: upload });
        if (copyAfter.checked && res.link) await copy(res.link, t("Link"));
        else VXP.toast(t("Send opgeslagen"));
        await VXP.back();
      } catch (ex) {
        showError(err, ex);
        save.disabled = false;
      }
    });

    return {
      title: existing ? t("Send bewerken") : type === 1 ? t("Nieuwe Send (bestand)") : t("Nieuwe Send (tekst)"),
      actions: existing ? [iconButton("copy", t("Link kopiëren"), () => copy(existing.link, t("Link")))] : [],
      node: form,
    };
  };
})();
