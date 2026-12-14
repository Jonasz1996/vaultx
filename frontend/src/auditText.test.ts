import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { AuditEntry } from "./api/types";
import { AUDIT_ACTIONS, amount, describeAudit, outcomeLabels } from "./auditText";
import source from "./auditText.ts?raw";
import { loadAll, setLocale, translate } from "./i18n";

// De zinnen staan in locales/<taal>/audit.json. De meeste verwachtingen hieronder zijn Nederlands (zo
// zijn ze ontstaan); onderaan staan Engelse en de controle dat elke actie in elke taal een zin heeft.
beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

const entry = (action: string, details: Record<string, unknown> = {}, outcome: AuditEntry["outcome"] = "success") => ({
  action,
  outcome,
  details,
});

describe("describeAudit", () => {
  it("vat exports en imports samen met aantallen", () => {
    expect(describeAudit(entry("vault.config.export", { count: 8, scope: "alles" }))).toBe(
      "Configs exporteren: 8 bestanden, hele kluis",
    );
    expect(describeAudit(entry("vault.config.export", { count: 1, scope: "map" }))).toBe(
      "Configs exporteren: 1 bestand, één map",
    );
    expect(
      describeAudit(entry("vault.config.import.done", { created: 3, updated: 1, unchanged: 0, skipped: 2 })),
    ).toBe("Configs importeren: 3 nieuw, 1 bijgewerkt, 2 overgeslagen");
    expect(describeAudit(entry("vault.note.export", { notes: 12, attachments: 0 }))).toBe(
      "Notities exporteren: 12 notities",
    );
    expect(describeAudit(entry("vault.note.import.done", { notes: 1, attachments: 2, skipped: 0 }))).toBe(
      "Notities importeren: 1 notitie, 2 bijlagen",
    );
    expect(describeAudit(entry("vault.export", { format: "noodkit", items: 40, notes: 3 }))).toBe(
      "Noodkit maken: 40 items, 3 notities",
    );
    expect(
      describeAudit(entry("vault.export", { format: "zip", items: 9, notes: 0, attachments: 3, versleuteld: false })),
    ).toBe("Kluis exporteren (zip): 9 items, 3 bijlagen, niet versleuteld");
    expect(
      describeAudit(entry("vault.export", { format: "json", items: 9, notes: 0, attachments: 0, versleuteld: true })),
    ).toBe("Kluis exporteren (json): 9 items");
    expect(describeAudit(entry("audit.export", { rows: 5000, truncated: true }))).toBe(
      "Auditlog exporteren: 5000 regels, afgekapt",
    );
  });

  it("noemt hoeveel toestellen de tweede stap vergaten (backlog 147), zonder de reden twee keer", () => {
    expect(
      describeAudit(
        entry("vault.2fa.enable", { method: "beveiligingssleutel", name: "YubiKey", passkey: false, remember_revoked: 1 }),
      ),
    ).toBe("Tweede stap van de kluis toevoegen: beveiligingssleutel, YubiKey, 1 onthouden toestel vergeten");
    expect(
      describeAudit(
        entry("vault.2fa.disable", { reason: "herstelcode gebruikt", client: "Android", remember_revoked: 2 }),
      ),
    ).toBe("Tweede stap van de kluis verwijderen: herstelcode gebruikt, 2 onthouden toestellen vergeten, via Android");
    expect(describeAudit(entry("vault.2fa.enable", { method: "authenticator" }))).toBe(
      "Tweede stap van de kluis toevoegen: authenticator-app",
    );
    expect(
      describeAudit(entry("vault.2fa.disable", { reason: "tweede stap ontbreekt of klopt niet" }, "failure")),
    ).toBe("Tweede stap van de kluis verwijderen: tweede stap ontbreekt of klopt niet");
  });

  it("noemt de manier van aanmelden en de reden van een mislukte poging", () => {
    expect(describeAudit(entry("auth.login", { groups: ["admins"], is_admin: true }))).toBe("Aanmelden via Authentik");
    expect(describeAudit(entry("auth.login", { method: "password", van_buitenaf: true }))).toBe(
      "Aanmelden met wachtwoord: van buitenaf",
    );
    expect(describeAudit(entry("auth.login", { method: "ldap", reason: "account geblokkeerd" }, "failure"))).toBe(
      "Aanmelden via LDAP: account geblokkeerd",
    );
    expect(
      describeAudit(entry("auth.login", { method: "password", reason: "wachtwoord onjuist", locked_minutes: 15 }, "denied")),
    ).toBe("Aanmelden met wachtwoord: 15 min geblokkeerd, wachtwoord onjuist");
    // Bij een gelukte actie is "reason" geen foutmelding (bv. de reden van een toegangsaanvraag).
    expect(describeAudit(entry("access_request.create", { application: "Grafana", reason: "nodig" }))).toBe(
      "Toegang aanvragen: Grafana",
    );
  });

  it("zet de client achter kluisacties", () => {
    expect(describeAudit(entry("vault.item.update", { type: 1, client: "Edge-extensie" }))).toBe(
      "Kluisitem wijzigen: login, via Edge-extensie",
    );
    expect(describeAudit(entry("vault.unlock", { client: "Webkluis" }))).toBe("Kluis ontgrendelen: via Webkluis");
    expect(describeAudit(entry("vault.login", { reason: "fout master password", client: "CLI" }, "failure"))).toBe(
      "Aanmelden bij de kluis: fout master password, via CLI",
    );
  });

  it("describes unlocking with a passkey (backlog 264)", () => {
    expect(describeAudit(entry("vault.login", { via: "passkey", passkey: "Telefoon", client: "Chrome" }))).toBe(
      "Kluis ontgrendelen met een passkey: Telefoon, via Chrome",
    );
    expect(describeAudit(entry("vault.unlock", { via: "passkey", passkey: "YubiKey" }))).toBe(
      "Kluis ontgrendelen met een passkey: YubiKey",
    );
    expect(
      describeAudit(entry("vault.unlock", { via: "passkey", reason: "passkey niet aanvaard" }, "failure")),
    ).toBe("Kluis ontgrendelen met een passkey: passkey niet aanvaard");
    expect(describeAudit(entry("vault.passkey_unlock.add", { name: "Telefoon", passkey: true }))).toBe(
      "Passkey koppelen om de kluis te ontgrendelen: Telefoon",
    );
    expect(describeAudit(entry("vault.passkey_unlock.remove", { name: "Telefoon" }))).toBe(
      "Passkey om de kluis te ontgrendelen weghalen: Telefoon",
    );
  });

  it("describes the maintenance page (backlog 259)", () => {
    expect(
      describeAudit(entry("npm_host.maintenance", { domain: "wiki.example.com", enabled: true, lan: true, status: "applied" })),
    ).toBe("Onderhoudspagina zetten op een NPM-host: wiki.example.com, je LAN mag erdoor");
    expect(
      describeAudit(entry("npm_host.maintenance", { domain: "wiki.example.com", enabled: false, status: "rolled_back" })),
    ).toBe("Onderhoudspagina weghalen van een NPM-host: wiki.example.com, mislukt, alles teruggezet");
  });

  it("toont plugins, integraties en tweede stappen leesbaar", () => {
    expect(describeAudit(entry("plugin.updated", { ntfy: true, passkeys: false, sends: null }))).toBe(
      "Plugins wijzigen: ntfy aan, passkeys uit, sends standaard",
    );
    expect(describeAudit(entry("integration.updated", { keys: ["ntfy_token", "ntfy_url"], cleared: ["ntfy_token"] }))).toBe(
      "Integraties wijzigen: ntfy_token, ntfy_url, gewist: ntfy_token",
    );
    expect(describeAudit(entry("auth.2fa.enable", { method: "beveiligingssleutel", name: "YubiKey", passkey: true }))).toBe(
      "Tweede stap toevoegen: passkey, YubiKey",
    );
    expect(describeAudit(entry("auth.2fa.disable", { via: "beheerder", keys: 2, authenticator_app: true }))).toBe(
      "Tweede stap verwijderen: 2 sleutels, authenticator-app, door een beheerder",
    );
    expect(describeAudit(entry("membership.updated", { from: "member", to: "admin" }))).toBe(
      "Rol van een teamlid wijzigen: Lid → Beheerder",
    );
    // Backlog 156: uit de organisatie (geen team) neemt ook de sleutel van de gedeelde kluis mee.
    expect(describeAudit(entry("membership.deleted", { team_id: null, role: "member", vault_key_removed: true }))).toBe(
      "Lid uit de organisatie verwijderen: sleutel van de gedeelde kluis ingetrokken",
    );
    expect(describeAudit(entry("membership.deleted", { team_id: "t1", role: "member" }))).toBe("Lid uit een team verwijderen");
    expect(describeAudit(entry("membership.created", { team_id: null, role: "admin" }))).toBe(
      "Lid toevoegen aan de organisatie: Beheerder",
    );
    // Backlog 164: export van een gedeelde kluis vanuit een Bitwarden-app.
    expect(describeAudit(entry("vault.org_export", { items: 3, collections: 1 }))).toContain(
      "Hele gedeelde kluis exporteren: 3 items, 1 collectie",
    );
    // Backlog 174: websockets herstellen vanaf Systeemstatus.
    expect(describeAudit(entry("npm_host.websockets", { domain: "vaultx.example.com", how: "block" }))).toBe(
      "Websockets voor de live sync herstellen in NPM: vaultx.example.com, blok in Advanced",
    );
    // Backlog 247: de toegang van een beschermde host wijzigen.
    expect(
      describeAudit(
        entry("npm_host.access", { domain: "grafana.example.com", van: "organization", naar: "team:ops", status: "applied" }),
      ),
    ).toBe("Toegang van een beschermde NPM-host wijzigen: grafana.example.com, van organisatie naar team ops");
    expect(
      describeAudit(entry("npm_host.access", { domain: "grafana.example.com", van: "team:ops", naar: "all", status: "rolled_back" })),
    ).toBe(
      "Toegang van een beschermde NPM-host wijzigen: grafana.example.com, van team ops naar alle Authentik-gebruikers, " +
        "mislukt, alles teruggezet",
    );
    // Backlog 168: archief per persoon bij een gedeelde kluis; een eigen item blijft kort.
    expect(describeAudit(entry("vault.item.archive", { client: "web", enkel_voor_jou: true }))).toContain(
      "Kluisitem archiveren: gedeeld item, enkel voor zichzelf",
    );
    expect(describeAudit(entry("vault.item.unarchive", { client: "web" }))).toContain("Kluisitem uit het archief halen");
    expect(describeAudit(entry("vault.item.unarchive", { client: "web" }))).not.toContain("gedeeld");
  });

  it("kent NPM beheren en geeft null voor onbekende acties", () => {
    expect(describeAudit(entry("npm_manage.proxy_host.update", { object: "app.example.org" }))).toBe(
      "Proxyhost wijzigen in NPM: app.example.org",
    );
    expect(describeAudit(entry("npm_manage.preview"))).toBe("NPM beheren: voorbeeld bekijken");
    expect(describeAudit(entry("npm_manage.iets.raars"))).toBeNull();
    expect(describeAudit(entry("bestaat.niet"))).toBeNull();
  });

  it("kent ook Links en acties die enkel geweigerd voorkomen (backlog 152)", () => {
    expect(
      describeAudit(
        entry("links.import", { source: "linkwarden", links_created: 12, links_updated: 0, collections_created: 2, archives_added: 0, skipped: 1 }),
      ),
    ).toBe("Links importeren uit Linkwarden: 12 nieuwe links, 2 nieuwe collecties, 1 overgeslagen");
    expect(describeAudit(entry("links.import", { source: "iets", links_created: 1 }))).toBe("Links importeren: 1 nieuwe link");
    // Backlog 272: OPML, enkel aantallen.
    expect(
      describeAudit(
        entry("links.feed.import", { collectie: "RSS", feeds: 4, overgeslagen: 2, collecties_nieuw: 1 }),
      ),
    ).toBe("RSS-feeds uit OPML importeren: RSS, 4 feeds, 1 nieuwe collectie, 2 overgeslagen");
    expect(describeAudit(entry("links.feed.export", { feeds: 1 }))).toBe("RSS-feeds als OPML exporteren: 1 feed");
    // Backlog 243: markeringen komen mee.
    expect(
      describeAudit(entry("links.import", { source: "vaultx", links_created: 0, links_updated: 1, highlights_added: 3 })),
    ).toBe("Links importeren uit een VaultX-export: 0 nieuwe links, 1 bijgewerkt, 3 markeringen");
    expect(describeAudit(entry("links.tag.rename", { old: "homelab", new: "lab" }))).toBe("Tag hernoemen: homelab → lab");
    // Backlog 210: één regel voor een hele selectie.
    expect(describeAudit(entry("links.bulk", { actie: "move", aantal: 3, collectie: "Homelab", gewijzigd: 2 }))).toBe(
      "Links verplaatsen: 3 links, naar Homelab, 2 gewijzigd",
    );
    expect(describeAudit(entry("links.bulk", { actie: "move", aantal: 1, collectie: null, gewijzigd: 1 }))).toBe(
      "Links verplaatsen: 1 link, naar zonder collectie",
    );
    expect(describeAudit(entry("links.bulk", { actie: "tag", aantal: 2, tags: ["lab", "docs"], gewijzigd: 2 }))).toBe(
      "Tags toevoegen aan links: 2 links, #lab #docs",
    );
    expect(
      describeAudit(entry("links.bulk", { actie: "delete", aantal: 60, hosts: ["a.example", "b.example"], hosts_meer: 58, gewijzigd: 60 })),
    ).toBe("Links verwijderen: 60 links, a.example, b.example en 58 meer");
    // Backlog 248: dubbels samenvoegen, met enkel de hosts.
    expect(
      describeAudit(
        entry("links.merge", { groups: 1, removed: 2, tags_added: 1, highlights_moved: 0, archives_moved: 1, hosts: ["a.example"] }),
      ),
    ).toBe("Dubbele links samenvoegen: 2 links weg, 1 tag erbij, 1 kopie verhuisd, a.example");
    expect(describeAudit(entry("links.merge", { groups: 3, removed: 3, tags_added: 0, hosts: ["a.example", "b.example"] }))).toBe(
      "Dubbele links samenvoegen in 3 groepen: 3 links weg, a.example, b.example",
    );
    // Backlog 215: enkel de host, nooit het hele adres.
    expect(describeAudit(entry("links.check", { host: "b.example", uitkomst: "ok" }))).toBe(
      "Link opnieuw nakijken: b.example, bereikbaar",
    );
    // Backlog 212: afmelden in Authentik, zonder IP-adressen.
    // Backlog 275: één sessie, of alle andere.
    expect(describeAudit(entry("session.revoked", { via: "password", current: false }))).toBe(
      "Een sessie afmelden: via wachtwoord",
    );
    expect(describeAudit(entry("session.revoked", { via: "oidc", current: true }))).toBe(
      "Een sessie afmelden: via Authentik, de huidige",
    );
    expect(describeAudit(entry("session.revoked_all", { count: 2, others_only: true }))).toBe(
      "Alle andere sessies beëindigen: 2 sessies",
    );
    expect(describeAudit(entry("session.revoked_all", { count: 1 }))).toBe(
      "Alle sessies van een gebruiker beëindigen: 1 sessie",
    );
    expect(describeAudit(entry("authentik.session.logout", { gebruiker: "bob", sessies: 1 }))).toBe(
      "Sessie in Authentik afmelden: bob",
    );
    expect(describeAudit(entry("authentik.session.logout", { gebruiker: "bob", sessies: 3, alles: true }))).toBe(
      "Alle sessies in Authentik afmelden: bob, 3 sessies",
    );
    expect(
      describeAudit(entry("authentik.session.logout", { gebruiker: "bob", sessies: 1, alles: true, onvolledig: true })),
    ).toBe("Alle sessies in Authentik afmelden: bob, 1 sessie, niet afgemaakt");
    // Backlog 269: bij het deactiveren van een VaultX-gebruiker.
    expect(
      describeAudit(
        entry("authentik.session.logout", { gebruiker: "bob", sessies: 2, alles: true, vaultx_gebruiker: "bob" }),
      ),
    ).toBe("Alle sessies in Authentik afmelden: bob, 2 sessies, VaultX-gebruiker bob");
    // AuditService.deny() schrijft geen details; "geweigerd" staat in de kolom ernaast.
    expect(describeAudit(entry("sso_plugin.rollout", {}, "denied"))).toBe("SSO-plugin uitrollen of verwijderen");
    expect(describeAudit(entry("npm_manage.network_preview", {}, "denied"))).toBe(
      "NPM beheren: voorbeeld van een netwerkwijziging bekijken",
    );
  });

  it("struikelt niet over rare details", () => {
    expect(describeAudit(entry("vault.config.export", { count: "acht", scope: 3 }))).toBe("Configs exporteren");
    expect(describeAudit(entry("media_sync.push", { size: 1536, items: 2, notes: 0, pruned: 0 }))).toBe(
      "Momentopname naar media sturen: 2 items, 2 kB",
    );
  });
});

describe("amount", () => {
  it("telt getallen en lijsten", () => {
    expect(amount(1, "rows")).toBe("1 regel");
    expect(amount(["a", "b"], "files")).toBe("2 bestanden");
    expect(amount(undefined, "rows")).toBeNull();
  });
});

describe("describeAudit Links", () => {
  it("zegt met wie een linkcollectie gedeeld werd (backlog 260)", () => {
    expect(
      describeAudit(
        entry("links.collection.member_add", { collection: "Homelab", kind: "team", member: "Ops", role: "edit" }),
      ),
    ).toBe("Linkcollectie delen met mensen: Homelab, team Ops, bewerken");
    expect(
      describeAudit(
        entry("links.collection.member_role", { collection: "Homelab", kind: "user", member: "Bob", role: "view" }),
      ),
    ).toBe("Rol in een gedeelde linkcollectie wijzigen: Homelab, gebruiker Bob, bekijken");
    expect(describeAudit(entry("links.collection.member_remove", { collection: "Homelab", kind: "user", member: "Bob" }))).toBe(
      "Linkcollectie niet meer delen: Homelab, gebruiker Bob",
    );
    expect(describeAudit(entry("links.collection.member_leave", { collection: "Homelab" }))).toBe(
      "Gedeelde linkcollectie verlaten: Homelab",
    );
  });
});

describe("describeAudit Authentik-uitnodigingen", () => {
  it("toont de groep, hoe lang en voor wie, nooit de link", () => {
    expect(
      describeAudit(
        entry("authentik_invite.create", {
          uitnodiging: "vaultx-acme-ops-a1b2c3",
          groep: "vaultx:acme/ops",
          dagen: 7,
          email: "kim@example.com",
        }),
      ),
    ).toBe("Uitnodiging via Authentik maken: vaultx:acme/ops, 7 dagen geldig, kim@example.com");
    expect(describeAudit(entry("authentik_invite.create", { groep: "vaultx:acme", dagen: 1 }))).toBe(
      "Uitnodiging via Authentik maken: vaultx:acme, 1 dag geldig",
    );
    expect(describeAudit(entry("authentik_invite.revoke", { uitnodiging: "x", groep: "vaultx:acme/ops" }))).toBe(
      "Uitnodiging via Authentik intrekken: vaultx:acme/ops",
    );
  });
});

describe("describeAudit Linkwarden-extensie", () => {
  it("zegt langs waar een link binnenkwam en wat er bij opgeladen werd", () => {
    expect(describeAudit(entry("links.link.create", { url: "https://example.com", via: "linkwarden" }))).toBe(
      "Link toevoegen: https://example.com, via de Linkwarden-extensie",
    );
    expect(describeAudit(entry("links.link.create", { url: "https://example.com", via: "invuller" }))).toBe(
      "Link toevoegen: https://example.com, via VaultX Invuller",
    );
    expect(describeAudit(entry("links.link.create", { url: "https://example.com" }))).toBe(
      "Link toevoegen: https://example.com",
    );
    expect(describeAudit(entry("links.link.upload", { soort: "screenshot", grootte: 2048 }))).toBe(
      "Screenshot bij een link opladen: 2 kB",
    );
  });
});

describe("describeAudit notities publiceren", () => {
  it("zegt hoe lang en hoe groot, nooit de titel", () => {
    expect(describeAudit(entry("vault.note.publish", { dagen: 7, grootte: 2048 }))).toBe(
      "Notitie publiceren via een geheime link: 7 dagen geldig, 2 kB",
    );
    expect(describeAudit(entry("vault.note.publish.update", { dagen: 1, grootte: 100 }))).toBe(
      "Gepubliceerde notitie bijwerken: 1 dag geldig, 100 B",
    );
    expect(describeAudit(entry("vault.note.publish.link"))).toBe("Nieuwe link voor een gepubliceerde notitie");
    expect(describeAudit(entry("vault.note.unpublish", { geopend: 3, verlopen: false }))).toBe(
      "Notitie niet meer publiceren: 3 keer geopend",
    );
    expect(describeAudit(entry("vault.note.unpublish", { geopend: 1, verlopen: true }))).toBe(
      "Verlopen publicatie van een notitie verwijderen: 1 keer geopend",
    );
  });

  it("pictogrammen in Authentik (backlog 268)", () => {
    expect(describeAudit(entry("sso_beheer.authentik_icons", { slugs: ["a", "b"], mislukt: 0 }))).toBe(
      "Pictogrammen van VaultX in Authentik zetten: 2 apps",
    );
  });
});

describe("elke taal", () => {
  it("geeft elke actie een zin in elke taal, zonder sleutels of open plaatshouders", () => {
    for (const code of ["nl", "en"]) {
      setLocale(code);
      for (const action of AUDIT_ACTIONS) {
        const text = describeAudit(entry(action));
        expect([code, action, text !== null && !/audit\.|\{\w+\}/.test(text)]).toEqual([code, action, true]);
      }
    }
    setLocale("nl");
  });

  it("elke vaste sleutel in auditText.ts bestaat in het taalbestand", () => {
    // act("x") = audit.actions.x, w("x") = audit.x
    const used = [...source.matchAll(/\b(act|w)\("([^"]+)"/g)].map((m) =>
      m[1] === "act" ? `audit.actions.${m[2]}` : `audit.${m[2]}`,
    );
    expect(used.length).toBeGreaterThan(40);
    for (const key of used) {
      expect([key, translate("en", key) !== key, translate("nl", key) !== key]).toEqual([key, true, true]);
    }
  });

  it("spreekt Engels als de gebruiker Engels koos", () => {
    setLocale("en");
    expect(describeAudit(entry("vault.config.export", { count: 8, scope: "alles" }))).toBe(
      "Export configs: 8 files, whole vault",
    );
    expect(describeAudit(entry("vault.config.export", { count: 1, scope: "map" }))).toBe("Export configs: 1 file, one folder");
    expect(describeAudit(entry("auth.login", { method: "password", van_buitenaf: true }))).toBe(
      "Sign in with password: from outside",
    );
    expect(describeAudit(entry("auth.login", {}))).toBe("Sign in via Authentik");
    expect(describeAudit(entry("vault.2fa.enable", { method: "authenticator" }))).toBe(
      "Add two-step login to the vault: authenticator app",
    );
    expect(describeAudit(entry("npm_manage.proxy_host.create", { object: "app.example.com" }))).toBe(
      "Create proxy host in NPM: app.example.com",
    );
    expect(describeAudit(entry("vault.item.create", { client: "web" }))).toBe("Create vault item: via web");
    expect(outcomeLabels.denied).toBe("denied");
    expect(amount(2, "rows")).toBe("2 entries");
    setLocale("nl");
    expect(outcomeLabels.denied).toBe("geweigerd");
  });
});
