// Auditregels in gewone taal (backlog 138): een korte zin per actie, met de details samengevat
// ("Configs exporteren: 8 bestanden, hele kluis"). De technische actie blijft eronder staan in de
// tabel. De zinnen staan in de taalbestanden (locales/<taal>/audit.json: actions.<actie>, de delen
// en de meervouden), hier staat enkel welke details meetellen. Zinnen staan in de onbepaalde wijs
// ("Kluis ontgrendelen", "Unlock vault"), zodat ze kloppen naast elk resultaat: gelukt, mislukt of
// geweigerd. Een onbekende actie geeft null en dan toont de tabel enkel de code.
// backend/tests/test_audit_text.py zoekt elke actie die de backend kan schrijven (ook geweigerde) en
// faalt als ze hieronder in ACTIONS ontbreekt (backlog 152); auditText.test.ts eist voor elke actie
// een zin in elke taal.

import type { AuditEntry } from "./api/types";
import { formatSize, roleLabels } from "./format";
import { type Vars, labels, t } from "./i18n";

type Details = Record<string, unknown>;
type Part = string | null | undefined | false;
type Phrase = (d: Details, action: string) => string;

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
const bytes = (v: unknown): string | null => (num(v) === null ? null : formatSize(num(v) ?? 0));
/** Een aantal uit een getal of uit de lengte van een lijst. */
const size = (v: unknown): number | null => (Array.isArray(v) ? v.length : num(v));

/** Een tekst uit audit.json in de getoonde taal. */
const w = (key: string, vars?: Vars) => t(`audit.${key}`, vars);
/** De zin van een actie, of een variant ervan ("vault.export/noodkit"). */
const act = (key: string, vars?: Vars) => w(`actions.${key}`, vars);
/** Een actie met een vaste zin (actions.<actie>). */
const fixed: Phrase = (_d, action) => act(action);

/** De vertaling van een waarde uit de details in een vaste lijst (audit.<lijst>.<waarde>), of null. */
function known(list: string, value: unknown): string | null {
  const v = typeof value === "number" ? String(value) : str(value);
  if (!v) return null;
  const key = `audit.${list}.${v}`;
  const text = t(key);
  return text === key ? null : text;
}

/** "1 bestand", "8 bestanden" (audit.n.<naam>, met meervoud); null zonder getal. */
export function amount(v: unknown, noun: string): string | null {
  const n = size(v);
  return n === null ? null : w(`n.${noun}`, { count: n });
}

/** Zoals amount, maar 0 telt niet mee (bv. "0 overgeslagen"). */
const some = (v: unknown, noun: string) => (size(v) ? amount(v, noun) : null);

/** "Zin: deel, deel"; lege delen vallen weg. */
function sum(base: string, ...parts: Part[]): string {
  const rest = parts.filter((p): p is string => typeof p === "string" && p !== "");
  return rest.length ? `${base}: ${rest.join(", ")}` : base;
}

/** "Proxyhost aanmaken" / "Create proxy host": de eerste letter groot, wat de taal ook vooraan zet. */
const capital = (s: string) => (s ? `${s[0].toUpperCase()}${s.slice(1)}` : s);

/** Langs waar een link binnenkwam (backlog 211: VaultX Invuller, 262: de Linkwarden-extensie). */
function linkVia(d: Details): string | null {
  const via = str(d.via);
  return via && (known("via", via) ?? w("part.via", { via }));
}

/** Backlog 247: wie een beschermde host mag openen ("organization", "team:ops", "all"). */
function accessText(v: unknown): string | null {
  const s = str(v);
  if (!s) return null;
  if (s === "organization" || s === "all") return w(`access.${s}`);
  return s.startsWith("team:") ? w("access.team", { name: s.slice(5) }) : s;
}

/** Backlog 260: met wie een linkcollectie gedeeld is (plugin links-samenwerken). */
function memberText(d: Details): string | null {
  const name = str(d.member);
  return name && w(d.kind === "team" ? "member.team" : "member.user", { name });
}

/** De tweede stap zoals de backend ze noemt ("authenticator-app", "beveiligingssleutel (YubiKey)"). */
function stepName(v: unknown): string | null {
  const s = str(v);
  if (!s) return null;
  const m = /^(\S+) \((.+)\)$/.exec(s);
  return m ? `${known("stepMethods", m[1]) ?? m[1]} (${m[2]})` : (known("stepMethods", s) ?? s);
}

const itemType = (d: Details) => known("itemTypes", num(d.type));
const daysValid = (d: Details) => num(d.dagen) !== null && amount(d.dagen, "daysValid");
const opened = (d: Details) => num(d.geopend) !== null && amount(d.geopend, "opened");
const arrow = (from: string | null, to: string | null) => from && to && `${from} → ${to}`;

const login: Phrase = (d) => {
  const method = str(d.method);
  const how = method
    ? (known("methods", method) ?? w("part.viaMethod", { method }))
    : str(d.via) === "gekoppelde identiteit"
      ? w("part.viaAuthentikLinked")
      : w("part.viaAuthentik");
  return sum(
    act("auth.login", { how }),
    d.van_buitenaf === true && w("part.outside"),
    str(d.second_step) && w("part.secondStep", { step: stepName(d.second_step) ?? "" }),
    num(d.locked_minutes) !== null && w("part.lockedMinutes", { n: num(d.locked_minutes) ?? 0 }),
  );
};

/** Backlog 147: elke wijziging van de tweede stap laat *2FA onthouden* vervallen. */
const forgotten = (d: Details) => some(d.remember_revoked, "forgottenDevices");

const secondStepAdded: Phrase = (d, action) => {
  const method = stepName(d.method);
  const name = str(d.name);
  return sum(act(action), d.passkey === true ? w("part.passkey") : method, name !== method && name, forgotten(d));
};

const secondStepRemoved: Phrase = (d, action) =>
  sum(
    act(action),
    str(d.name),
    some(d.keys, "keys"),
    d.authenticator_app === true && w("stepMethods.authenticator"),
    str(d.via) === "beheerder" && w("part.byAdmin"),
    d.two_factor_off === true && w("part.noSecondStep"),
    str(d.reason),
    forgotten(d),
  );

const plugins: Phrase = (d, action) =>
  sum(
    act(action),
    ...Object.entries(d).map(([key, v]) =>
      w(v === true ? "part.pluginOn" : v === false ? "part.pluginOff" : "part.pluginDefault", { key }),
    ),
  );

const counts = {
  configs: (d: Details) => amount(d.count, "files"),
  notes: (d: Details) => amount(d.notes ?? d.count, "notes"),
  attachments: (d: Details) => some(d.attachments, "attachments"),
  skipped: (d: Details) => some(d.skipped, "skipped"),
};

const devicesOut = (d: Details) => some(d.devices_signed_out, "devicesSignedOut");
const sharedOwn = (d: Details) => d.enkel_voor_jou === true && w("part.sharedOwn");
/** Een actie met een zin en namen uit de details erachter ("Team aanmaken: ops"). */
const named =
  (...fields: string[]): Phrase =>
  (d, action) =>
    sum(act(action), ...fields.map((f) => str(d[f])));
const rollback = (d: Details, failed: string) =>
  d.status === "rolled_back" ? w("part.rolledBack") : d.status === "rollback_failed" ? w(failed) : null;

const ACTIONS: Record<string, Phrase> = {
  // Aanmelden bij VaultX
  "auth.login": login,
  "auth.logout": fixed,
  "auth.logout_everywhere": fixed,
  "auth.backchannel_logout": fixed,
  "auth.2fa.enable": secondStepAdded,
  "auth.2fa.disable": secondStepRemoved,
  "session.revoked_all": (d) =>
    sum(act(d.others_only ? "session.revoked_all/others" : "session.revoked_all"), amount(d.count, "sessions")),
  "session.revoke_all": fixed,
  // Backlog 275: één sessie afmelden.
  "session.revoked": (d, action) =>
    sum(
      act(action),
      d.via === "password" ? w("part.viaPassword") : d.via ? w("part.viaAuthentik") : null,
      d.current === true && w("part.current"),
    ),
  "session.revoke": fixed,

  // Kluis
  "vault.enroll": fixed,
  "vault.login": (d) =>
    str(d.method) === "api_key"
      ? act("vault.login/api_key")
      : str(d.via) === "ander toestel"
        ? act("vault.login/device")
        : str(d.via) === "passkey"
          ? sum(act("vault.unlock/passkey"), str(d.passkey))
          : act("vault.login"),
  "vault.auth_request.create": named("client"),
  "vault.auth_request.approve": named("device"),
  "vault.auth_request.deny": named("device"),
  "vault.unlock": (d) =>
    str(d.via) === "passkey" ? sum(act("vault.unlock/passkey"), str(d.passkey)) : act("vault.unlock"),
  // Backlog 264 (plugin kluis-passkey).
  "vault.passkey_unlock.add": named("name"),
  "vault.passkey_unlock.remove": named("name"),
  "vault.password.change": (d, action) => sum(act(action), devicesOut(d)),
  "vault.key_rotation.start": fixed,
  "vault.key_rotation.commit": (d, action) => sum(act(action), devicesOut(d)),
  "vault.key_rotation.undo": (d, action) => sum(act(action), devicesOut(d)),
  "vault.key_rotation.cancel": fixed,
  "vault.key_rotation.backup_delete": fixed,
  // Backlog 225 (plugin tweestap-mogelijk): de lijst van 2FA Directory nu ophalen.
  "tweestap.vernieuwen": (d, action) => sum(act(action), amount(d.sites, "sites"), str(d.fout)),
  "vault.export": (d) =>
    sum(
      str(d.format) === "noodkit" || !d.format
        ? act("vault.export/noodkit")
        : act("vault.export", { format: str(d.format) ?? "" }),
      amount(d.items, "items"),
      some(d.notes, "notes"),
      some(d.attachments, "attachments"),
      d.versleuteld === false ? w("part.notEncrypted") : null,
    ),
  "vault.import": (d, action) => sum(act(action), amount(d.items, "items"), some(d.folders, "folders")),
  "vault.reset": (d, action) => sum(act(action), some(d.items_deleted, "itemsDeleted")),
  "vault.rotate": fixed,
  "vault.2fa.enable": secondStepAdded,
  "vault.2fa.disable": secondStepRemoved,
  "vault.2fa.setup": fixed,
  "vault.api_key.create": fixed,
  "vault.api_key.view": fixed,
  "vault.api_key.rotate": fixed,
  "vault.domains.update": (d, action) => sum(act(action), amount(d.groepen, "groups")),
  "vault.device.revoke": named("device"),
  "vault.device.push": (d) =>
    d.gewist === true
      ? sum(act("vault.device.push/off"), str(d.client))
      : sum(act("vault.device.push"), str(d.client), d.relay === false && w("part.noRelay")),
  "vault.device_unlock.register": fixed,
  "vault.device_unlock.open": fixed,
  "vault.device_unlock.revoke": named("device"),
  "vault.device_unlock.settings": fixed,
  "vault.user_key_id.set": fixed,
  "vault.password.verify": fixed,
  "vault.org_enable": fixed,
  "vault.org_confirm": fixed,
  "vault.org_key_revoke": fixed,
  "vault.org_export": (d, action) =>
    sum(act(action), amount(d.items, "items"), some(d.collections, "collections")),
  "vault.collection_create": fixed,
  "vault.collection_update": fixed,
  "vault.collection_delete": fixed,
  "vault.item.create": (d, action) => sum(act(action), itemType(d), some(d.collecties, "collections")),
  "vault.item.update": (d, action) => sum(act(action), itemType(d)),
  "vault.item.trash": fixed,
  "vault.item.restore": fixed,
  // Backlog 168: een item van een gedeelde kluis archiveert ieder voor zichzelf.
  "vault.item.archive": (d, action) => sum(act(action), sharedOwn(d)),
  "vault.item.unarchive": (d, action) => sum(act(action), sharedOwn(d)),
  "vault.item.delete": fixed,
  "vault.item.purge": (d, action) =>
    sum(act(action), num(d.days) !== null && w("part.afterDays", { n: num(d.days) ?? 0 })),
  "vault.item.restore_version": fixed,
  "vault.item.share": (d, action) => sum(act(action), some(d.collecties, "collections")),
  "vault.item.collections": (d, action) => sum(act(action), amount(d.collecties, "collections")),
  "vault.folder.create": fixed,
  "vault.folder.update": fixed,
  "vault.folder.delete": fixed,
  "vault.attachment.upload": (d, action) => sum(act(action), bytes(d.size)),
  "vault.attachment.delete": fixed,
  "vault.send.create": (d, action) => sum(act(action), d.password === true && w("part.withPassword")),
  "vault.send.update": fixed,
  "vault.send.delete": fixed,
  "vault.send.remove_password": fixed,
  "vault.send.access": (d, action) =>
    sum(act(action), num(d.access_count) !== null && w("part.nth", { n: num(d.access_count) ?? 0 })),
  "vault.emergency.grant": fixed,
  "vault.emergency.update": fixed,
  "vault.emergency.request": fixed,
  "vault.emergency.approve": fixed,
  "vault.emergency.reject": fixed,
  "vault.emergency.revoke": fixed,
  "vault.emergency.view": fixed,
  "vault.emergency.takeover": fixed,
  "vault.recovery_key.create": fixed,
  "vault.recovery_key.delete": fixed,
  "vault.recovery_key.use": fixed,

  // Notities en Configs-kluis
  "vault.note.create": fixed,
  "vault.note.trash": fixed,
  "vault.note.restore": fixed,
  "vault.note.delete": fixed,
  "vault.note.file.upload": fixed,
  "vault.note.file.delete": fixed,
  "vault.note.import": (d, action) => sum(act(action), counts.notes(d)),
  "vault.note.import.done": (d) =>
    sum(act("vault.note.import"), counts.notes(d), counts.attachments(d), counts.skipped(d)),
  "vault.note.export": (d, action) => sum(act(action), counts.notes(d), counts.attachments(d)),
  // Notities publiceren (backlog 263): nooit de titel of de link, enkel hoe lang en hoe groot.
  "vault.note.publish": (d, action) => sum(act(action), daysValid(d), bytes(d.grootte)),
  "vault.note.publish.update": (d, action) => sum(act(action), daysValid(d), bytes(d.grootte)),
  "vault.note.publish.link": fixed,
  "vault.note.unpublish": (d) =>
    sum(act(d.verlopen === true ? "vault.note.unpublish/expired" : "vault.note.unpublish"), opened(d)),
  "notes.sync_throttled": fixed,
  "vault.config.create": fixed,
  "vault.config.trash": fixed,
  "vault.config.restore": fixed,
  "vault.config.delete": fixed,
  "vault.config.import": (d, action) => sum(act(action), counts.configs(d)),
  "vault.config.import.done": (d) =>
    sum(
      act("vault.config.import"),
      some(d.created, "created"),
      some(d.updated, "updated"),
      some(d.unchanged, "unchanged"),
      counts.skipped(d),
    ),
  "vault.config.export": (d, action) =>
    sum(
      act(action),
      counts.configs(d),
      str(d.scope) === "alles" ? w("part.wholeVault") : str(d.scope) === "map" ? w("part.oneFolder") : null,
    ),

  // Links
  "links.link.create": (d, action) => sum(act(action), str(d.url), linkVia(d)),
  "links.link.upload": (d) =>
    sum(act(str(d.soort) === "pdf" ? "links.link.upload/pdf" : "links.link.upload"), bytes(d.grootte)),
  "links.link.delete": named("url"),
  "links.bulk": (d, action) => {
    const hosts = strings(d.hosts);
    const more = num(d.hosts_meer);
    const collection = str(d.collectie);
    return sum(
      known("linksBulk", d.actie) ?? act(action),
      amount(d.aantal, "links"),
      d.actie === "move" && (collection ? w("part.toCollection", { name: collection }) : w("part.noCollection")),
      strings(d.tags).length > 0 && strings(d.tags).map((tag) => `#${tag}`).join(" "),
      num(d.gewijzigd) !== null && num(d.gewijzigd) !== num(d.aantal) && w("part.changed", { n: num(d.gewijzigd) ?? 0 }),
      hosts.length > 0 && hosts.join(", ") + (more ? ` ${w("part.more", { n: more })}` : ""),
    );
  },
  // Backlog 248: dubbele links samenvoegen (enkel de hosts, nooit de adressen).
  "links.merge": (d) =>
    sum(
      num(d.groups) === 1 ? act("links.merge") : act("links.merge/groups", { n: num(d.groups) ?? 0 }),
      some(d.removed, "linksRemoved"),
      some(d.tags_added, "tagsAdded"),
      some(d.highlights_moved, "highlightsMoved"),
      some(d.archives_moved, "archivesMoved"),
      strings(d.hosts).length > 0 && strings(d.hosts).slice(0, 5).join(", ") + (strings(d.hosts).length > 5 ? " …" : ""),
    ),
  // Plugin links-bladwijzerbalk: een ronde van de Invuller die iets veranderde (enkel hosts, nooit adressen).
  "links.bar.sync": (d, action) =>
    sum(
      act(action),
      some(d.added, "newLinks"),
      some(d.removed, "linksRemoved"),
      some(d.folders, "barFolders"),
      strings(d.hosts).length > 0 && strings(d.hosts).slice(0, 5).join(", ") + (strings(d.hosts).length > 5 ? " …" : ""),
    ),
  "links.check": (d, action) => {
    const result = str(d.uitkomst);
    return sum(act(action), str(d.host), result && (known("checkResult", result) ?? result));
  },
  "links.collection.create": named("name"),
  "links.collection.delete": named("name"),
  "links.collection.member_add": (d, action) =>
    sum(act(action), str(d.collection), memberText(d), known("memberRole", d.role)),
  "links.collection.member_role": (d, action) =>
    sum(act(action), str(d.collection), memberText(d), known("memberRole", d.role)),
  "links.collection.member_remove": (d, action) => sum(act(action), str(d.collection), memberText(d)),
  "links.collection.member_leave": named("collection"),
  "links.share.create": (d, action) =>
    sum(act(action), str(d.name), daysValid(d), d.subcollecties === true && w("part.withSubcollections")),
  "links.share.revoke": (d) =>
    sum(act(d.verlopen === true ? "links.share.revoke/expired" : "links.share.revoke"), str(d.name), opened(d)),
  "links.tag.rename": (d, action) => sum(act(action), arrow(str(d.old), str(d.new))),
  "links.tag.delete": named("name"),
  "links.feed.create": (d, action) =>
    sum(act(action), str(d.host), str(d.collectie), amount(d.toegevoegd, "newLinks")),
  "links.feed.update": named("host"),
  "links.feed.delete": named("host"),
  "links.feed.import": (d, action) =>
    sum(
      act(action),
      str(d.collectie),
      amount(d.feeds, "feeds"),
      some(d.collecties_nieuw, "newCollections"),
      some(d.overgeslagen, "skipped"),
    ),
  "links.feed.export": (d, action) => sum(act(action), amount(d.feeds, "feeds")),
  "links.archive.save": (d, action) =>
    sum(act(action), str(d.host), bytes(d.grootte), d.ingekort === true && w("part.shortened")),
  "links.archive.delete": named("host"),
  "links.archive.settings": (d, action) =>
    sum(act(action), known("archiveAuto", d.automatisch) ?? str(d.automatisch)),
  "links.archive.retry": (d, action) => sum(act(action), amount(d.aantal, "links")),
  "links.import": (d, action) =>
    sum(
      [act(action), known("linkSources", d.source)].filter(Boolean).join(" "),
      amount(d.links_created, "newLinks"),
      some(d.links_updated, "updated"),
      some(d.collections_created, "newCollections"),
      some(d.archives_added, "archives"),
      some(d.highlights_added, "highlights"),
      counts.skipped(d),
    ),

  // Gebruikers, teams en organisaties
  "user.created": (d, action) => sum(act(action), str(d.username) ?? str(d.email)),
  "user.create": fixed,
  "user.provisioned": named("email"),
  "user.updated": fixed,
  "user.update": fixed,
  "user.activated": fixed,
  "user.deactivated": (d, action) => sum(act(action), some(d.sessions_revoked, "sessionsEnded")),
  "user.deleted": fixed,
  "user.list": fixed,
  "user.admin_changed": (d) =>
    sum(
      act(
        d.is_admin === true
          ? "user.admin_changed/give"
          : d.is_admin === false
            ? "user.admin_changed/take"
            : "user.admin_changed",
      ),
      str(d.source) === "idp_groups" && w("part.viaIdpGroups"),
    ),
  "user.password_set": fixed,
  "user.password_reset": fixed,
  "user.password_removed": fixed,
  "user.password_changed": fixed,
  "user.password_change": fixed,
  "user.account_reset": fixed,
  "user.identity_linked": named("identity"),
  "user.identity_unlinked": named("identity"),
  "user.idp_groups_unmatched": (d, action) => sum(act(action), strings(d.unknown).join(", ")),
  "organization.created": named("name"),
  "organization.create": fixed,
  "organization.updated": fixed,
  "organization.update": fixed,
  "organization.deleted": named("name"),
  "organization.delete": fixed,
  "team.created": named("name"),
  "team.create": fixed,
  "team.updated": fixed,
  "team.update": fixed,
  "team.deleted": named("name"),
  "team.delete": fixed,
  "membership.created": (d) =>
    sum(act(d.team_id ? "membership.created/team" : "membership.created"), roleLabels[str(d.role) ?? ""]),
  "membership.create": fixed,
  "membership.updated": (d, action) =>
    sum(act(action), arrow(roleLabels[str(d.from) ?? ""] ?? null, roleLabels[str(d.to) ?? ""] ?? null)),
  "membership.update": fixed,
  "membership.deleted": (d) =>
    d.team_id
      ? act("membership.deleted/team")
      : sum(act("membership.deleted"), d.vault_key_removed === true && w("part.vaultKeyRemoved")),
  "membership.delete": fixed,
  "membership.idp_sync": fixed,
  "api_key.create": named("name"),
  "api_key.revoke": named("name"),
  "access_request.create": named("application"),
  "access_request.approve": fixed,
  "access_request.decide": fixed,
  "access_request.list": fixed,
  "access_request.deny": fixed,
  "access_request.expire": fixed,
  "access_request.revoke": fixed,
  "access_overview.view": fixed,

  // Auditlog
  "audit.read": fixed,
  "audit.verify": fixed,
  "audit.export": (d, action) => sum(act(action), amount(d.rows, "rows"), d.truncated === true && w("part.truncated")),
  "audit.prune": (d, action) =>
    sum(act(action), some(d.deleted, "rows"), num(d.days) !== null && w("part.olderThan", { n: num(d.days) ?? 0 })),

  // Instellingen, plugins en integraties
  "plugin.updated": plugins,
  "integration.updated": (d, action) =>
    sum(
      act(action),
      strings(d.keys).join(", "),
      strings(d.cleared).length > 0 && w("part.cleared", { keys: strings(d.cleared).join(", ") }),
    ),
  "config_export.create": fixed,
  "system.crash_reports.clear": (d) =>
    num(d.deleted) !== null ? act("system.crash_reports.clear/n", { n: num(d.deleted) ?? 0 }) : act("system.crash_reports.clear"),
  "system.selfupdate": (d) =>
    str(d.tag) ? act("system.selfupdate/tag", { tag: str(d.tag) ?? "" }) : act("system.selfupdate"),
  "config_export.download": fixed,
  "config_export.list": fixed,
  "browser_extension.upload": fixed,
  "browser_extension.delete": fixed,
  "security.csp_violation": fixed,
  "inventory.clusterforge.sync": fixed,
  "media_sync.start": fixed,
  "media_sync.push": (d, action) =>
    sum(act(action), amount(d.items, "items"), some(d.notes, "notes"), bytes(d.size), some(d.pruned, "prunedOld")),
  "media_sync.verify": fixed,
  "media_sync.restore": fixed,

  // NPM, apps en Authentik
  "npm.sync": fixed,
  "npm.quick_setup": fixed,
  "npm.network_change": (d, action) =>
    sum(act(action), arrow(str(d.from), str(d.to)), amount(d.applied, "hostsChanged")),
  "npm_connection.created": fixed,
  "npm_connection.updated": fixed,
  "npm_connection.deleted": fixed,
  "npm_connection.create": fixed,
  "npm_connection.update": fixed,
  "npm_connection.delete": fixed,
  "npm_host.publish": named("domain"),
  "npm_host.unpublish": named("domain"),
  "npm_host.update": fixed,
  "npm_host.updated": fixed,
  "npm_host.protect": named("domain"),
  "npm_host.unprotect": named("domain"),
  "npm_host.header_login": fixed,
  // Backlog 259: de onderhoudspagina (503 met Retry-After) op een proxy host.
  "npm_host.maintenance": (d) =>
    sum(
      act(d.enabled === false ? "npm_host.maintenance/off" : "npm_host.maintenance"),
      str(d.domain),
      d.lan === true ? w("part.lanAllowed") : null,
      rollback(d, "part.rollbackFailedNpm"),
    ),
  // Backlog 247: de toegang wijzigen zonder de bescherming weg te halen.
  "npm_host.access": (d, action) => {
    const from = accessText(d.van);
    const to = accessText(d.naar);
    return sum(
      act(action),
      str(d.domain),
      from && to ? w("part.fromTo", { from, to }) : null,
      rollback(d, "part.rollbackFailedAuthentik"),
    );
  },
  // Backlog 174: de knop op Systeemstatus.
  "npm_host.websockets": (d, action) =>
    sum(
      act(action),
      str(d.domain),
      d.how === "toggle" ? w("part.wsToggle") : d.how === "block" ? w("part.wsBlock") : null,
    ),
  "application.created": named("name"),
  "application.updated": fixed,
  "application.deleted": named("name"),
  "application.create": fixed,
  "application.update": fixed,
  "application.delete": fixed,
  "app.health": named("domain", "message"),
  "app_login.configure": fixed,
  "app_login.config_viewed": fixed,
  "app_login.remove": fixed,
  "authentik_events.view": fixed,
  "authentik_mfa.view": fixed,
  "authentik_inactive.view": fixed,
  "authentik_app_mfa.view": fixed,
  "authentik_sessions.view": fixed,
  "authentik_tokens.view": fixed,
  "authentik_reputation.view": fixed,
  "authentik_recovery.view": fixed,
  "authentik.recovery_link": (d, action) =>
    sum(act(action), str(d.gebruiker), str(d.fout) && (known("recoveryFailed", d.fout) ?? str(d.fout))),
  "authentik.reputation.clear": named("gebruikersnaam", "ip"),
  "authentik.session.logout": (d) =>
    sum(
      act(d.alles === true ? "authentik.session.logout/all" : "authentik.session.logout"),
      str(d.gebruiker),
      d.alles === true && amount(d.sessies, "sessions"),
      typeof d.vaultx_gebruiker === "string" && w("part.vaultxUser", { name: d.vaultx_gebruiker }),
      d.onvolledig === true && w("part.incomplete"),
    ),
  "authentik_group.view": fixed,
  "authentik_group.create": named("group"),
  "authentik_group.sync": (d, action) =>
    sum(act(action), str(d.group), some(d.added, "membersAdded"), some(d.removed, "membersRemoved")),
  "authentik_invite.view": fixed,
  "authentik_invite.create": (d, action) =>
    sum(act(action), str(d.groep), amount(d.dagen, "daysValid"), str(d.email)),
  "authentik_invite.revoke": named("groep"),
  "ldap.setup": fixed,
  "ldap.update": fixed,
  "ldap.remove": fixed,
  "ldap.test": fixed,
  "ldap.health": fixed,
  "ldap.config_viewed": fixed,
  "ldap.view": fixed,
  "ldap.mfa_view": fixed,
  "ldap.deployment_viewed": fixed,
  "ldap.mfa_enforce": fixed,
  "ldap.mfa_relax": fixed,
  "sso_migration.apply": fixed,
  "sso_migration.rollback": fixed,
  "sso_migration.status": fixed,
  "sso_migration.target": fixed,
  "sso_migration.view": fixed,
  "sso_cleanup.view": fixed,
  "sso_migration.preview": fixed,
  "sso_migration.rollback_preview": fixed,
  "sso_migration.breakglass": fixed,
  "sso_migration.breakglass_tested": fixed,
  "sso_beheer.authentik": fixed,
  "sso_beheer.authentik_icons": (d, action) =>
    sum(act(action), Array.isArray(d.slugs) ? amount(d.slugs, "apps") : ""),
  "sso_beheer.app": fixed,
  "sso_beheer.autofill": fixed,
  "sso_plugin.install": named("plugin", "version", "host"),
  "sso_plugin.uninstall": named("plugin", "host"),
  "sso_plugin.target_created": fixed,
  "sso_plugin.target_updated": fixed,
  "sso_plugin.target_deleted": fixed,
  "sso_plugin.host_key_confirmed": fixed,
  "sso_plugin.inspect": fixed,
  "sso_plugin.report": fixed,
  "sso_plugin.status": named("plugin"),
  "sso_plugin.daily": fixed,
  // Enkel als beheerdersrechten ontbreken (geweigerd); gelukt heeft een eigen actie hierboven.
  "sso_plugin.list": fixed,
  "sso_plugin.bundle": fixed,
  "sso_plugin.create": fixed,
  "sso_plugin.update": fixed,
  "sso_plugin.delete": fixed,
  "sso_plugin.host_key": fixed,
  "sso_plugin.rollout": fixed,
  "sso_plugin.check": fixed,
};

/** Alle acties met een zin (de test kijkt elke taal na). */
export const AUDIT_ACTIONS: readonly string[] = Object.keys(ACTIONS);

/** npm_manage.<actie> en npm_manage.<soort>.<actie> (NPM beheren); soorten en acties in audit.json. */
function npmManage(action: string, d: Details): string | null {
  const parts = action.split(".").slice(1);
  if (parts.length === 1) {
    const verb = known("npmActions", parts[0]);
    return verb ? w("npm.manage", { verb }) : null;
  }
  const [kind, verbKey] = parts;
  const what = known("npmKinds", kind);
  const verb = known("npmActions", verbKey);
  if (!what || !verb || parts.length !== 2) return null;
  return sum(capital(w("npm.object", { what, verb })), str(d.object));
}

/** Leesbare zin voor een auditregel, of null als VaultX de actie niet kent. */
export function describeAudit(e: Pick<AuditEntry, "action" | "outcome" | "details">): string | null {
  const d: Details = e.details && typeof e.details === "object" ? e.details : {};
  const phrase = Object.hasOwn(ACTIONS, e.action) ? ACTIONS[e.action] : undefined;
  let text: string | null = phrase ? phrase(d, e.action) : null;
  if (text === null && e.action.startsWith("npm_manage.")) text = npmManage(e.action, d);
  if (text === null) return null;
  const extra: Part[] = [];
  // Waarom het misliep: de backend schrijft de reden (nog) in het Nederlands.
  if (e.outcome !== "success") {
    const why = str(d.reason) ?? str(d.error) ?? str(d.refused) ?? str(d.message);
    if (why && !text.includes(why)) extra.push(why);
  }
  // Vanuit welke client (webkluis, extensie, app): bij kluisacties.
  const client = str(d.client);
  if (e.action.startsWith("vault.") && client) extra.push(w("part.viaClient", { client }));
  const rest = extra.filter((p): p is string => typeof p === "string" && p !== "");
  if (!rest.length) return text;
  return text.includes(": ") ? `${text}, ${rest.join(", ")}` : `${text}: ${rest.join(", ")}`;
}

/** Gelukt, mislukt, geweigerd: vertaald op het moment dat je ze leest. */
export const outcomeLabels = labels("audit.outcome", ["success", "failure", "denied"]) as Record<
  AuditEntry["outcome"],
  string
>;
