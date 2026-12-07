// Kaarten en identiteiten invullen (lib/formfill.js): velden herkennen en waarden kiezen.
const test = require("node:test");
const assert = require("node:assert/strict");
const { classify, plan, pickOption, textValue } = require("../lib/formfill.js");

const input = (hints, extra = {}) => ({ tag: "input", type: "text", autocomplete: "", hints: [].concat(hints), maxLength: 0, ...extra });
const sel = (hints, options, extra = {}) => ({ tag: "select", type: "", autocomplete: "", hints: [].concat(hints), options, ...extra });

const CARD = { cardholderName: "Jonas B", brand: "Visa", number: "4111 1111 1111 1111", expMonth: "3", expYear: "2029", code: "123" };
const ID = {
  title: "Mr", firstName: "Jonas", middleName: "", lastName: "Bogaert", username: "jonasb", company: "Lab", email: "j@example.com",
  phone: "+32 470 00 00 00", ssn: "", passportNumber: "", licenseNumber: "", address1: "Straat 1", address2: "bus 2", address3: "",
  postalCode: "9000", city: "Gent", state: "Oost-Vlaanderen", country: "BE",
};

test("autocomplete wint, ook met een section- of shipping-voorvoegsel", () => {
  assert.equal(classify(input("x", { autocomplete: "cc-number" }), "card"), "number");
  assert.equal(classify(input("x", { autocomplete: "section-a shipping postal-code" }), "identity"), "postalCode");
  assert.equal(classify(input("x", { autocomplete: "cc-number" }), "identity"), null, "kaartveld bij een identiteit: niets");
  assert.equal(classify(input("", { type: "email" }), "identity"), "email");
  assert.equal(classify(input("", { type: "password" }), "card"), null);
});

test("hints in het Nederlands, Engels, Duits en Frans", () => {
  assert.equal(classify(input(["kaartnummer"]), "card"), "number");
  assert.equal(classify(input(["Naam op de kaart"]), "card"), "cardholderName");
  assert.equal(classify(input(["cvc"]), "card"), "code");
  assert.equal(classify(input(["Vervaldatum (MM/JJ)"]), "card"), "exp");
  assert.equal(classify(input(["Voornaam"]), "identity"), "firstName");
  assert.equal(classify(input(["Nachname"]), "identity"), "lastName");
  assert.equal(classify(input(["Code postal"]), "identity"), "postalCode");
  assert.equal(classify(input(["Woonplaats"]), "identity"), "city");
  assert.equal(classify(input(["name"]), "identity"), "fullName");
  assert.equal(classify(input(["company_name"]), "identity"), "company");
  assert.equal(classify(input(["zoeken"]), "identity"), null);
});

test("vervaldatum: aparte maand en jaar, of één veld MM/JJ of MM/JJJJ", () => {
  assert.equal(textValue("expMonth", "card", CARD, {}), "03");
  assert.equal(textValue("expYear", "card", CARD, { maxLength: 2 }), "29");
  assert.equal(textValue("expYear", "card", CARD, {}), "2029");
  assert.equal(textValue("exp", "card", CARD, { maxLength: 5 }), "03/29");
  assert.equal(textValue("exp", "card", CARD, { hints: ["MM/YYYY"] }), "03/2029");
  assert.equal(textValue("number", "card", CARD, {}), "4111111111111111");
});

test("keuzelijsten: maand, jaar, land en aanspreking", () => {
  const months = [{ value: "", text: "Maand" }, ...Array.from({ length: 12 }, (_, i) => ({ value: String(i + 1).padStart(2, "0"), text: String(i + 1).padStart(2, "0") }))];
  assert.equal(pickOption("expMonth", "card", CARD, months), "03");
  assert.equal(pickOption("expMonth", "card", CARD, [{ value: "jan", text: "januari" }, { value: "feb", text: "februari" }, { value: "mrt", text: "maart" }]), "mrt");
  assert.equal(pickOption("expYear", "card", CARD, [{ value: "28", text: "28" }, { value: "29", text: "29" }]), "29");
  assert.equal(pickOption("country", "identity", ID, [{ value: "NL", text: "Nederland" }, { value: "BE", text: "België" }]), "BE");
  assert.equal(pickOption("country", "identity", { country: "België" }, [{ value: "nl", text: "Nederland" }, { value: "be", text: "België" }]), "be");
  assert.equal(pickOption("title", "identity", ID, [{ value: "", text: "-" }, { value: "mr", text: "Mr." }]), "mr");
  assert.equal(pickOption("country", "identity", { country: "Atlantis" }, [{ value: "BE", text: "België" }]), null);
});

test("een heel formulier: volledige naam enkel zonder voor- en achternaam, bevestiging van e-mail", () => {
  const form = [
    input(["fname"], { autocomplete: "given-name" }),
    input(["lname"], { autocomplete: "family-name" }),
    input(["name"]),
    input(["email"], { type: "email" }),
    input(["email2", "E-mail bevestigen"], { type: "email" }),
    input(["street"]),
    input(["zip"]),
    input(["city"]),
    sel(["country"], [{ value: "NL", text: "Nederland" }, { value: "BE", text: "België" }]),
    input(["coupon"]),
  ];
  const out = plan(form, "identity", ID).map(({ index, value }) => [index, value]);
  assert.deepEqual(out, [[0, "Jonas"], [1, "Bogaert"], [3, "j@example.com"], [4, "j@example.com"], [5, "Straat 1"], [6, "9000"], [7, "Gent"], [8, "BE"]]);
  const single = plan([input(["Naam"]), input(["E-mail"])], "identity", ID).map((x) => x.value);
  assert.deepEqual(single, ["Jonas Bogaert", "j@example.com"]);
});

test("een kaart: niets in een veld dat niet herkend wordt", () => {
  const form = [
    input(["cc-name"], { autocomplete: "cc-name" }),
    input(["cardnumber"]),
    sel(["exp-month"], [{ value: "1", text: "1" }, { value: "3", text: "3" }]),
    sel(["exp-year"], [{ value: "2028", text: "2028" }, { value: "2029", text: "2029" }]),
    input(["cvc"], { maxLength: 4 }),
    input(["opmerking"]),
  ];
  assert.deepEqual(plan(form, "card", CARD).map(({ index, value }) => [index, value]), [[0, "Jonas B"], [1, "4111111111111111"], [2, "3"], [3, "2029"], [4, "123"]]);
});
