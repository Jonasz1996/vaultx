// Auditregels in gewoon Nederlands (backlog 138): een korte zin per actie, met de details
// samengevat ("Configs exporteren: 8 bestanden, hele kluis"). De technische actie blijft eronder
// staan in de tabel. Zinnen staan in de onbepaalde wijs ("Kluis ontgrendelen"), zodat ze kloppen
// naast elk resultaat: gelukt, mislukt of geweigerd. Een onbekende actie geeft null en dan toont
// de tabel enkel de code. backend/tests/test_audit_text.py zoekt elke actie die de backend kan
// schrijven (ook geweigerde) en faalt als hier een zin ontbreekt (backlog 152).

import type { AuditEntry } from "./api/types";
import { formatSize, roleLabels } from "./format";

type Details = Record<string, unknown>;
type Part = string | null | undefined | false;
type Phrase = string | ((d: Details) => string);

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
const bytes = (v: unknown): string | null => (num(v) === null ? null : formatSize(num(v) ?? 0));
/** Een aantal uit een getal of uit de lengte van een lijst. */
const size = (v: unknown): number | null => (Array.isArray(v) ? v.length : num(v));

/** "1 bestand", "8 bestanden"; null zonder getal. */
export function amount(v: unknown, one: string, many = one): string | null {
  const n = size(v);
  return n === null ? null : `${n} ${n === 1 ? one : many}`;
}

/** Zoals amount, maar 0 telt niet mee (bv. "0 overgeslagen"). */
const some = (v: unknown, one: string, many = one) => (size(v) ? amount(v, one, many) : null);

/** "Zin: deel, deel"; lege delen vallen weg. */
function sum(base: string, ...parts: Part[]): string {
  const rest = parts.filter((p): p is string => typeof p === "string" && p !== "");
  return rest.length ? `${base}: ${rest.join(", ")}` : base;
}

/** Langs waar een link binnenkwam (backlog 211: VaultX Invuller, 262: de Linkwarden-extensie). */
const LINK_VIA: Record<string, string> = {
  invuller: "via VaultX Invuller",
  linkwarden: "via de Linkwarden-extensie",
};

/** Backlog 247: wie een beschermde host mag openen ("organization", "team:ops", "all"). */
function accessText(v: unknown): string | null {
  const s = str(v);
  if (!s) return null;
  if (s === "organization") return "organisatie";
  if (s === "all") return "alle Authentik-gebruikers";
  return s.startsWith("team:") ? `team ${s.slice(5)}` : s;
}

/** Backlog 260: met wie een linkcollectie gedeeld is (plugin links-samenwerken). */
const MEMBER_ROLE: Record<string, string> = { view: "bekijken", edit: "bewerken" };
function memberText(d: Details): string | null {
  const name = str(d.member);
  return name && `${d.kind === "team" ? "team" : "gebruiker"} ${name}`;
}

/** Backlog 210: Links > Selecteren. */
const LINKS_BULK: Record<string, string> = {
  move: "Links verplaatsen",
  tag: "Tags toevoegen aan links",
  untag: "Tags weghalen bij links",
  pin: "Links vastpinnen",
  unpin: "Links losmaken",
  delete: "Links verwijderen",
};

/** Backlog 215: uitkomst van Opnieuw nakijken (plugin links-controle). */
const CHECK_RESULT: Record<string, string> = {
  ok: "bereikbaar",
  kapot: "kapot",
  onbereikbaar: "onbereikbaar",
  overgeslagen: "niet nagekeken",
};

const ARCHIVE_AUTO: Record<string, string> = {
  uit: "nee",
  zelf: "links die ik zelf toevoeg",
  alles: "ook links uit RSS-feeds",
};

const ITEM_TYPES: Record<number, string> = {
  1: "login",
  2: "veilige notitie",
  3: "kaart",
  4: "identiteit",
  5: "SSH-sleutel",
};

const METHODS: Record<string, string> = {
  password: "met wachtwoord",
  ldap: "via LDAP",
  api_key: "met API-sleutel",
  beveiligingssleutel: "met beveiligingssleutel",
  "authenticator-app": "met authenticator-app",
  authenticator: "met authenticator-app",
};

const NPM_KINDS: Record<string, string> = {
  proxy_host: "proxyhost",
  redirection_host: "doorverwijzing",
  dead_host: "404-host",
  stream: "stream",
  access_list: "access list",
  certificate: "certificaat",
};

const NPM_ACTIONS: Record<string, string> = {
  create: "aanmaken",
  update: "wijzigen",
  delete: "verwijderen",
  enable: "aanzetten",
  disable: "uitzetten",
  renew: "vernieuwen",
  upload: "uploaden",
  read: "bekijken",
  preview: "voorbeeld bekijken",
  journal: "journaal bekijken",
  header_login_view: "aanmelden via headers bekijken",
  header_login_preview: "voorbeeld van aanmelden via headers bekijken",
  maintenance_view: "onderhoudspagina bekijken",
  maintenance_preview: "voorbeeld van een onderhoudspagina bekijken",
  network_preview: "voorbeeld van een netwerkwijziging bekijken",
  websockets_preview: "voorbeeld van het websocketherstel bekijken",
  websockets_apply: "websockets voor de live sync herstellen",
};

const LINK_SOURCES: Record<string, string> = {
  linkwarden: "uit Linkwarden",
  vaultx: "uit een VaultX-export",
  bookmarks: "uit bladwijzers",
  raindrop: "uit Raindrop.io",
  pocket: "uit Pocket",
};

const itemType = (d: Details) => {
  const t = num(d.type);
  return t === null ? null : (ITEM_TYPES[t] ?? null);
};

function login(d: Details): string {
  const method = str(d.method);
  const how = method
    ? (METHODS[method] ?? `via ${method}`)
    : str(d.via) === "gekoppelde identiteit"
      ? "via Authentik (gekoppeld account)"
      : "via Authentik";
  return sum(
    `Aanmelden ${how}`,
    d.van_buitenaf === true && "van buitenaf",
    str(d.second_step) && `tweede stap ${str(d.second_step)}`,
    num(d.locked_minutes) !== null && `${num(d.locked_minutes)} min geblokkeerd`,
  );
}

function secondStepAdded(base: string) {
  return (d: Details) => {
    const method = str(d.method) === "authenticator" ? "authenticator-app" : str(d.method);
    const name = str(d.name);
    return sum(base, d.passkey === true ? "passkey" : method, name !== method && name, forgotten(d));
  };
}

/** Backlog 147: elke wijziging van de tweede stap laat *2FA onthouden* vervallen. */
const forgotten = (d: Details) => some(d.remember_revoked, "onthouden toestel vergeten", "onthouden toestellen vergeten");

function secondStepRemoved(base: string) {
  return (d: Details) =>
    sum(
      base,
      str(d.name),
      some(d.keys, "sleutel", "sleutels"),
      d.authenticator_app === true && "authenticator-app",
      str(d.via) === "beheerder" && "door een beheerder",
      d.two_factor_off === true && "geen tweede stap meer",
      str(d.reason),
      forgotten(d),
    );
}

const plugins = (d: Details) =>
  sum(
    "Plugins wijzigen",
    ...Object.entries(d).map(([key, v]) => `${key} ${v === true ? "aan" : v === false ? "uit" : "standaard"}`),
  );

const counts = {
  configs: (d: Details) => amount(d.count, "bestand", "bestanden"),
  notes: (d: Details) => amount(d.notes ?? d.count, "notitie", "notities"),
  attachments: (d: Details) => some(d.attachments, "bijlage", "bijlagen"),
  skipped: (d: Details) => some(d.skipped, "overgeslagen"),
};

/** Waarom Authentik geen herstellink gaf (backlog 227). */
const RECOVERY_FAILED: Record<string, string> = {
  "geen recht": "het token mag dat niet",
  "geen herstelflow": "geen herstelflow in Authentik",
  weigert: "Authentik weigerde",
};

const ACTIONS: Record<string, Phrase> = {
  // Aanmelden bij VaultX
  "auth.login": login,
  "auth.logout": "Afmelden",
  "auth.logout_everywhere": "Overal afmelden",
  "auth.backchannel_logout": "Afmelden vanuit Authentik",
  "auth.2fa.enable": secondStepAdded("Tweede stap toevoegen"),
  "auth.2fa.disable": secondStepRemoved("Tweede stap verwijderen"),
  "session.revoked_all": (d) =>
    sum(
      d.others_only ? "Alle andere sessies beëindigen" : "Alle sessies van een gebruiker beëindigen",
      amount(d.count, "sessie", "sessies"),
    ),
  "session.revoke_all": "Alle sessies van een gebruiker beëindigen",
  // Backlog 275: één sessie afmelden.
  "session.revoked": (d) =>
    sum("Een sessie afmelden", d.via === "password" ? "via wachtwoord" : d.via ? "via Authentik" : null, d.current === true && "de huidige"),
  "session.revoke": "Een sessie afmelden",

  // Kluis
  "vault.enroll": "Kluis aanmaken",
  "vault.login": (d) =>
    str(d.method) === "api_key"
      ? "Aanmelden bij de kluis met API-sleutel"
      : str(d.via) === "ander toestel"
        ? "Aanmelden bij de kluis met een ander toestel"
        : str(d.via) === "passkey"
          ? sum("Kluis ontgrendelen met een passkey", str(d.passkey))
          : "Aanmelden bij de kluis",
  "vault.auth_request.create": (d) => sum("Inloggen met apparaat aanvragen", str(d.client)),
  "vault.auth_request.approve": (d) => sum("Aanmelding van een ander toestel goedkeuren", str(d.device)),
  "vault.auth_request.deny": (d) => sum("Aanmelding van een ander toestel weigeren", str(d.device)),
  "vault.unlock": (d) =>
    str(d.via) === "passkey" ? sum("Kluis ontgrendelen met een passkey", str(d.passkey)) : "Kluis ontgrendelen",
  // Backlog 264 (plugin kluis-passkey).
  "vault.passkey_unlock.add": (d) => sum("Passkey koppelen om de kluis te ontgrendelen", str(d.name)),
  "vault.passkey_unlock.remove": (d) => sum("Passkey om de kluis te ontgrendelen weghalen", str(d.name)),
  "vault.password.change": (d) =>
    sum("Masterwachtwoord wijzigen", some(d.devices_signed_out, "toestel afgemeld", "toestellen afgemeld")),
  "vault.key_rotation.start": "Sleutel van de kluis vervangen: starten",
  "vault.key_rotation.commit": (d) =>
    sum("Sleutel van de kluis vervangen", some(d.devices_signed_out, "toestel afgemeld", "toestellen afgemeld")),
  "vault.key_rotation.undo": (d) =>
    sum("Sleutelrotatie ongedaan maken", some(d.devices_signed_out, "toestel afgemeld", "toestellen afgemeld")),
  "vault.key_rotation.cancel": "Sleutelrotatie afbreken",
  "vault.key_rotation.backup_delete": "Back-up van een sleutelrotatie wissen",
  // Backlog 225 (plugin tweestap-mogelijk): de lijst van 2FA Directory nu ophalen.
  "tweestap.vernieuwen": (d) =>
    sum("Lijst van 2FA Directory ophalen", amount(d.sites, "site", "sites"), str(d.fout)),
  "vault.export": (d) =>
    sum(
      str(d.format) === "noodkit" || !d.format ? "Noodkit maken" : `Kluis exporteren (${str(d.format)})`,
      amount(d.items, "item", "items"),
      some(d.notes, "notitie", "notities"),
      some(d.attachments, "bijlage", "bijlagen"),
      d.versleuteld === false ? "niet versleuteld" : null,
    ),
  "vault.import": (d) => sum("Kluis importeren", amount(d.items, "item", "items"), some(d.folders, "map", "mappen")),
  "vault.reset": (d) => sum("Kluis leegmaken", some(d.items_deleted, "item verwijderd", "items verwijderd")),
  "vault.rotate": "Kluissleutel vernieuwen",
  "vault.2fa.enable": secondStepAdded("Tweede stap van de kluis toevoegen"),
  "vault.2fa.disable": secondStepRemoved("Tweede stap van de kluis verwijderen"),
  "vault.2fa.setup": "Tweede stap van de kluis instellen",
  "vault.api_key.create": "API-sleutel van de kluis aanmaken",
  "vault.api_key.view": "API-sleutel van de kluis bekijken",
  "vault.api_key.rotate": "API-sleutel van de kluis vernieuwen",
  "vault.domains.update": (d) => sum("Equivalente domeinen aanpassen", amount(d.groepen, "groep", "groepen")),
  "vault.device.revoke": (d) => sum("Toestel afmelden", str(d.device)),
  "vault.device.push": (d) =>
    d.gewist === true
      ? sum("Pushmeldingen uit voor een gsm-app", str(d.client))
      : sum("Pushmeldingen aangevraagd door een gsm-app", str(d.client), d.relay === false && "nog geen installatie-id"),
  "vault.device_unlock.register": "Ontgrendelen via Authentik aanzetten op een toestel",
  "vault.device_unlock.open": "Kluis ontgrendelen via Authentik",
  "vault.device_unlock.revoke": (d) => sum("Ontgrendelen via Authentik intrekken", str(d.device)),
  "vault.device_unlock.settings": "Instellingen voor ontgrendelen via Authentik wijzigen",
  "vault.user_key_id.set": "Sleutel-ID van de kluis vastleggen",
  "vault.password.verify": "Master password controleren",
  "vault.org_enable": "Gedeelde kluis aanzetten",
  "vault.org_confirm": "Lid van een gedeelde kluis bevestigen",
  "vault.org_key_revoke": "Sleutel van een gedeelde kluis intrekken (lid uit de organisatie gehaald)",
  "vault.org_export": (d) =>
    sum("Hele gedeelde kluis exporteren", amount(d.items, "item", "items"), some(d.collections, "collectie", "collecties")),
  "vault.collection_create": "Collectie aanmaken",
  "vault.collection_update": "Collectie wijzigen",
  "vault.collection_delete": "Collectie verwijderen",
  "vault.item.create": (d) => sum("Kluisitem aanmaken", itemType(d), some(d.collecties, "collectie", "collecties")),
  "vault.item.update": (d) => sum("Kluisitem wijzigen", itemType(d)),
  "vault.item.trash": "Kluisitem naar de prullenbak",
  "vault.item.restore": "Kluisitem terugzetten uit de prullenbak",
  // Backlog 168: een item van een gedeelde kluis archiveert ieder voor zichzelf.
  "vault.item.archive": (d) => sum("Kluisitem archiveren", d.enkel_voor_jou === true && "gedeeld item, enkel voor zichzelf"),
  "vault.item.unarchive": (d) =>
    sum("Kluisitem uit het archief halen", d.enkel_voor_jou === true && "gedeeld item, enkel voor zichzelf"),
  "vault.item.delete": "Kluisitem definitief verwijderen",
  "vault.item.purge": (d) =>
    sum("Kluisitem automatisch uit de prullenbak wissen", num(d.days) !== null && `na ${num(d.days)} dagen`),
  "vault.item.restore_version": "Oudere versie van een kluisitem terugzetten",
  "vault.item.share": (d) =>
    sum("Kluisitem naar een gedeelde kluis verplaatsen", some(d.collecties, "collectie", "collecties")),
  "vault.item.collections": (d) =>
    sum("Collecties van een kluisitem wijzigen", amount(d.collecties, "collectie", "collecties")),
  "vault.folder.create": "Map aanmaken",
  "vault.folder.update": "Map hernoemen",
  "vault.folder.delete": "Map verwijderen",
  "vault.attachment.upload": (d) => sum("Bijlage toevoegen", bytes(d.size)),
  "vault.attachment.delete": "Bijlage verwijderen",
  "vault.send.create": (d) => sum("Send maken", d.password === true && "met wachtwoord"),
  "vault.send.update": "Send wijzigen",
  "vault.send.delete": "Send verwijderen",
  "vault.send.remove_password": "Wachtwoord van een Send weghalen",
  "vault.send.access": (d) => sum("Send openen", num(d.access_count) !== null && `${num(d.access_count)}e keer`),
  "vault.emergency.grant": "Noodcontact aanduiden",
  "vault.emergency.update": "Noodtoegang wijzigen",
  "vault.emergency.request": "Noodtoegang aanvragen",
  "vault.emergency.approve": "Noodtoegang goedkeuren",
  "vault.emergency.reject": "Noodtoegang weigeren",
  "vault.emergency.revoke": "Noodtoegang intrekken",
  "vault.emergency.view": "Kluis bekijken via noodtoegang",
  "vault.emergency.takeover": "Kluis overnemen via noodtoegang",

  // Notities en Configs-kluis
  "vault.note.create": "Notitie aanmaken",
  "vault.note.trash": "Notitie naar de prullenbak",
  "vault.note.restore": "Notitie terugzetten",
  "vault.note.delete": "Notitie definitief verwijderen",
  "vault.note.file.upload": "Bijlage bij een notitie toevoegen",
  "vault.note.file.delete": "Bijlage van een notitie verwijderen",
  "vault.note.import": (d) => sum("Notities importeren", counts.notes(d)),
  "vault.note.import.done": (d) =>
    sum("Notities importeren", counts.notes(d), counts.attachments(d), counts.skipped(d)),
  "vault.note.export": (d) => sum("Notities exporteren", counts.notes(d), counts.attachments(d)),
  // Notities publiceren (backlog 263): nooit de titel of de link, enkel hoe lang en hoe groot.
  "vault.note.publish": (d) =>
    sum(
      "Notitie publiceren via een geheime link",
      num(d.dagen) !== null && (num(d.dagen) === 1 ? "1 dag geldig" : `${num(d.dagen)} dagen geldig`),
      bytes(d.grootte),
    ),
  "vault.note.publish.update": (d) =>
    sum(
      "Gepubliceerde notitie bijwerken",
      num(d.dagen) !== null && (num(d.dagen) === 1 ? "1 dag geldig" : `${num(d.dagen)} dagen geldig`),
      bytes(d.grootte),
    ),
  "vault.note.publish.link": "Nieuwe link voor een gepubliceerde notitie",
  "vault.note.unpublish": (d) =>
    sum(
      d.verlopen === true ? "Verlopen publicatie van een notitie verwijderen" : "Notitie niet meer publiceren",
      num(d.geopend) !== null && (num(d.geopend) === 1 ? "1 keer geopend" : `${num(d.geopend)} keer geopend`),
    ),
  "notes.sync_throttled": "Obsidian-sync afgeremd: te veel verzoeken",
  "vault.config.create": "Config aanmaken",
  "vault.config.trash": "Config naar de prullenbak",
  "vault.config.restore": "Config terugzetten",
  "vault.config.delete": "Config definitief verwijderen",
  "vault.config.import": (d) => sum("Configs importeren", counts.configs(d)),
  "vault.config.import.done": (d) =>
    sum(
      "Configs importeren",
      some(d.created, "nieuw"),
      some(d.updated, "bijgewerkt"),
      some(d.unchanged, "ongewijzigd"),
      counts.skipped(d),
    ),
  "vault.config.export": (d) =>
    sum(
      "Configs exporteren",
      counts.configs(d),
      str(d.scope) === "alles" ? "hele kluis" : str(d.scope) === "map" ? "één map" : null,
    ),

  // Links
  "links.link.create": (d) =>
    sum("Link toevoegen", str(d.url), str(d.via) && (LINK_VIA[str(d.via) ?? ""] ?? `via ${str(d.via)}`)),
  "links.link.upload": (d) =>
    sum(str(d.soort) === "pdf" ? "Pdf bij een link opladen" : "Screenshot bij een link opladen", bytes(d.grootte)),
  "links.link.delete": (d) => sum("Link verwijderen", str(d.url)),
  "links.bulk": (d) =>
    sum(
      LINKS_BULK[str(d.actie) ?? ""] ?? "Meerdere links tegelijk wijzigen",
      amount(d.aantal, "link", "links"),
      d.actie === "move" && (str(d.collectie) ? `naar ${str(d.collectie)}` : "naar zonder collectie"),
      strings(d.tags).length > 0 && strings(d.tags).map((t) => `#${t}`).join(" "),
      num(d.gewijzigd) !== null && num(d.gewijzigd) !== num(d.aantal) && `${num(d.gewijzigd)} gewijzigd`,
      strings(d.hosts).length > 0 && strings(d.hosts).join(", ") + (num(d.hosts_meer) ? ` en ${num(d.hosts_meer)} meer` : ""),
    ),
  // Backlog 248: dubbele links samenvoegen (enkel de hosts, nooit de adressen).
  "links.merge": (d) =>
    sum(
      num(d.groups) === 1 ? "Dubbele links samenvoegen" : `Dubbele links samenvoegen in ${num(d.groups) ?? 0} groepen`,
      some(d.removed, "link weg", "links weg"),
      some(d.tags_added, "tag erbij", "tags erbij"),
      some(d.highlights_moved, "markering verhuisd", "markeringen verhuisd"),
      some(d.archives_moved, "kopie verhuisd", "kopieën verhuisd"),
      strings(d.hosts).length > 0 && strings(d.hosts).slice(0, 5).join(", ") + (strings(d.hosts).length > 5 ? " …" : ""),
    ),
  "links.check": (d) => {
    const result = str(d.uitkomst);
    return sum("Link opnieuw nakijken", str(d.host), result && (CHECK_RESULT[result] ?? result));
  },
  "links.collection.create": (d) => sum("Linkcollectie aanmaken", str(d.name)),
  "links.collection.delete": (d) => sum("Linkcollectie verwijderen", str(d.name)),
  "links.collection.member_add": (d) =>
    sum("Linkcollectie delen met mensen", str(d.collection), memberText(d), MEMBER_ROLE[str(d.role) ?? ""]),
  "links.collection.member_role": (d) =>
    sum("Rol in een gedeelde linkcollectie wijzigen", str(d.collection), memberText(d), MEMBER_ROLE[str(d.role) ?? ""]),
  "links.collection.member_remove": (d) =>
    sum("Linkcollectie niet meer delen", str(d.collection), memberText(d)),
  "links.collection.member_leave": (d) => sum("Gedeelde linkcollectie verlaten", str(d.collection)),
  "links.share.create": (d) =>
    sum(
      "Collectie delen via een geheime link",
      str(d.name),
      num(d.dagen) !== null && (num(d.dagen) === 1 ? "1 dag geldig" : `${num(d.dagen)} dagen geldig`),
      d.subcollecties === true && "met subcollecties",
    ),
  "links.share.revoke": (d) =>
    sum(
      d.verlopen === true ? "Verlopen deellink verwijderen" : "Deellink intrekken",
      str(d.name),
      num(d.geopend) !== null && (num(d.geopend) === 1 ? "1 keer geopend" : `${num(d.geopend)} keer geopend`),
    ),
  "links.tag.rename": (d) => sum("Tag hernoemen", str(d.old) && str(d.new) && `${str(d.old)} → ${str(d.new)}`),
  "links.tag.delete": (d) => sum("Tag verwijderen", str(d.name)),
  "links.feed.create": (d) =>
    sum("RSS-feed volgen", str(d.host), str(d.collectie), amount(d.toegevoegd, "nieuwe link", "nieuwe links")),
  "links.feed.update": (d) => sum("RSS-feed wijzigen", str(d.host)),
  "links.feed.delete": (d) => sum("RSS-feed niet meer volgen", str(d.host)),
  "links.feed.import": (d) =>
    sum(
      "RSS-feeds uit OPML importeren",
      str(d.collectie),
      amount(d.feeds, "feed", "feeds"),
      some(d.collecties_nieuw, "nieuwe collectie", "nieuwe collecties"),
      some(d.overgeslagen, "overgeslagen"),
    ),
  "links.feed.export": (d) => sum("RSS-feeds als OPML exporteren", amount(d.feeds, "feed", "feeds")),
  "links.archive.save": (d) =>
    sum("Leesbare kopie bewaren", str(d.host), bytes(d.grootte), d.ingekort === true && "ingekort (groter dan 2 MB)"),
  "links.archive.delete": (d) => sum("Leesbare kopie verwijderen", str(d.host)),
  "links.archive.settings": (d) =>
    sum("Nieuwe links automatisch bewaren", ARCHIVE_AUTO[str(d.automatisch) ?? ""] ?? str(d.automatisch)),
  "links.archive.retry": (d) => sum("Mislukte leesbare kopieën opnieuw proberen", amount(d.aantal, "link", "links")),
  "links.import": (d) =>
    sum(
      ["Links importeren", LINK_SOURCES[str(d.source) ?? ""]].filter(Boolean).join(" "),
      amount(d.links_created, "nieuwe link", "nieuwe links"),
      some(d.links_updated, "bijgewerkt"),
      some(d.collections_created, "nieuwe collectie", "nieuwe collecties"),
      some(d.archives_added, "archief", "archieven"),
      some(d.highlights_added, "markering", "markeringen"),
      counts.skipped(d),
    ),

  // Gebruikers, teams en organisaties
  "user.created": (d) => sum("Gebruiker aanmaken", str(d.username) ?? str(d.email)),
  "user.create": "Gebruiker aanmaken",
  "user.provisioned": (d) => sum("Gebruiker aanmaken via Authentik", str(d.email)),
  "user.updated": "Gebruiker wijzigen",
  "user.update": "Gebruiker wijzigen",
  "user.activated": "Gebruiker activeren",
  "user.deactivated": (d) => sum("Gebruiker deactiveren", some(d.sessions_revoked, "sessie beëindigd", "sessies beëindigd")),
  "user.deleted": "Gebruiker verwijderen",
  "user.list": "Gebruikers opvragen",
  "user.admin_changed": (d) =>
    sum(
      `Beheerdersrechten ${d.is_admin === true ? "geven" : d.is_admin === false ? "afnemen" : "wijzigen"}`,
      str(d.source) === "idp_groups" && "via Authentik-groepen",
    ),
  "user.password_set": "Wachtwoord instellen voor een gebruiker",
  "user.password_reset": "Wachtwoord van een gebruiker opnieuw instellen",
  "user.password_removed": "Wachtwoord van een gebruiker weghalen",
  "user.password_changed": "Eigen wachtwoord wijzigen",
  "user.password_change": "Eigen wachtwoord wijzigen",
  "user.account_reset": "Accountherstel",
  "user.identity_linked": (d) => sum("Authentik-account koppelen", str(d.identity)),
  "user.identity_unlinked": (d) => sum("Authentik-account ontkoppelen", str(d.identity)),
  "user.idp_groups_unmatched": (d) =>
    sum("Onbekende Authentik-groepen bij het aanmelden", strings(d.unknown).join(", ")),
  "organization.created": (d) => sum("Organisatie aanmaken", str(d.name)),
  "organization.create": "Organisatie aanmaken",
  "organization.updated": "Organisatie wijzigen",
  "organization.update": "Organisatie wijzigen",
  "organization.deleted": (d) => sum("Organisatie verwijderen", str(d.name)),
  "organization.delete": "Organisatie verwijderen",
  "team.created": (d) => sum("Team aanmaken", str(d.name)),
  "team.create": "Team aanmaken",
  "team.updated": "Team wijzigen",
  "team.update": "Team wijzigen",
  "team.deleted": (d) => sum("Team verwijderen", str(d.name)),
  "team.delete": "Team verwijderen",
  "membership.created": (d) =>
    sum(d.team_id ? "Lid toevoegen aan een team" : "Lid toevoegen aan de organisatie", roleLabels[str(d.role) ?? ""]),
  "membership.create": "Lid toevoegen",
  "membership.updated": (d) => {
    const from = roleLabels[str(d.from) ?? ""];
    const to = roleLabels[str(d.to) ?? ""];
    return sum("Rol van een teamlid wijzigen", from && to && `${from} → ${to}`);
  },
  "membership.update": "Rol van een teamlid wijzigen",
  "membership.deleted": (d) =>
    d.team_id
      ? "Lid uit een team verwijderen"
      : sum("Lid uit de organisatie verwijderen", d.vault_key_removed === true && "sleutel van de gedeelde kluis ingetrokken"),
  "membership.delete": "Lid verwijderen",
  "membership.idp_sync": "Teams bijwerken vanuit Authentik-groepen",
  "api_key.create": (d) => sum("API-sleutel aanmaken", str(d.name)),
  "api_key.revoke": (d) => sum("API-sleutel intrekken", str(d.name)),
  "access_request.create": (d) => sum("Toegang aanvragen", str(d.application)),
  "access_request.approve": "Toegangsaanvraag goedkeuren",
  "access_request.decide": "Toegangsaanvraag beoordelen",
  "access_request.list": "Toegangsaanvragen bekijken",
  "access_request.deny": "Toegangsaanvraag weigeren",
  "access_request.expire": "Toegangsaanvraag verlopen",
  "access_request.revoke": "Toegang intrekken",
  "access_overview.view": "Toegangsoverzicht bekijken",

  // Auditlog
  "audit.read": "Auditlog bekijken",
  "audit.verify": "Auditketen controleren",
  "audit.export": (d) => sum("Auditlog exporteren", amount(d.rows, "regel", "regels"), d.truncated === true && "afgekapt"),
  "audit.prune": (d) =>
    sum(
      "Oude auditregels opruimen",
      some(d.deleted, "regel", "regels"),
      num(d.days) !== null && `ouder dan ${num(d.days)} dagen`,
    ),

  // Instellingen, plugins en integraties
  "plugin.updated": plugins,
  "integration.updated": (d) =>
    sum(
      "Integraties wijzigen",
      strings(d.keys).join(", "),
      strings(d.cleared).length > 0 && `gewist: ${strings(d.cleared).join(", ")}`,
    ),
  "config_export.create": "Configuratieback-up maken",
  "system.selfupdate": (d) => (str(d.tag) ? `Zelfupdate naar ${str(d.tag)} starten` : "Zelfupdate starten"),
  "config_export.download": "Configuratieback-up downloaden",
  "config_export.list": "Configuratieback-ups bekijken",
  "browser_extension.upload": "Browserextensie uploaden",
  "browser_extension.delete": "Browserextensie verwijderen",
  "security.csp_violation": "CSP-melding van een browser",
  "inventory.clusterforge.sync": "Inventaris uit ClusterForge ophalen",
  "media_sync.start": "Sync met media starten",
  "media_sync.push": (d) =>
    sum(
      "Momentopname naar media sturen",
      amount(d.items, "item", "items"),
      some(d.notes, "notitie", "notities"),
      bytes(d.size),
      some(d.pruned, "oude opgeruimd"),
    ),
  "media_sync.verify": "Momentopname bij media controleren",
  "media_sync.restore": "Momentopname van media terugzetten",

  // NPM, apps en Authentik
  "npm.sync": "NPM-hosts synchroniseren",
  "npm.quick_setup": "NPM snel instellen",
  "npm.network_change": (d) =>
    sum(
      "Netwerkwijziging doorvoeren in NPM",
      str(d.from) && str(d.to) && `${str(d.from)} → ${str(d.to)}`,
      amount(d.applied, "host aangepast", "hosts aangepast"),
    ),
  "npm_connection.created": "NPM-verbinding toevoegen",
  "npm_connection.updated": "NPM-verbinding wijzigen",
  "npm_connection.deleted": "NPM-verbinding verwijderen",
  "npm_connection.create": "NPM-verbinding toevoegen",
  "npm_connection.update": "NPM-verbinding wijzigen",
  "npm_connection.delete": "NPM-verbinding verwijderen",
  "npm_host.publish": (d) => sum("App publiceren via NPM", str(d.domain)),
  "npm_host.unpublish": (d) => sum("Publicatie via NPM weghalen", str(d.domain)),
  "npm_host.update": "NPM-host wijzigen",
  "npm_host.updated": "NPM-host wijzigen",
  "npm_host.protect": (d) => sum("NPM-host beschermen met Authentik", str(d.domain)),
  "npm_host.unprotect": (d) => sum("Authentik-bescherming van een NPM-host weghalen", str(d.domain)),
  "npm_host.header_login": "Aanmelden via headers instellen op een NPM-host",
  // Backlog 259: de onderhoudspagina (503 met Retry-After) op een proxy host.
  "npm_host.maintenance": (d) =>
    sum(
      d.enabled === false ? "Onderhoudspagina weghalen van een NPM-host" : "Onderhoudspagina zetten op een NPM-host",
      str(d.domain),
      d.lan === true ? "je LAN mag erdoor" : null,
      d.status === "rolled_back" ? "mislukt, alles teruggezet" : null,
      d.status === "rollback_failed" ? "mislukt, kijk de host na in NPM" : null,
    ),
  // Backlog 247: de toegang wijzigen zonder de bescherming weg te halen.
  "npm_host.access": (d) =>
    sum(
      "Toegang van een beschermde NPM-host wijzigen",
      str(d.domain),
      accessText(d.van) && accessText(d.naar) ? `van ${accessText(d.van)} naar ${accessText(d.naar)}` : null,
      d.status === "rolled_back" ? "mislukt, alles teruggezet" : null,
      d.status === "rollback_failed" ? "mislukt, handwerk nodig in Authentik" : null,
    ),
  // Backlog 174: de knop op Systeemstatus.
  "npm_host.websockets": (d) =>
    sum(
      "Websockets voor de live sync herstellen in NPM",
      str(d.domain),
      d.how === "toggle" ? "Websockets Support aangezet" : d.how === "block" ? "blok in Advanced" : null,
    ),
  "application.created": (d) => sum("App toevoegen", str(d.name)),
  "application.updated": "App wijzigen",
  "application.deleted": (d) => sum("App verwijderen", str(d.name)),
  "application.create": "App toevoegen",
  "application.update": "App wijzigen",
  "application.delete": "App verwijderen",
  "app.health": (d) => sum("App-controle", str(d.domain), str(d.message)),
  "app_login.configure": "Automatisch aanmelden instellen voor een app",
  "app_login.config_viewed": "Instellingen voor automatisch aanmelden bekijken",
  "app_login.remove": "Automatisch aanmelden weghalen",
  "authentik_events.view": "Authentik-gebeurtenissen bekijken",
  "authentik_mfa.view": "Overzicht tweede factor in Authentik bekijken",
  "authentik_inactive.view": "Lang niet aangemelde Authentik-gebruikers bekijken",
  "authentik_app_mfa.view": "Tweede factor per app in Authentik bekijken",
  "authentik_sessions.view": "Sessies in Authentik bekijken",
  "authentik_tokens.view": "Tokens in Authentik die nooit verlopen bekijken",
  "authentik_reputation.view": "Mislukte aanmeldingen in Authentik bekijken",
  "authentik_recovery.view": "Herstellinks van Authentik bekijken",
  "authentik.recovery_link": (d) =>
    sum(
      "Herstellink van Authentik maken",
      str(d.gebruiker),
      str(d.fout) && (RECOVERY_FAILED[str(d.fout) ?? ""] ?? str(d.fout)),
    ),
  "authentik.reputation.clear": (d) => sum("Score in Authentik wissen", str(d.gebruikersnaam), str(d.ip)),
  "authentik.session.logout": (d) =>
    sum(
      d.alles === true ? "Alle sessies in Authentik afmelden" : "Sessie in Authentik afmelden",
      str(d.gebruiker),
      d.alles === true && amount(d.sessies, "sessie", "sessies"),
      typeof d.vaultx_gebruiker === "string" && `VaultX-gebruiker ${d.vaultx_gebruiker}`,
      d.onvolledig === true && "niet afgemaakt",
    ),
  "authentik_group.view": "Authentik-groep van een team bekijken",
  "authentik_group.create": (d) => sum("Authentik-groep aanmaken", str(d.group)),
  "authentik_group.sync": (d) =>
    sum(
      "Authentik-groep bijwerken",
      str(d.group),
      some(d.added, "lid toegevoegd", "leden toegevoegd"),
      some(d.removed, "lid weggehaald", "leden weggehaald"),
    ),
  "authentik_invite.view": "Uitnodigingen via Authentik bekijken",
  "authentik_invite.create": (d) =>
    sum(
      "Uitnodiging via Authentik maken",
      str(d.groep),
      amount(d.dagen, "dag geldig", "dagen geldig"),
      str(d.email),
    ),
  "authentik_invite.revoke": (d) => sum("Uitnodiging via Authentik intrekken", str(d.groep)),
  "ldap.setup": "LDAP-outpost opzetten",
  "ldap.update": "LDAP-outpost wijzigen",
  "ldap.remove": "LDAP-outpost verwijderen",
  "ldap.test": "LDAP-outpost testen",
  "ldap.health": "LDAP-controle",
  "ldap.config_viewed": "LDAP-instellingen bekijken",
  "ldap.view": "LDAP-outpost bekijken",
  "ldap.mfa_view": "MFA-instellingen van de LDAP-outpost bekijken",
  "ldap.deployment_viewed": "Uitrol van de LDAP-outpost bekijken",
  "ldap.mfa_enforce": "MFA verplichten op de LDAP-outpost",
  "ldap.mfa_relax": "MFA-plicht op de LDAP-outpost weghalen",
  "sso_migration.apply": "SSO-migratie doorvoeren",
  "sso_migration.rollback": "SSO-migratie terugdraaien",
  "sso_migration.status": "Status van een SSO-migratie wijzigen",
  "sso_migration.target": "Doel van een SSO-migratie kiezen",
  "sso_migration.view": "SSO-migratie bekijken",
  "sso_cleanup.view": "Opruimlijst voor Authentik bekijken",
  "sso_migration.preview": "Voorbeeld van een SSO-migratie bekijken",
  "sso_migration.rollback_preview": "Voorbeeld van het terugdraaien van een SSO-migratie bekijken",
  "sso_migration.breakglass": "Break-glass-item maken",
  "sso_migration.breakglass_tested": "Break-glass-login testen",
  "sso_beheer.authentik": "Authentik instellen vanuit SSO-beheer",
  "sso_beheer.authentik_icons": (d) =>
    sum(
      "Pictogrammen van VaultX in Authentik zetten",
      Array.isArray(d.slugs) ? `${d.slugs.length} ${d.slugs.length === 1 ? "app" : "apps"}` : "",
    ),
  "sso_beheer.app": "App koppelen in SSO-beheer",
  "sso_beheer.autofill": "Kluisitem koppelen in SSO-beheer",
  "sso_plugin.install": (d) => sum("SSO-plugin uitrollen", str(d.plugin), str(d.version), str(d.host)),
  "sso_plugin.uninstall": (d) => sum("SSO-plugin verwijderen van een toestel", str(d.plugin), str(d.host)),
  "sso_plugin.target_created": "Toestel toevoegen bij SSO-plugins",
  "sso_plugin.target_updated": "Toestel wijzigen bij SSO-plugins",
  "sso_plugin.target_deleted": "Toestel verwijderen bij SSO-plugins",
  "sso_plugin.host_key_confirmed": "SSH-hostsleutel van een toestel bevestigen",
  "sso_plugin.inspect": "Toestel nakijken bij SSO-plugins",
  "sso_plugin.report": "Rapport van een toestel bij SSO-plugins",
  "sso_plugin.status": (d) => sum("Status van een SSO-plugin wijzigen", str(d.plugin)),
  "sso_plugin.daily": "Dagelijkse controle van de SSO-plugins",
  // Enkel als beheerdersrechten ontbreken (geweigerd); gelukt heeft een eigen actie hierboven.
  "sso_plugin.list": "SSO-plugins bekijken",
  "sso_plugin.bundle": "Bundel van een SSO-plugin downloaden",
  "sso_plugin.create": "Toestel toevoegen bij SSO-plugins",
  "sso_plugin.update": "Toestel wijzigen bij SSO-plugins",
  "sso_plugin.delete": "Toestel verwijderen bij SSO-plugins",
  "sso_plugin.host_key": "SSH-hostsleutel van een toestel ophalen of bevestigen",
  "sso_plugin.rollout": "SSO-plugin uitrollen of verwijderen",
  "sso_plugin.check": "Loginpagina en SSO-knop van een toestel controleren",
};

/** npm_manage.<actie> en npm_manage.<soort>.<actie> (NPM beheren). */
function npmManage(action: string, d: Details): string | null {
  const parts = action.split(".").slice(1);
  if (parts.length === 1) {
    const verb = NPM_ACTIONS[parts[0]];
    return verb ? `NPM beheren: ${verb}` : null;
  }
  const [kind, act] = parts;
  const what = NPM_KINDS[kind];
  const verb = NPM_ACTIONS[act];
  if (!what || !verb || parts.length !== 2) return null;
  return sum(`${what[0].toUpperCase()}${what.slice(1)} ${verb} in NPM`, str(d.object));
}

/** Leesbare zin voor een auditregel, of null als VaultX de actie niet kent. */
export function describeAudit(e: Pick<AuditEntry, "action" | "outcome" | "details">): string | null {
  const d: Details = e.details && typeof e.details === "object" ? e.details : {};
  const phrase = ACTIONS[e.action];
  let text: string | null = typeof phrase === "function" ? phrase(d) : (phrase ?? null);
  if (text === null && e.action.startsWith("npm_manage.")) text = npmManage(e.action, d);
  if (text === null) return null;
  const extra: Part[] = [];
  // Waarom het misliep: de backend schrijft de reden al in het Nederlands.
  if (e.outcome !== "success") {
    const why = str(d.reason) ?? str(d.error) ?? str(d.refused) ?? str(d.message);
    if (why && !text.includes(why)) extra.push(why);
  }
  // Vanuit welke client (webkluis, extensie, app): bij kluisacties.
  if (e.action.startsWith("vault.")) extra.push(str(d.client) && `via ${str(d.client)}`);
  const rest = extra.filter((p): p is string => typeof p === "string" && p !== "");
  if (!rest.length) return text;
  return text.includes(": ") ? `${text}, ${rest.join(", ")}` : `${text}: ${rest.join(", ")}`;
}

export const outcomeLabels: Record<AuditEntry["outcome"], string> = {
  success: "gelukt",
  failure: "mislukt",
  denied: "geweigerd",
};
