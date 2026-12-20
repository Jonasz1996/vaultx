// Dubbele items vinden en samenvoegen (grote update 18/12, punt 5). Vaak na een import: dezelfde
// login twee of drie keer, met een ander wachtwoord, adres of notitie. Alles gebeurt in de browser,
// de server ziet enkel het samengevoegde item (versleuteld) en de andere items in de prullenbak.
//
// Dubbel = logins in dezelfde kluis (persoonlijk of dezelfde gedeelde kluis) met dezelfde
// gebruikersnaam voor dezelfde site (host en poort, zonder "www."). Zonder adres: dezelfde naam,
// gebruikersnaam en wachtwoord. Samenvoegen houdt het item dat het laatst gewijzigd werd en neemt
// van de andere alles mee wat het nog niet heeft: adressen, eigen velden, notities, passkeys, de
// verificatiecode en elk ander wachtwoord (in de wachtwoordgeschiedenis). Niets gaat dus verloren;
// de andere items gaan naar de prullenbak (30 dagen terug te zetten). Een item met bijlagen of met een
// passkey die niet te ontsleutelen is, gaat nooit naar de prullenbak: het wordt dan zelf het item dat
// blijft (bijlagen), of het blijft gewoon staan.

import type { FieldView, HistoryView, ItemView, PasskeyView, UriView } from "./items";

export interface DuplicateGroup {
  /** Sleutel van de groep (site en gebruikersnaam), stabiel tussen twee renders. */
  key: string;
  /** Wat de lijst toont: de site (of de naam) en de gebruikersnaam. */
  site: string;
  username: string;
  items: ItemView[];
}

/** Host (en poort) van een adres, zonder "www.", in kleine letters; null voor iets zonder host. */
export function siteOf(uri: string): string | null {
  let s = uri.trim();
  if (!s) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = `https://${s}`;
  try {
    const u = new URL(s);
    if (u.protocol !== "https:" && u.protocol !== "http:") return `${u.protocol}${u.host || u.pathname}`.toLowerCase();
    if (!u.hostname) return null;
    return u.host.toLowerCase().replace(/^www\./, "");
  } catch {
    return null;
  }
}

function eligible(i: ItemView): boolean {
  return i.type === 1 && !i.deletedDate && !i.archivedDate && !i.broken && i.edit;
}

/** Groepen van twee of meer dubbele logins, de grootste eerst. */
export function findDuplicates(items: ItemView[]): DuplicateGroup[] {
  const list = items.filter(eligible);
  // Union-find over de items: twee items in dezelfde groep als ze een sleutel delen.
  const parent = new Map<string, string>();
  const find = (id: string): string => {
    let r = id;
    while (parent.get(r) !== r) r = parent.get(r)!;
    parent.set(id, r);
    return r;
  };
  const byKey = new Map<string, string>();
  const labelOf = new Map<string, { site: string; username: string }>();
  for (const i of list) {
    parent.set(i.id, i.id);
    const scope = i.organizationId ?? "";
    const user = i.login.username.trim().toLowerCase();
    const sites = [...new Set(i.login.uris.map((u) => siteOf(u.uri)).filter((s): s is string => Boolean(s)))];
    const keys = sites.length
      ? sites.map((s) => `${scope}|${user}|${s}`)
      : i.login.password
        ? [`${scope}|${user}|naam:${i.name.trim().toLowerCase()}|${i.login.password}`]
        : [];
    for (const k of keys) {
      const other = byKey.get(k);
      if (other) parent.set(find(i.id), find(other));
      else byKey.set(k, i.id);
    }
    if (!labelOf.has(i.id)) labelOf.set(i.id, { site: sites[0] ?? i.name, username: i.login.username });
  }
  const groups = new Map<string, ItemView[]>();
  for (const i of list) {
    const r = find(i.id);
    groups.set(r, [...(groups.get(r) ?? []), i]);
  }
  return [...groups.values()]
    .filter((g) => g.length > 1)
    .map((g) => {
      const sorted = [...g].sort((a, b) => a.id.localeCompare(b.id));
      const label = labelOf.get(sorted[0].id)!;
      return { key: sorted.map((i) => i.id).join(","), site: label.site, username: label.username, items: sorted };
    })
    .sort((a, b) => b.items.length - a.items.length || a.site.localeCompare(b.site));
}

export interface MergePlan {
  /** Het item dat blijft, met alles van de andere erbij (nog niet bewaard). */
  merged: ItemView;
  /** Naar de prullenbak na het bewaren. */
  trash: string[];
  /** Blijven staan omdat ze bijlagen hebben (enkel als meer dan één item bijlagen heeft). */
  kept: string[];
}

const time = (s: string | null | undefined) => (s ? Date.parse(s) || 0 : 0);

/** Welk item blijft: dat met bijlagen, anders het laatst gewijzigde. */
function pickKeeper(items: ItemView[]): ItemView {
  const withFiles = items.filter((i) => i.attachments.length > 0);
  const pool = withFiles.length ? withFiles : items;
  return [...pool].sort((a, b) => time(b.revisionDate) - time(a.revisionDate) || a.id.localeCompare(b.id))[0];
}

/** Het plan om een groep samen te voegen. Pure functie: bewaart niets. */
export function planMerge(items: ItemView[]): MergePlan {
  const keeper = pickKeeper(items);
  const others = items.filter((i) => i.id !== keeper.id);
  // Een passkey die niet te ontsleutelen is, kan niet mee naar het item dat blijft: dat item gaat
  // dan niet naar de prullenbak (na 30 dagen zou de passkey weg zijn), het blijft gewoon staan.
  const kept = others.filter((i) => i.attachments.length > 0 || i.login.passkeys.some((p) => p.raw)).map((i) => i.id);
  const absorbed = others.filter((i) => !kept.includes(i.id));
  const newestFirst = [...absorbed].sort((a, b) => time(b.revisionDate) - time(a.revisionDate));

  const uris: UriView[] = [...keeper.login.uris.filter((u) => u.uri.trim())];
  const seenUri = new Set(uris.map((u) => u.uri.trim()));
  const fields: FieldView[] = [...keeper.fields];
  const seenField = new Set(fields.map((f) => `${f.type}|${f.name}|${f.value}`));
  const passkeys: PasskeyView[] = [...keeper.login.passkeys];
  const seenPasskey = new Set(passkeys.map((p) => p.credentialId));
  const notes = keeper.notes.trim() ? [keeper.notes.trim()] : [];
  const history: HistoryView[] = [...keeper.passwordHistory];
  const seenPw = new Set([keeper.login.password, ...history.map((h) => h.password)]);
  let totp = keeper.login.totp;
  let username = keeper.login.username;
  let password = keeper.login.password;

  for (const o of newestFirst) {
    for (const u of o.login.uris) {
      const k = u.uri.trim();
      if (k && !seenUri.has(k)) {
        seenUri.add(k);
        uris.push(u);
      }
    }
    for (const f of o.fields) {
      const k = `${f.type}|${f.name}|${f.value}`;
      if (!seenField.has(k)) {
        seenField.add(k);
        fields.push(f);
      }
    }
    for (const p of o.login.passkeys) {
      if (seenPasskey.has(p.credentialId)) continue;
      seenPasskey.add(p.credentialId);
      passkeys.push(p);
    }
    const n = o.notes.trim();
    if (n && !notes.includes(n)) notes.push(n);
    if (!totp && o.login.totp) totp = o.login.totp;
    if (!username && o.login.username) username = o.login.username;
    if (!password && o.login.password) {
      // Het overgenomen wachtwoord wordt het wachtwoord van het item, niet ook nog eens geschiedenis.
      password = o.login.password;
      seenPw.add(password);
    }
    // Elk ander wachtwoord gaat de geschiedenis in, met de datum van dat item.
    const pws: HistoryView[] = [
      ...(o.login.password ? [{ password: o.login.password, lastUsedDate: o.login.passwordRevisionDate || o.revisionDate }] : []),
      ...o.passwordHistory,
    ];
    for (const h of pws) {
      if (!h.password || seenPw.has(h.password)) continue;
      seenPw.add(h.password);
      history.push(h);
    }
  }
  history.sort((a, b) => time(b.lastUsedDate) - time(a.lastUsedDate));

  const merged: ItemView = {
    ...keeper,
    favorite: items.some((i) => i.favorite),
    reprompt: items.some((i) => i.reprompt),
    folderId: keeper.folderId ?? absorbed.find((i) => i.folderId)?.folderId ?? null,
    notes: notes.join("\n\n---\n\n"),
    fields,
    passwordHistory: history,
    login: { ...keeper.login, username, password, totp, uris, passkeys },
  };
  return { merged, trash: absorbed.map((i) => i.id), kept };
}
