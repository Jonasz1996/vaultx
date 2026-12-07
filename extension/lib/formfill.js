// VaultX Invuller: kaarten en identiteiten invullen in een gewoon formulier (afrekenen, adres,
// registreren), zoals de Bitwarden-extensie. Pure regels om velden te herkennen en waarden te
// kiezen; content.js leest de velden van de pagina en vult in. Herkenning eerst via autocomplete
// (de standaard die browsers zelf gebruiken), dan via naam, id, label en placeholder in het
// Nederlands, Engels, Duits en Frans.
(function (root) {
  "use strict";

  // autocomplete-token -> veld van het item
  const AUTOCOMPLETE = {
    card: {
      "cc-name": "cardholderName",
      "cc-number": "number",
      "cc-exp": "exp",
      "cc-exp-month": "expMonth",
      "cc-exp-year": "expYear",
      "cc-csc": "code",
      "cc-type": "brand",
    },
    identity: {
      "honorific-prefix": "title",
      "given-name": "firstName",
      "additional-name": "middleName",
      "family-name": "lastName",
      name: "fullName",
      organization: "company",
      email: "email",
      tel: "phone",
      "tel-national": "phone",
      "street-address": "street",
      "address-line1": "address1",
      "address-line2": "address2",
      "address-line3": "address3",
      "postal-code": "postalCode",
      "address-level2": "city",
      "address-level1": "state",
      country: "country",
      "country-name": "country",
      username: "username",
    },
  };

  // Naam, id, label of placeholder; de meest specifieke regels eerst.
  const HINTS = {
    card: [
      ["cardholderName", /card.?holder|name.?on.?(the.?)?card|cc.?name|holder.?name|kaart.?houder|naam.?op.?(de.?)?kaart|karten.?inhaber|titulaire/i],
      ["code", /\bcvc|\bcvv|\bcsc\b|cvn|security.?code|beveiligings.?code|controle.?code|pr[üu]f.?(nummer|ziffer)|cryptogramme|card.?code|card.?verification/i],
      ["number", /card.?(number|no\b|num)|cc.?(number|num)|ccnum|kaart.?nummer|karten.?nummer|num[ée]ro.?de.?(la.?)?carte|credit.?card|creditcard/i],
      // "MM/JJ" in het label of de placeholder: maand en jaar in één veld.
      ["exp", /mm\s*\/\s*(yy|jj|aa)/i],
      ["expMonth", /(exp|verval|ablauf|valid|geldig|g[üu]ltig).*(month|mon\b|mm\b|maand|monat|mois)|^(cc.?)?(month|maand|monat|mois)$|exp.?m\b|expmonth/i],
      ["expYear", /(exp|verval|ablauf|valid|geldig|g[üu]ltig).*(year|yy|jj|jaar|jahr|ann[ée]e)|^(cc.?)?(year|jaar|jahr|ann[ée]e)$|exp.?y\b|expyear/i],
      ["exp", /expir|exp.?date|verval.?datum|geldig.?tot|valid.?(thru|through|until)|ablauf|g[üu]ltig.?bis|date.?d.?expiration/i],
      ["brand", /card.?(type|brand)|kaart.?type|soort.?kaart|kartentyp|type.?de.?carte/i],
    ],
    identity: [
      ["email", /e.?mail|courriel/i],
      ["phone", /phone|telefoon|tel\b|telephone|t[ée]l[ée]phone|mobile|mobiel|gsm|handy|portable|telefon/i],
      ["username", /user.?name|gebruikers.?naam|benutzer.?name|identifiant|login.?name/i],
      ["firstName", /first.?name|given.?name|fname|fore.?name|voor.?naam|vorname|pr[ée]nom/i],
      ["middleName", /middle.?name|mname|tweede.?voornaam/i],
      ["lastName", /last.?name|family.?name|sur.?name|lname|achter.?naam|familie.?naam|nach.?name|nom.?de.?famille/i],
      ["company", /company|organi[sz]ation|bedrijf|firma|onderneming|soci[ée]t[ée]|entreprise|unternehmen/i],
      ["address3", /address.?(line)?.?3|addr.?3|adres.?3|adresse.?3/i],
      ["address2", /address.?(line)?.?2|addr.?2|adres.?2|adresse.?2|apartment|appartement|suite|adress.?zusatz|compl[ée]ment/i],
      ["address1", /address.?(line)?.?1|addr.?1|adres.?1|street|straat|stra(ss|ß)e|rue\b|^address$|^adres$|^adresse$|street.?address|huis.?nummer/i],
      ["postalCode", /zip|postal|post.?code|postcode|\bplz\b|code.?postal|postleitzahl/i],
      ["city", /city|town|stad|gemeente|woon.?plaats|plaats|\bort\b|stadt|ville|locality|localit[ée]/i],
      ["state", /state|province|provincie|county|region|bundesland|r[ée]gion|d[ée]partement/i],
      ["country", /country|\bland\b|\bpays\b|countrycode/i],
      ["title", /^title$|honorific|salutation|aanhef|anrede|civilit[ée]/i],
      ["ssn", /\bssn\b|social.?security|rijks.?register|national.?(number|id)|insz/i],
      ["passportNumber", /passport|paspoort|reise.?pass|passeport/i],
      ["licenseNumber", /licen[cs]e|rijbewijs|f[üu]hrerschein|permis/i],
      ["fullName", /full.?name|your.?name|volledige.?naam|^name$|^naam$|^nom$|^name\b/i],
    ],
  };

  const TEXT_TYPES = new Set(["", "text", "email", "tel", "number", "search", "url"]);

  /**
   * Welk veld van het item hoort in dit formulierveld? desc: { tag, type, autocomplete, hints
   * (lijst: naam, id, label, placeholder ...), maxLength }. kind: "card" of "identity". Geeft de
   * naam van het veld of null.
   */
  function classify(desc, kind) {
    if (!desc || !AUTOCOMPLETE[kind]) return null;
    const tag = String(desc.tag || "input").toLowerCase();
    const type = String(desc.type || "").toLowerCase();
    if (tag === "input" && !TEXT_TYPES.has(type)) return null;
    // autocomplete="section-x shipping street-address": het laatste herkende token telt.
    // ("off" zegt niets over het soort veld: dan beslissen de hints.)
    const tokens = String(desc.autocomplete || "").toLowerCase().split(/\s+/).filter(Boolean);
    for (const tok of tokens.reverse()) {
      const f = AUTOCOMPLETE[kind][tok];
      if (f) return f;
    }
    if (kind === "identity" && type === "email") return "email";
    if (kind === "identity" && type === "tel") return "phone";
    // Elke bron apart (naam, id, label, placeholder): zo werken regels als ^name$ ook.
    const texts = (Array.isArray(desc.hints) ? desc.hints : [desc.hints]).map((x) => String(x || "").trim()).filter(Boolean);
    if (!texts.length) return null;
    for (const [field, re] of HINTS[kind]) if (texts.some((x) => re.test(x))) return field;
    return null;
  }

  const pad2 = (s) => String(s).padStart(2, "0");

  /** Waarde voor een tekstveld (null: niets in te vullen). */
  function textValue(field, kind, item, desc) {
    const v = (k) => String((item && item[k]) || "").trim();
    const max = Number(desc && desc.maxLength) > 0 ? Number(desc.maxLength) : 0;
    if (kind === "card") {
      const month = v("expMonth") ? pad2(Number(v("expMonth")) || v("expMonth")) : "";
      const year4 = v("expYear").length === 2 ? `20${v("expYear")}` : v("expYear");
      const year2 = year4.slice(-2);
      if (field === "expMonth") return month || null;
      if (field === "expYear") return year4 ? (max && max <= 2 ? year2 : year4) : null;
      if (field === "exp") {
        if (!month || !year4) return null;
        const hint = [].concat((desc && desc.hints) || []).join(" ");
        const long = (max && max >= 7) || /yyyy|jjjj|aaaa/i.test(hint);
        return `${month}/${long ? year4 : year2}`;
      }
      if (field === "number") return v("number").replace(/\s+/g, "") || null;
      return v(field) || null;
    }
    if (field === "fullName") return [v("firstName"), v("middleName"), v("lastName")].filter(Boolean).join(" ") || null;
    if (field === "street") return [v("address1"), v("address2"), v("address3")].filter(Boolean).join("\n") || null;
    if (field === "title") return v("title") || null;
    return v(field) || null;
  }

  const MONTHS = [
    ["jan", "januari", "january", "januar", "janvier"],
    ["feb", "februari", "february", "februar", "février", "fevrier", "fév"],
    ["mar", "maart", "march", "märz", "maerz", "mars", "mrt"],
    ["apr", "april", "avril"],
    ["mei", "may", "mai"],
    ["jun", "juni", "june", "juin"],
    ["jul", "juli", "july", "juillet"],
    ["aug", "augustus", "august", "août", "aout"],
    ["sep", "september", "septembre", "sept"],
    ["okt", "oktober", "october", "octobre", "oct"],
    ["nov", "november", "novembre"],
    ["dec", "december", "dezember", "décembre", "decembre", "déc", "dez"],
  ];

  /**
   * Een optie van een keuzelijst die bij de waarde past (value of tekst), of null.
   * options: [{ value, text }].
   */
  function pickOption(field, kind, item, options) {
    const list = Array.isArray(options) ? options : [];
    const norm = (s) => String(s || "").trim().toLowerCase().replace(/\.$/, "");
    const raw = textValue(field, kind, item, {});
    if (!raw) return null;
    const want = norm(raw);
    if (kind === "card" && field === "expMonth") {
      const n = Number(raw);
      const names = MONTHS[n - 1] || [];
      const hit = list.find((o) => Number(o.value) === n && norm(o.value) !== "") ||
        list.find((o) => Number(norm(o.text).replace(/\D+.*$/, "")) === n) ||
        list.find((o) => names.some((m) => norm(o.text).startsWith(m)));
      return hit ? hit.value : null;
    }
    if (kind === "card" && field === "expYear") {
      const y4 = raw;
      const y2 = raw.slice(-2);
      const hit = list.find((o) => norm(o.value) === y4 || norm(o.text) === y4) || list.find((o) => norm(o.value) === y2 || norm(o.text) === y2);
      return hit ? hit.value : null;
    }
    const exact = list.find((o) => norm(o.value) === want || norm(o.text) === want);
    if (exact) return exact.value;
    if (want.length >= 3) {
      const starts = list.find((o) => norm(o.text).startsWith(want) || (norm(o.text).length >= 3 && want.startsWith(norm(o.text))));
      if (starts) return starts.value;
    }
    return null;
  }

  /**
   * Alles wat in te vullen is. descs: de velden van het formulier, in volgorde. Geeft
   * [{ index, value }]. Volledige naam enkel als er geen aparte voor- of achternaam is; een
   * vervaldatum in één veld enkel als er geen aparte maand en jaar zijn.
   */
  function plan(descs, kind, item) {
    const found = (descs || []).map((d) => classify(d, kind));
    const has = (f) => found.includes(f);
    const out = [];
    const used = new Set();
    found.forEach((field, index) => {
      if (!field) return;
      if (field === "fullName" && (has("firstName") || has("lastName"))) return;
      if (field === "exp" && has("expMonth") && has("expYear")) return;
      if (field === "street" && has("address1")) return;
      // Een veld van het item maar één keer (behalve e-mail en telefoon: bevestigingsvelden).
      const once = !["email", "phone"].includes(field);
      if (once && used.has(field)) return;
      const d = descs[index];
      const value = String(d.tag || "").toLowerCase() === "select" ? pickOption(field, kind, item, d.options) : textValue(field, kind, item, d);
      if (value == null || value === "") return;
      used.add(field);
      out.push({ index, field, value });
    });
    return out;
  }

  const api = { classify, textValue, pickOption, plan };
  root.VXFormFill = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
