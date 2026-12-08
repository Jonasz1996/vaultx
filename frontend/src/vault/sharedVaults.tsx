// Gedeelde kluizen beheren in de webkluis: aanzetten, leden bevestigen en collecties per team of persoon.
// De organisatiesleutel ontstaat in deze browser en gaat enkel versleuteld (per lid, met zijn publieke
// sleutel) naar VaultX. Collectienamen worden hier met die sleutel versleuteld. Voor het bevestigen toont
// de webkluis de vingerafdrukzin van elk lid (backlog 187), om te vergelijken met wat het lid zelf ziet.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import type { AuditEntry, AuditPage } from "../api/types";
import { formatDate } from "../format";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { OwnPhrase, Phrase, phraseKey, usePhrases, WhereOwnPhrase } from "./fingerprint";
import {
  decryptText,
  encryptText,
  importSymmetricKey,
  newOrgKey,
  openOrgKey,
  openOrgKeyRaw,
  openPrivateKey,
  wrapForPublicKey,
  type UserKey,
} from "./crypto";

interface Member {
  user_id: string;
  name: string;
  email: string | null;
  role: string;
  has_vault: boolean;
  public_key: string | null;
  confirmed: boolean;
}

export interface AccessRow {
  team_id: string | null;
  user_id: string | null;
  read_only: boolean;
  hide_passwords: boolean;
  manage: boolean;
}

interface Collection {
  id: string;
  name: string;
  read_only: boolean;
  hide_passwords: boolean;
  manage: boolean;
  access?: AccessRow[];
}

interface OrgRow {
  organization_id: string;
  name: string;
  slug: string;
  role: string;
  enabled: boolean;
  has_key: boolean;
  key: string | null;
  can_manage: boolean;
  collections: Collection[];
  members: Member[];
  teams: { id: string; name: string }[];
}

export const ORGS_KEY = ["webvault", "orgs"];

/** Rechten zoals een beheerder ze kiest: één keuze per team of persoon. */
export const LEVELS = {
  none: "Geen toegang",
  read: "Alleen lezen",
  hidden: "Lezen, wachtwoorden verborgen",
  edit: "Bewerken",
  manage: "Beheren",
} as const;
export type Level = keyof typeof LEVELS;

export function levelOf(a: AccessRow | undefined): Level {
  if (!a) return "none";
  if (a.manage) return "manage";
  if (!a.read_only) return "edit";
  return a.hide_passwords ? "hidden" : "read";
}

export function accessFor(level: Level, who: { team_id?: string; user_id?: string }): AccessRow | null {
  if (level === "none") return null;
  return {
    team_id: who.team_id ?? null,
    user_id: who.user_id ?? null,
    read_only: level === "read" || level === "hidden",
    hide_passwords: level === "hidden",
    manage: level === "manage",
  };
}

/** Iets doen met de ruwe organisatiesleutel; de bytes worden daarna gewist. */
async function withRawKey<T>(
  org: OrgRow,
  userKey: UserKey,
  privateKey: string | null,
  fn: (raw: Uint8Array<ArrayBuffer>) => Promise<T>,
): Promise<T> {
  if (!org.key || !privateKey) throw new Error("Je hebt de sleutel van deze gedeelde kluis niet.");
  const raw = await openOrgKeyRaw(org.key, await openPrivateKey(privateKey, userKey));
  try {
    return await fn(raw);
  } finally {
    raw.fill(0);
  }
}

/** Leden die je nu kan bevestigen: ze hebben een kluis (en dus een publieke sleutel). */
function confirmable(org: OrgRow): Member[] {
  if (!org.can_manage || !org.has_key) return [];
  return org.members.filter((m) => !m.confirmed && m.has_vault && m.public_key);
}

/** Alle wachtende leden bevestigen: de organisatiesleutel één keer openen, per lid versleutelen. */
async function confirmMembers(org: OrgRow, members: Member[], userKey: UserKey, privateKey: string | null) {
  await withRawKey(org, userKey, privateKey, async (raw) => {
    for (const m of members) {
      await api.post(`/api/v1/me/vault/orgs/${org.organization_id}/members/${m.user_id}/confirm`, {
        key: await wrapForPublicKey(m.public_key!, raw),
      });
    }
  });
}

/** Melding bovenaan de webkluis voor beheerders: wie wacht op bevestiging, met één knop. */
export function PendingMembersBanner({
  userKey,
  privateKey,
  onChanged,
}: {
  userKey: UserKey;
  privateKey: string | null;
  onChanged: () => void;
}) {
  const orgs = useQuery({ queryKey: ORGS_KEY, queryFn: () => api.get<OrgRow[]>("/api/v1/me/vault/orgs") });
  const [confirming, setConfirming] = useState<ConfirmGroup[] | null>(null);
  const pending = (orgs.data ?? []).map((o) => ({ org: o, members: confirmable(o) })).filter((x) => x.members.length);
  if (!pending.length && !confirming) return null;
  const total = pending.reduce((n, x) => n + x.members.length, 0);
  return (
    <>
      {pending.length > 0 && (
        <div className="info-box row wrap wv-pending" role="status">
          <span>
            {total === 1 ? "1 lid wacht" : `${total} leden wachten`} op toegang tot{" "}
            {pending.map((x) => x.org.name).join(", ")}:{" "}
            {pending.flatMap((x) => x.members.map((m) => m.name)).join(", ")}.
          </span>
          <button className="btn btn-primary" onClick={() => setConfirming(pending)}>
            {total === 1 ? "Bevestigen…" : "Allemaal bevestigen…"}
          </button>
        </div>
      )}
      {confirming && (
        <ConfirmMembersDialog
          groups={confirming}
          userKey={userKey}
          privateKey={privateKey}
          onChanged={onChanged}
          onClose={() => setConfirming(null)}
        />
      )}
    </>
  );
}

interface ConfirmGroup {
  org: OrgRow;
  members: Member[];
}

/**
 * Leden bevestigen na het vergelijken van hun vingerafdrukzin (backlog 187). De zinnen komen uit
 * precies de publieke sleutels waarmee daarna de organisatiesleutel versleuteld wordt: een
 * momentopname bij het openen, ook als de lijst intussen opnieuw van de server komt.
 */
function ConfirmMembersDialog({
  groups,
  userKey,
  privateKey,
  onChanged,
  onClose,
}: {
  groups: ConfirmGroup[];
  userKey: UserKey;
  privateKey: string | null;
  onChanged: () => void;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [snapshot] = useState(groups);
  const people = snapshot.flatMap((g) => g.members.map((m) => ({ org: g.org, member: m, key: m.public_key! })));
  const phrases = usePhrases(people.map((p) => ({ user_id: p.member.user_id, public_key: p.key })));
  const confirm = useMutation({
    mutationFn: async () => {
      for (const g of snapshot) await confirmMembers(g.org, g.members, userKey, privateKey);
    },
    onSuccess: onClose,
    onSettled: async () => {
      await qc.invalidateQueries({ queryKey: ORGS_KEY });
      onChanged();
    },
  });
  const one = people.length === 1 ? people[0].member : null;
  const manyOrgs = snapshot.length > 1;
  return (
    <Modal title={one ? `${one.name} bevestigen` : `${people.length} leden bevestigen`} open onClose={onClose}>
      <p className="small">
        Vergelijk eerst de vingerafdrukzin met wat {one ? one.name : "elk lid"} zelf ziet:{" "}
        <WhereOwnPhrase inVaultX="Gedeelde kluizen" />. Bevestig enkel als de woorden overeenkomen; anders is de sleutel
        niet van die persoon en kan iemand anders meelezen.
      </p>
      <ul className="plain-list stack" aria-label="Vingerafdrukzinnen">
        {people.map(({ org, member, key }) => (
          <li key={`${org.organization_id}:${member.user_id}`}>
            <strong>{member.name}</strong> {member.email && <span className="muted small">({member.email})</span>}
            {manyOrgs && <span className="muted small"> · {org.name}</span>}
            <br />
            <Phrase value={phrases.data?.[phraseKey({ user_id: member.user_id, public_key: key })]} />
          </li>
        ))}
      </ul>
      <ErrorBox error={phrases.error ?? confirm.error} />
      <div className="row">
        <button className="btn btn-primary" disabled={!phrases.data || confirm.isPending} onClick={() => confirm.mutate()}>
          {confirm.isPending ? "Bezig…" : one ? "Komt overeen, bevestigen" : "Komen overeen, allemaal bevestigen"}
        </button>
        <button className="btn btn-ghost" onClick={onClose}>
          Annuleren
        </button>
      </div>
    </Modal>
  );
}

export function SharedVaultsDialog({
  userKey,
  privateKey,
  itemNames,
  onClose,
  onChanged,
}: {
  userKey: UserKey;
  privateKey: string | null;
  /** Ontsleutelde namen van de items, om de activiteit leesbaar te tonen. */
  itemNames: Map<string, string>;
  onClose: () => void;
  onChanged: () => void;
}) {
  const orgs = useQuery({ queryKey: ORGS_KEY, queryFn: () => api.get<OrgRow[]>("/api/v1/me/vault/orgs") });
  const me = useMe();
  return (
    <Modal title="Gedeelde kluizen" open wide onClose={onClose}>
      <p className="small muted">
        Een gedeelde kluis hoort bij een organisatie in VaultX. Wie erin mag, volgt uit je Authentik-groepen
        (organisatie en teams); per collectie kies je welk team of welke persoon mag lezen of bewerken. Ook de
        Bitwarden-apps tonen de gedeelde items.
      </p>
      {orgs.isLoading && <Loading />}
      <ErrorBox error={orgs.error} />
      {orgs.data?.length === 0 && <Empty>Je bent nog geen lid van een organisatie.</Empty>}
      {orgs.data?.map((o) => (
        <OrgPanel
          key={o.organization_id}
          org={o}
          meId={me.data?.id ?? null}
          userKey={userKey}
          privateKey={privateKey}
          itemNames={itemNames}
          onChanged={onChanged}
        />
      ))}
    </Modal>
  );
}

function OrgPanel({
  org,
  meId,
  userKey,
  privateKey,
  itemNames,
  onChanged,
}: {
  org: OrgRow;
  meId: string | null;
  userKey: UserKey;
  privateKey: string | null;
  itemNames: Map<string, string>;
  onChanged: () => void;
}) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<Collection | "new" | null>(null);
  const base = `/api/v1/me/vault/orgs/${org.organization_id}`;
  const done = async () => {
    await qc.invalidateQueries({ queryKey: ORGS_KEY });
    onChanged();
  };

  const names = useQuery({
    queryKey: [...ORGS_KEY, org.organization_id, "names", org.key, org.collections.map((c) => c.name)],
    enabled: !!org.key && !!privateKey,
    queryFn: async () => {
      const key = await openOrgKey(org.key!, await openPrivateKey(privateKey!, userKey));
      const out: Record<string, string> = {};
      for (const c of org.collections) out[c.id] = await decryptText(c.name, key).catch(() => "(niet te ontsleutelen)");
      return out;
    },
  });

  const enable = useMutation({
    mutationFn: async () => {
      const mine = org.members.find((m) => m.user_id === meId);
      if (!mine?.public_key) throw new Error("Je eigen kluis mist een sleutelpaar; log eens in met een Bitwarden-app.");
      const { raw, key } = await newOrgKey();
      try {
        await api.post(base, {
          key: await wrapForPublicKey(mine.public_key, raw),
          collection_name: await encryptText("Algemeen", key),
        });
      } finally {
        raw.fill(0);
      }
    },
    onSuccess: done,
  });

  const [confirming, setConfirming] = useState<Member[] | null>(null);

  const remove = useMutation({
    mutationFn: (c: Collection) => api.delete(`${base}/collections/${c.id}`),
    onSuccess: done,
  });

  const title = (
    <h3 className="row wrap">
      {org.name}
      <Badge tone={org.can_manage ? "info" : "neutral"}>{org.can_manage ? "beheerder" : "lid"}</Badge>
    </h3>
  );

  if (!org.enabled) {
    return (
      <section className="stack">
        {title}
        {org.can_manage ? (
          <>
            <p className="small">
              De gedeelde kluis staat nog uit. Bij aanzetten maakt deze browser een organisatiesleutel en een eerste
              collectie "Algemeen". Daarna bevestig je de leden.
            </p>
            <ErrorBox error={enable.error} />
            <div>
              <button className="btn btn-primary" disabled={enable.isPending || !meId} onClick={() => enable.mutate()}>
                {enable.isPending ? "Bezig…" : "Gedeelde kluis aanzetten"}
              </button>
            </div>
          </>
        ) : (
          <p className="small muted">Een beheerder van de organisatie heeft de gedeelde kluis nog niet aangezet.</p>
        )}
      </section>
    );
  }
  if (!org.has_key) {
    return (
      <section className="stack">
        {title}
        <p className="small muted">Je wacht op bevestiging door een beheerder van de organisatie.</p>
        <OwnPhrase
          meId={meId}
          userKey={userKey}
          privateKey={privateKey}
          hint="Een beheerder ziet bij het bevestigen dezelfde vijf woorden. Vergelijk ze samen, bijvoorbeeld aan de telefoon."
        />
      </section>
    );
  }

  const nameOf = (c: Collection) => names.data?.[c.id] ?? "…";
  const teamName = (id: string) => org.teams.find((t) => t.id === id)?.name ?? "(team)";
  const memberName = (id: string) => org.members.find((m) => m.user_id === id)?.name ?? "(persoon)";
  const waiting = org.members.filter((m) => !m.confirmed);

  return (
    <section className="stack">
      {title}
      {org.can_manage && (
        <>
          <h4>Leden</h4>
          {waiting.length === 0 ? (
            <p className="small muted">Alle {org.members.length} leden zijn bevestigd.</p>
          ) : (
            <ul className="plain-list">
              {waiting.map((m) => (
                <li key={m.user_id} className="row wrap">
                  <span>
                    {m.name} {m.email && <span className="muted small">({m.email})</span>}
                  </span>
                  {m.has_vault && m.public_key ? (
                    <button className="btn" onClick={() => setConfirming([m])} aria-label={`${m.name} bevestigen`}>
                      Bevestigen…
                    </button>
                  ) : (
                    <span className="muted small">heeft nog geen kluis</span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {confirmable(org).length > 1 && (
            <div>
              <button className="btn" onClick={() => setConfirming(confirmable(org))}>
                Allemaal bevestigen ({confirmable(org).length})…
              </button>
            </div>
          )}
          {confirming && (
            <ConfirmMembersDialog
              groups={[{ org, members: confirming }]}
              userKey={userKey}
              privateKey={privateKey}
              onChanged={onChanged}
              onClose={() => setConfirming(null)}
            />
          )}
        </>
      )}
      <h4 className="row wrap">
        Collecties
        {org.can_manage && (
          <button className="btn-link" onClick={() => setEditing("new")}>
            + collectie
          </button>
        )}
      </h4>
      {org.collections.length === 0 ? (
        <p className="small muted">Je hebt nog geen toegang tot collecties.</p>
      ) : (
        <ul className="plain-list">
          {org.collections.map((c) => (
            <li key={c.id}>
              <div className="row wrap">
                <strong>{nameOf(c)}</strong>
                {!org.can_manage && <span className="muted small">{LEVELS[levelOf({ ...c, team_id: null, user_id: null })]}</span>}
                {org.can_manage && (
                  <>
                    <button className="btn-link" onClick={() => setEditing(c)}>
                      wijzigen
                    </button>
                    <button
                      className="btn-link"
                      onClick={() => {
                        if (confirm(`Collectie "${nameOf(c)}" verwijderen? De items blijven in de gedeelde kluis.`))
                          remove.mutate(c);
                      }}
                    >
                      verwijderen
                    </button>
                  </>
                )}
              </div>
              {c.access && (
                <div className="small muted">
                  {c.access.length === 0
                    ? "Enkel beheerders"
                    : c.access
                        .map((a) => `${a.team_id ? `team ${teamName(a.team_id)}` : memberName(a.user_id!)}: ${LEVELS[levelOf(a)].toLowerCase()}`)
                        .join(" · ")}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <ErrorBox error={remove.error} />
      {org.can_manage && (
        <Activity
          org={org}
          describe={(e) => {
            if (!e.target_id) return "";
            if (e.target_type === "vault_item") return itemNames.get(e.target_id) ?? "een item dat je niet (meer) ziet";
            if (e.target_type === "collection") return names.data?.[e.target_id] ?? "een verwijderde collectie";
            if (e.target_type === "user")
              return org.members.find((m) => m.user_id === e.target_id)?.name ?? "een vroeger lid";
            return "";
          }}
        />
      )}
      {editing && (
        <CollectionDialog
          org={org}
          collection={editing === "new" ? null : editing}
          currentName={editing === "new" ? "" : nameOf(editing)}
          userKey={userKey}
          privateKey={privateKey}
          onClose={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await done();
          }}
        />
      )}
    </section>
  );
}

function CollectionDialog({
  org,
  collection,
  currentName,
  userKey,
  privateKey,
  onClose,
  onSaved,
}: {
  org: OrgRow;
  collection: Collection | null;
  currentName: string;
  userKey: UserKey;
  privateKey: string | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [name, setName] = useState(currentName);
  const [levels, setLevels] = useState<Record<string, Level>>(() => {
    const out: Record<string, Level> = {};
    for (const a of collection?.access ?? []) out[(a.team_id ?? a.user_id)!] = levelOf(a);
    return out;
  });
  const save = useMutation({
    mutationFn: async () => {
      const access: AccessRow[] = [];
      for (const t of org.teams) {
        const a = accessFor(levels[t.id] ?? "none", { team_id: t.id });
        if (a) access.push(a);
      }
      for (const m of org.members) {
        const a = accessFor(levels[m.user_id] ?? "none", { user_id: m.user_id });
        if (a) access.push(a);
      }
      const enc = await withRawKey(org, userKey, privateKey, async (raw) =>
        encryptText(name.trim(), await importSymmetricKey(raw.slice())),
      );
      const base = `/api/v1/me/vault/orgs/${org.organization_id}/collections`;
      if (collection) await api.put(`${base}/${collection.id}`, { name: enc, access });
      else await api.post(base, { name: enc, access });
    },
    onSuccess: onSaved,
  });
  const pick = (id: string, label: string) => (
    <label key={id} className="field row wrap">
      <span>{label}</span>
      <select
        aria-label={`Toegang voor ${label}`}
        value={levels[id] ?? "none"}
        onChange={(e) => setLevels({ ...levels, [id]: e.target.value as Level })}
      >
        {(Object.keys(LEVELS) as Level[]).map((l) => (
          <option key={l} value={l}>
            {LEVELS[l]}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <Modal title={collection ? `Collectie "${currentName}"` : "Nieuwe collectie"} open onClose={onClose}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <label className="field">
          <span>Naam</span>
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />
        </label>
        <p className="small muted">
          Beheerders van de organisatie zien altijd alles. Heeft iemand via meerdere teams toegang, dan geldt het ruimste
          recht.
        </p>
        <fieldset className="field">
          <span>Teams</span>
          {org.teams.length === 0 ? <span className="muted small">Deze organisatie heeft geen teams.</span> : null}
          {org.teams.map((t) => pick(t.id, t.name))}
        </fieldset>
        <fieldset className="field">
          <span>Personen</span>
          {org.members.filter((m) => m.confirmed).map((m) => pick(m.user_id, m.name))}
        </fieldset>
        <ErrorBox error={save.error} />
        <div className="row wrap">
          <button type="button" className="btn" onClick={onClose}>
            Annuleren
          </button>
          <button className="btn btn-primary" disabled={!name.trim() || save.isPending}>
            {save.isPending ? "Bezig…" : "Bewaren"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

/** Wat er in een gedeelde kluis gebeurde, in gewone taal. Enkel ids staan in het auditlog. */
export const ACTIVITY: Record<string, string> = {
  "vault.org_enable": "zette de gedeelde kluis aan",
  "vault.org_confirm": "bevestigde",
  "vault.org_key_revoke": "haalde uit de organisatie en trok de sleutel in van",
  "vault.org_export": "exporteerde de hele gedeelde kluis",
  "vault.collection_create": "maakte collectie",
  "vault.collection_update": "wijzigde collectie",
  "vault.collection_delete": "verwijderde collectie",
  "vault.item.create": "maakte",
  "vault.item.share": "deelde",
  "vault.item.update": "wijzigde",
  "vault.item.collections": "zette in andere collecties:",
  "vault.item.trash": "zette in de prullenbak:",
  "vault.item.restore": "haalde uit de prullenbak:",
  "vault.item.delete": "verwijderde definitief:",
  "vault.attachment.upload": "voegde een bijlage toe aan",
  "vault.attachment.delete": "verwijderde een bijlage van",
};

function Activity({ org, describe }: { org: OrgRow; describe: (e: AuditEntry) => string }) {
  const [open, setOpen] = useState(false);
  const log = useQuery({
    queryKey: [...ORGS_KEY, org.organization_id, "activity"],
    enabled: open,
    queryFn: () =>
      api.get<AuditPage>("/api/v1/audit", { organization_id: org.organization_id, action: "vault.", limit: 50 }),
  });
  const rows = (log.data?.items ?? []).filter((e) => e.action in ACTIVITY);
  return (
    <>
      <h4 className="row wrap">
        Activiteit
        <button className="btn-link" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? "verbergen" : "tonen"}
        </button>
      </h4>
      {open && log.isLoading && <Loading />}
      {open && <ErrorBox error={log.error} />}
      {open && log.data && rows.length === 0 && <p className="small muted">Nog niets gebeurd.</p>}
      {open && rows.length > 0 && (
        <ul className="plain-list small wv-activity">
          {rows.map((e) => (
            <li key={e.id}>
              <span className="muted">{formatDate(e.occurred_at)}</span> {e.actor_label ?? "iemand"}{" "}
              {ACTIVITY[e.action]} <strong>{describe(e)}</strong>
              {e.outcome !== "success" && <Badge tone="bad">{e.outcome === "denied" ? "geweigerd" : "mislukt"}</Badge>}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
