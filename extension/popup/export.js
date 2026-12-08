// Popupvenster: kluis exporteren (Instellingen > Kluis exporteren), zoals de Bitwarden-extensie:
// JSON, CSV of JSON met een eigen wachtwoord. Vraagt altijd je master password.
(function () {
  "use strict";
  const VXP = window.VXP;
  const { h, call, icon, errorBox, showError, field, select, download } = VXP;
  const { t, tn } = VXI18n;

  VXP.views.export = async () => {
    const err = errorBox();
    const format = select([["json", t("JSON")], ["csv", t("CSV")], ["encrypted", t("JSON, met wachtwoord beveiligd")]], "encrypted", { "data-autofocus": "" });
    const filePw = h("input", { type: "password", autocomplete: "new-password" });
    const filePw2 = h("input", { type: "password", autocomplete: "new-password" });
    const master = h("input", { type: "password", autocomplete: "current-password", required: true });
    const protectedBox = h("div", {}, field(t("Wachtwoord voor het bestand"), filePw), field(t("Wachtwoord bevestigen"), filePw2));
    const warn = h("p", { class: "small" });
    const go = h("button", { type: "submit", class: "primary" }, icon("download", 16), " ", t("Exporteren"));

    const update = () => {
      const enc = format.value === "encrypted";
      protectedBox.hidden = !enc;
      warn.className = enc ? "muted small" : "warn small";
      warn.textContent = enc
        ? t("Het bestand is versleuteld met dit wachtwoord. Je hebt het nodig om te importeren in Bitwarden, Vaultwarden of VaultX.")
        : t("Dit bestand is niet versleuteld: iedereen die het heeft, ziet je wachtwoorden. Bewaar het niet op een gedeelde plek en verwijder het na gebruik.");
    };
    format.addEventListener("change", update);
    update();

    const form = h(
      "form",
      { class: "edit-form" },
      h("section", { class: "card" },
        field(t("Formaat"), format),
        protectedBox,
        warn,
        h("p", { class: "muted small" }, t("Enkel je eigen items, zonder gedeelde kluizen, prullenbak en bijlagen; passkeys gaan mee. CSV bevat enkel logins en notities."))),
      h("section", { class: "card" }, field(t("Master password"), master)),
      err,
      h("div", { class: "row end pad-x" }, h("button", { type: "button", onclick: () => VXP.back() }, t("Annuleren")), go),
    );
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      showError(err, null);
      if (format.value === "encrypted") {
        if (!filePw.value) return showError(err, new Error(t("Geef een wachtwoord voor het bestand")));
        if (filePw.value !== filePw2.value) return showError(err, new Error(t("De wachtwoorden zijn niet gelijk")));
      }
      go.disabled = true;
      try {
        const res = await call("vx-export", { format: format.value, password: master.value, filePassword: filePw.value });
        download(res.fileName, new TextEncoder().encode(res.data), res.type);
        VXP.toast(tn(res.count, "{n} item geëxporteerd", "{n} items geëxporteerd"));
        if (res.skipped) showError(err, new Error(tn(res.skipped, "{n} item kan niet in CSV (kaart, identiteit of SSH-sleutel): gebruik JSON.", "{n} items kunnen niet in CSV (kaarten, identiteiten of SSH-sleutels): gebruik JSON.")));
        master.value = "";
      } catch (ex) {
        showError(err, ex);
      } finally {
        go.disabled = false;
      }
      return undefined;
    });
    return { title: t("Kluis exporteren"), node: form };
  };
})();
