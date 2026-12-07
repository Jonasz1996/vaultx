// Talen van VaultX Invuller: Nederlands en Engels, volgens de taal van de browser of de keuze in
// Instellingen. De Nederlandse tekst is de sleutel (zo blijft de code leesbaar); EN hieronder
// vertaalt elke tekst. Een test (test/i18n.test.js) zoekt elke t("..."), tn(...) en nl("...") in
// de broncode en eist een Engelse vertaling.
//
//   t("Kluis")                         -> "Vault" in het Engels
//   t("Gesynchroniseerd {when}", { when })
//   tn(n, "{n} item", "{n} items")     enkelvoud of meervoud
//   nl("Login")                        markeert een tekst om later met t() te vertalen (tabellen)
//
// Geladen in de achtergrond, het popupvenster en de content scripts (geïsoleerde wereld: de
// pagina ziet hier niets van).
(function (root) {
  "use strict";

  const LANGS = ["nl", "en"];
  let lang = "nl";

  function uiLanguage() {
    try {
      const ext = root.browser ?? root.chrome;
      const l = ext && ext.i18n && ext.i18n.getUILanguage ? ext.i18n.getUILanguage() : "";
      if (l) return String(l).toLowerCase();
    } catch {
      /* geen extensie-API (tests) */
    }
    return String((root.navigator && root.navigator.language) || "en").toLowerCase();
  }

  /** De taal die geldt: "nl" of "en" gekozen in Instellingen, anders die van de browser. */
  function detect(pref) {
    if (LANGS.includes(pref)) return pref;
    return uiLanguage().startsWith("nl") ? "nl" : "en";
  }

  function setLang(l) {
    lang = l === "en" ? "en" : "nl";
    return lang;
  }

  function getLang() {
    return lang;
  }

  /** Voor datums en getallen. */
  function locale() {
    if (lang === "nl") return "nl-BE";
    const ui = uiLanguage();
    return ui.startsWith("en") ? ui : "en-GB";
  }

  function fill(s, vars) {
    if (!vars) return s;
    return s.replace(/\{(\w+)\}/g, (m, k) => (Object.prototype.hasOwnProperty.call(vars, k) ? String(vars[k]) : m));
  }

  const warned = new Set();

  function t(s, vars) {
    let text = s;
    if (lang === "en") {
      if (Object.prototype.hasOwnProperty.call(EN, s)) text = EN[s];
      else if (s && !warned.has(s)) {
        // Een tekst zonder vertaling: de e2e-test faalt op deze melding in de console.
        warned.add(s);
        if (root.console) root.console.warn(`VaultX i18n: geen Engelse vertaling voor ${JSON.stringify(s)}`);
      }
    }
    return fill(text, vars);
  }

  function tn(n, one, many, vars) {
    return t(n === 1 ? one : many, { n, ...(vars || {}) });
  }

  const nl = (s) => s;

  // ---------------------------------------------------------------- Engels

  const EN = {
    // achtergrond
    "Nog niet ingesteld": "Not set up yet",
    "Fout {status}": "Error {status}",
    "Afgemeld bij VaultX": "Logged out of VaultX",
    "VaultX antwoordt niet zoals verwacht ({status})": "VaultX did not answer as expected ({status})",
    "Meld je eerst aan": "Log in first",
    "Master password klopt niet": "Wrong master password",
    "niet aangemeld bij VaultX via Authentik. Meld je aan en ontgrendel opnieuw.": "not logged in to VaultX via Authentik. Log in and unlock again.",
    "Onverwachte sleutel": "Unexpected key",
    "Ontgrendelen met Authentik geldt niet meer.": "Unlocking with Authentik is no longer valid.",
    "Je bent afgemeld bij Authentik.": "You were logged out of Authentik.",
    "Dit apparaat werd ingetrokken.": "This device was revoked.",
    "(zonder naam)": "(no name)",
    "VaultX-profiel: te veel gelijktijdige wijzigingen, probeer zo opnieuw": "VaultX profile: too many simultaneous changes, try again in a moment",
    "VaultX-profiel staat uit in VaultX (Instellingen > Plugins).": "The VaultX profile is turned off in VaultX (Instellingen > Plugins).",
    "De bladwijzers in VaultX zijn niet te lezen met deze kluis. Kies 'Deze browser naar VaultX schrijven' om opnieuw te beginnen.": "The bookmarks in VaultX cannot be read with this vault. Choose 'Write this browser to VaultX' to start over.",
    "Eerst ontgrendelen": "Unlock first",
    "De kluis is vergrendeld": "The vault is locked",
    "Item niet gevonden": "Item not found",
    "Geef je master password": "Enter your master password",
    "Geef het item een naam": "Give the item a name",
    "Je mag dit item niet bewerken": "You may not edit this item",
    "De sleutel van deze gedeelde kluis is niet geopend": "The key of this shared vault is not open",
    "Kies minstens één collectie": "Choose at least one collection",
    "Dit item zit al in een gedeelde kluis": "This item is already in a shared vault",
    "bijlage": "attachment",
    "Bijlage \"{name}\" heeft geen eigen sleutel en kan niet mee; verwijder ze eerst.": "Attachment \"{name}\" has no key of its own and cannot move along; delete it first.",
    "Je mag dit item niet verwijderen": "You may not delete this item",
    "Geef de map een naam": "Give the folder a name",
    "Downloaden mislukt ({status})": "Download failed ({status})",
    "Kies een bestand": "Choose a file",
    "Bijlagen mogen maximaal {mb} MB zijn": "Attachments may be at most {mb} MB",
    "Uploaden mislukt ({status})": "Upload failed ({status})",
    // content script
    "VaultX: kies een login": "VaultX: choose a login",
    "Sluiten": "Close",
    "VaultX: inloggen lukte niet. Wachtwoord klopt niet meer?": "VaultX: login failed. Password no longer correct?",
    "VaultX: inloggen lukte niet": "VaultX: login failed",
    "\"{name}\": wachtwoord klopt niet meer? VaultX probeert het niet opnieuw. Pas het item aan in je kluis.": "\"{name}\": password no longer correct? VaultX will not try again. Update the item in your vault.",
    "Wachtwoord klopt niet meer? VaultX probeert het niet opnieuw. Pas het item aan in je kluis.": "Password no longer correct? VaultX will not try again. Update the item in your vault.",
    // crypto
    "De server vraagt te weinig PBKDF2-iteraties; geweigerd.": "The server asks for too few PBKDF2 iterations; refused.",
    "De server vraagt te zwakke Argon2id-instellingen; geweigerd.": "The server asks for Argon2id settings that are too weak; refused.",
    "Argon2id is niet geladen": "Argon2id is not loaded",
    "Onbekende sleutelafleiding": "Unknown key derivation",
    "Onbekend versleutelingsformaat": "Unknown encryption format",
    "Verkeerde sleutel": "Wrong key",
    "Onverwachte user key": "Unexpected user key",
    "Naamloos": "Untitled",
    "Onbekend bestandsformaat": "Unknown file format",
    "Bijlage niet gevonden": "Attachment not found",
    "bestand": "file",
    // bewerken
    "Dhr.": "Mr",
    "Mevr.": "Mrs",
    "Mej.": "Ms",
    "Mx.": "Mx",
    "Dr.": "Dr",
    "Tekst": "Text",
    "Verborgen": "Hidden",
    "Ja of nee": "Yes or no",
    "Standaard (zelfde host)": "Default (same host)",
    "Basisdomein": "Base domain",
    "Host": "Host",
    "Begint met": "Starts with",
    "Exact": "Exact",
    "Reguliere expressie": "Regular expression",
    "Nooit": "Never",
    "Tonen": "Show",
    "Genereren": "Generate",
    "Wachtwoord vervangen?": "Replace password?",
    "Het huidige wachtwoord gaat naar de wachtwoordgeschiedenis van het item.": "The current password goes to the item's password history.",
    "Vervangen": "Replace",
    "Website {n}": "Website {n}",
    "Herkennen": "Match detection",
    "Website verwijderen": "Remove website",
    "Website toevoegen": "Add website",
    "Websites": "Websites",
    "VaultX vult in op exact dezelfde host en poort (strenger dan Bitwarden); Basisdomein en Host betekenen hier hetzelfde.": "VaultX fills in on exactly the same host and port (stricter than Bitwarden); Base domain and Host mean the same here.",
    "{name}: gekoppeld veld (bewerk dit in de webkluis)": "{name}: linked field (edit it in the web vault)",
    "Soort veld": "Field type",
    "Naam": "Name",
    "Naam van veld {n}": "Name of field {n}",
    "Waarde van veld {n}": "Value of field {n}",
    "Waarde": "Value",
    "Veld verwijderen": "Remove field",
    "Veld toevoegen": "Add field",
    "Eigen velden": "Custom fields",
    "{name} - kopie": "{name} - copy",
    "Collecties": "Collections",
    "Geen map": "No folder",
    "Map": "Folder",
    "Mijn kluis": "My vault",
    "Eigenaar": "Owner",
    "Gebruikersnaam genereren": "Generate username",
    "Stel de gebruikersnaam eerst in bij Generator.": "Set up the username under Generator first.",
    "Gebruikersnaam": "Username",
    "Wachtwoord": "Password",
    "Verificatiecode (TOTP)": "Verification code (TOTP)",
    "Sleutel of otpauth://-link": "Key or otpauth:// link",
    "Merk": "Brand",
    "Vervalmaand": "Expiration month",
    "Naam van de kaarthouder": "Cardholder name",
    "Nummer": "Number",
    "Vervaljaar": "Expiration year",
    "Beveiligingscode": "Security code",
    "Aanspreking": "Title",
    "Adres": "Address",
    "Private key": "Private key",
    "Publieke sleutel": "Public key",
    "Vingerafdruk": "Fingerprint",
    "Notities": "Notes",
    "Favoriet": "Favorite",
    "Master password opnieuw vragen": "Master password re-prompt",
    "Opties": "Options",
    "Bijlagen ({n})": "Attachments ({n})",
    "Opslaan": "Save",
    "Annuleren": "Cancel",
    "Opgeslagen": "Saved",
    "Nieuw item": "New item",
    "Item bewerken": "Edit item",
    "Bestand kiezen": "Choose file",
    "Uploaden": "Upload",
    "Bijlage toegevoegd": "Attachment added",
    "Bijlage verwijderen": "Delete attachment",
    "Bijlage verwijderen?": "Delete attachment?",
    "\"{name}\" is daarna weg.": "\"{name}\" will be gone.",
    "Verwijderen": "Delete",
    "Bijlagen": "Attachments",
    "Nog geen bijlagen.": "No attachments yet.",
    "Bijlage toevoegen": "Add attachment",
    "Versleuteld in de extensie, voor het naar VaultX gaat. Hoogstens 100 MB.": "Encrypted in the extension before it goes to VaultX. At most 100 MB.",
    // generator
    "Wachtzin": "Passphrase",
    "Willekeurig woord": "Random word",
    "E-mail met plus-adres": "Plus addressed email",
    "Catch-all e-mail": "Catch-all email",
    "Vul eerst je e-mailadres of domein in.": "Fill in your email address or domain first.",
    "Sterkte: ongeveer {bits} bits": "Strength: about {bits} bits",
    "Lengte": "Length",
    "Minimum cijfers": "Minimum numbers",
    "Minimum symbolen": "Minimum special",
    "Geen tekens die op elkaar lijken (I, l, 1, O, 0)": "Avoid ambiguous characters (I, l, 1, O, 0)",
    "Scheidingsteken": "Word separator",
    "Aantal woorden": "Number of words",
    "Hoofdletters": "Capitalize",
    "Cijfer toevoegen": "Include number",
    "Soort": "Type",
    "Hoofdletter": "Capitalize",
    "Cijfers toevoegen": "Include number",
    "E-mailadres": "Email address",
    "Wordt jij+willekeurig@domein; je mail komt gewoon bij jou aan.": "Becomes you+random@domain; the mail still arrives with you.",
    "Domein": "Domain",
    "Voor een domein dat alle mail naar jou stuurt (catch-all).": "For a domain that sends all mail to you (catch-all).",
    "Opnieuw genereren": "Regenerate",
    "Kopiëren": "Copy",
    "Geschiedenis": "History",
    "Nog niets gegenereerd.": "Nothing generated yet.",
    "Versleuteld met je kluis bewaard (hoogstens 100), enkel in deze browser.": "Kept encrypted with your vault (at most 100), only in this browser.",
    "Geschiedenis wissen": "Clear history",
    "Geschiedenis wissen?": "Clear history?",
    "Alle gegenereerde waarden in deze lijst zijn daarna weg.": "All generated values in this list will be gone.",
    "Wissen": "Clear",
    "Geschiedenis van de generator": "Generator history",
    // item
    "Voornaam": "First name",
    "Tweede voornaam": "Middle name",
    "Achternaam": "Last name",
    "Bedrijf": "Company",
    "E-mail": "Email",
    "Telefoon": "Phone",
    "Rijksregisternummer": "Social Security number",
    "Paspoortnummer": "Passport number",
    "Rijbewijsnummer": "License number",
    "Adres 1": "Address 1",
    "Adres 2": "Address 2",
    "Adres 3": "Address 3",
    "Postcode": "Zip / Postal code",
    "Gemeente": "City / Town",
    "Provincie of staat": "State / Province",
    "Land": "Country",
    "Verbergen": "Hide",
    "{what} kopiëren": "Copy {what}",
    "ongeldige sleutel": "invalid key",
    "{s} s": "{s} s",
    "Verificatiecode kopiëren": "Copy verification code",
    "Verificatiecode": "Verification code",
    "Naar een gedeelde kluis": "Move to a shared vault",
    "Je hebt geen gedeelde kluis met een collectie waarin je mag schrijven.": "You have no shared vault with a collection you can write to.",
    "OK": "OK",
    "Gedeelde kluis": "Shared vault",
    "Verplaatsen": "Move",
    "\"{name}\" gaat naar de gedeelde kluis en is daarna niet meer enkel van jou. Bijlagen gaan mee.": "\"{name}\" moves to the shared vault and is no longer yours alone. Attachments move along.",
    "Een deel van dit item is niet te ontsleutelen.": "Part of this item cannot be decrypted.",
    "In de prullenbak sinds {date}.": "In the trash since {date}.",
    "Je mag het wachtwoord van dit item niet zien (gedeelde kluis), wel invullen.": "You may not see the password of this item (shared vault), but you can fill it in.",
    "Passkey": "Passkey",
    "Website": "Website",
    "Openen": "Open",
    "Vervaldatum": "Expiration",
    "ja": "yes",
    "nee": "no",
    "gekoppeld veld": "linked field",
    "Downloaden": "Download",
    "Wachtwoordgeschiedenis ({n})": "Password history ({n})",
    "vroeger": "earlier",
    "Bijgewerkt {date}": "Updated {date}",
    "Aangemaakt {date}": "Created {date}",
    "Wachtwoord gewijzigd {date}": "Password updated {date}",
    "Teruggezet": "Restored",
    "Terugzetten": "Restore",
    "Definitief verwijderen?": "Delete permanently?",
    "\"{name}\" is daarna echt weg, ook in VaultX en je andere apps.": "\"{name}\" will really be gone, also in VaultX and your other apps.",
    "Definitief verwijderen": "Delete permanently",
    "Definitief verwijderd": "Permanently deleted",
    "Klonen": "Clone",
    "Verplaatst naar de gedeelde kluis": "Moved to the shared vault",
    "Delen": "Share",
    "Naar de prullenbak?": "Move to trash?",
    "\"{name}\" gaat naar de prullenbak. Je kan het daar terugzetten.": "\"{name}\" goes to the trash. You can restore it from there.",
    "Naar de prullenbak": "Moved to trash",
    "Geen favoriet meer": "Remove from favorites",
    "Favoriet maken": "Add to favorites",
    "Bewerken": "Edit",
    "Item bekijken": "View item",
    "{n} passkey bewaard": "{n} passkey saved",
    "{n} passkeys bewaard": "{n} passkeys saved",
    // instellingen
    "1 minuut": "1 minute",
    "5 minuten": "5 minutes",
    "15 minuten": "15 minutes",
    "30 minuten": "30 minutes",
    "1 uur": "1 hour",
    "4 uur": "4 hours",
    "12 uur": "12 hours",
    "Als de computer vergrendelt": "On system lock",
    "Als de browser sluit": "When the browser closes",
    "10 seconden": "10 seconds",
    "20 seconden": "20 seconds",
    "30 seconden": "30 seconds",
    "2 minuten": "2 minutes",
    "gesynchroniseerd {when}": "synced {when}",
    "nog niet gesynchroniseerd": "not synced yet",
    "VaultX-profiel": "VaultX profile",
    "Ingesteld door je beheerder": "Set by your administrator",
    "Bladwijzers en instellingen syncen met VaultX": "Sync bookmarks and settings with VaultX",
    "versie {n}": "version {n}",
    "Versleuteld met je kluis: VaultX bewaart enkel een blob die alleen jouw browsers kunnen lezen.": "Encrypted with your vault: VaultX only keeps a blob that only your browsers can read.",
    "{n} bladwijzer(s) kan deze browser niet tonen; ze blijven in VaultX voor je andere browsers.": "This browser cannot show {n} bookmark(s); they stay in VaultX for your other browsers.",
    "Deze browser zou {removed} van de {total} bladwijzers in VaultX weghalen. Klopt dat?": "This browser would remove {removed} of the {total} bookmarks in VaultX. Is that right?",
    "Toch doorvoeren": "Apply anyway",
    "Terughalen uit VaultX": "Restore from VaultX",
    "Deze browser naar VaultX schrijven": "Write this browser to VaultX",
    "Profiel nu syncen": "Sync profile now",
    "Vorige versies": "Previous versions",
    "Bewaarde versies van je bladwijzers, de nieuwste eerst. Terugzetten maakt er de nieuwste versie van, ook in je andere browsers.": "Saved versions of your bookmarks, newest first. Restoring one makes it the newest version, also in your other browsers.",
    "Versie {n}": "Version {n}",
    "Nieuwe map": "New folder",
    "Hernoemen": "Rename",
    "Map hernoemen": "Rename folder",
    "Map verwijderen": "Delete folder",
    "Map verwijderen?": "Delete folder?",
    "De items in \"{name}\" blijven, zonder map.": "The items in \"{name}\" stay, without a folder.",
    "Mappen": "Folders",
    "Nog geen mappen.": "No folders yet.",
    "Account": "Account",
    "Ontgrendeld met Authentik": "Unlocked with Authentik",
    "Ontgrendeld met je master password": "Unlocked with your master password",
    "Ontgrendelen met Authentik staat aan op deze browser.": "Unlocking with Authentik is on for this browser.",
    "Ontgrendelen met Authentik: {message}": "Unlocking with Authentik: {message}",
    "Gesynchroniseerd": "Synced",
    "Nu synchroniseren": "Sync now",
    "Vergrendelen": "Lock",
    "Afmelden?": "Log out?",
    "De extensie vergeet je kluis op deze browser. Daarna meld je opnieuw aan met je master password.": "The extension forgets your vault in this browser. Afterwards you log in again with your master password.",
    "Afmelden": "Log out",
    "Beveiliging": "Security",
    "Vergrendelen na": "Vault timeout",
    "Na de time-out": "Timeout action",
    "Klembord leegmaken": "Clear clipboard",
    "Na een tijd zonder activiteit (dit venster of invullen). Ontgrendelen met Authentik opent de kluis daarna vanzelf weer, behalve als je zelf vergrendelde.": "After a time without activity (this window or filling in). Unlocking with Authentik opens the vault again by itself, unless you locked it yourself.",
    "Invullen": "Autofill",
    "Automatisch invullen als het adres past": "Autofill when the address matches",
    "Daarna zelf op Enter drukken": "Then press Enter automatically",
    "Meldingen in de pagina tonen (bv. inloggen lukte niet)": "Show notices in the page (e.g. login failed)",
    "Weergave": "Appearance",
    "Taal": "Language",
    "Automatisch (taal van de browser)": "Automatic (browser language)",
    "Thema": "Theme",
    "Systeem": "System",
    "Licht": "Light",
    "Donker": "Dark",
    "Website-iconen tonen (van je eigen VaultX)": "Show website icons (from your own VaultX)",
    "Kaarten tonen op het tabblad Tab": "Show cards on the Tab page",
    "Identiteiten tonen op het tabblad Tab": "Show identities on the Tab page",
    "VaultX openen (importeren, rapporten, gedeelde kluizen)": "Open VaultX (import, reports, shared vaults)",
    "Over": "About",
    "VaultX Invuller {version}": "VaultX Invuller {version}",
    "Nieuwe versie {latest} beschikbaar (je hebt {version}).": "New version {latest} available (you have {version}).",
    "Naar Browserextensies in VaultX": "Go to Browserextensies in VaultX",
    "{n} bladwijzer": "{n} bookmark",
    "{n} bladwijzers": "{n} bookmarks",
    // tab
    "standaard op deze site": "default on this site",
    "Gebruikersnaam kopiëren": "Copy username",
    "Wachtwoord kopiëren": "Copy password",
    "Dit item vraagt het master password opnieuw": "This item asks for the master password again",
    "Logins voor {host}": "Logins for {host}",
    "Logins voor deze pagina": "Logins for this page",
    "Geen login voor deze pagina (exact dezelfde host en poort als een adres in het item).": "No login for this page (exactly the same host and port as an address in the item).",
    "Op deze pagina vult VaultX niets in.": "VaultX does not fill in anything on this page.",
    "Keuze voor deze site vergeten": "Forget the choice for this site",
    "Login toevoegen voor deze site": "Add a login for this site",
    "Kaarten": "Cards",
    "Identiteiten": "Identities",
    // algemeen
    "{what} gekopieerd": "{what} copied",
    "Gekopieerd": "Copied",
    "nog nooit": "never",
    "zonet": "just now",
    "Master password": "Master password",
    "Bevestigen": "Confirm",
    "Master password opnieuw": "Master password re-prompt",
    "Dit item vraagt je master password opnieuw.": "This item asks for your master password again.",
    "{n} min geleden": "{n} min ago",
    // kluis
    "Login": "Login",
    "Notitie": "Note",
    "Kaart": "Card",
    "Identiteit": "Identity",
    "SSH-sleutel": "SSH key",
    "Alle types": "All types",
    "Logins": "Logins",
    "SSH-sleutels": "SSH keys",
    "Gedeelde kluis: {name}": "Shared vault: {name}",
    "Niet (helemaal) te ontsleutelen": "Cannot be (fully) decrypted",
    "De prullenbak is leeg.": "The trash is empty.",
    "Geen items gevonden.": "No items found.",
    "Je kluis is nog leeg.": "Your vault is still empty.",
    "Favorieten": "Favorites",
    "Alle items": "All items",
    "Prullenbak": "Trash",
    "Items in de prullenbak vult VaultX niet in. Zet ze terug of verwijder ze definitief in het item.": "VaultX does not fill in items in the trash. Restore them or delete them permanently in the item.",
    "Meer tonen ({n})": "Show more ({n})",
    "Zoeken in de kluis": "Search the vault",
    "Type": "Type",
    "Alle kluizen": "All vaults",
    "Alle collecties": "All collections",
    "Collectie": "Collection",
    "Alle mappen": "All folders",
    "Enkel favorieten": "Favorites only",
    "{n} bijlage": "{n} attachment",
    "{n} bijlagen": "{n} attachments",
    "{n} resultaat": "{n} result",
    "{n} resultaten": "{n} results",
    "{n} item": "{n} item",
    "{n} items": "{n} items",
    "Kluis": "Vault",
    // aanmelden
    "Meld je één keer aan met je VaultX-kluis (e-mail en master password).": "Log in once with your VaultX vault (email and master password).",
    "Adres van VaultX": "VaultX address",
    "Code uit je authenticator-app (of herstelcode)": "Code from your authenticator app (or recovery code)",
    "Herstelcode": "Recovery code",
    "Dit apparaat 30 dagen onthouden": "Remember this device for 30 days",
    "Aanmelden": "Log in",
    "Bezig…": "Working…",
    "Je kluis vraagt een beveiligingssleutel. Gebruik je herstelcode of zet ook een authenticator-app aan.": "Your vault asks for a security key. Use your recovery code or also turn on an authenticator app.",
    "Kluis vergrendeld.": "Vault locked.",
    "{email} op {server}": "{email} on {server}",
    "Ontgrendelen met Authentik lukte nu niet.": "Unlocking with Authentik did not work this time.",
    "Ontgrendelen": "Unlock",
    "Ontgrendelen met Authentik": "Unlock with Authentik",
    "Opnieuw met Authentik": "Try Authentik again",
    "Tab": "Tab",
    "Generator": "Generator",
    "Instellingen": "Settings",
    "In een eigen venster openen": "Pop out to a new window",
    "Terug": "Back",
    "Onderdelen": "Sections",
  };

  const api = { LANGS, EN, t, tn, nl, detect, setLang, getLang, locale };
  root.VXI18n = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
