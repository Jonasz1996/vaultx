// SSO-beheer (plugin sso-beheer): één overzicht van alle apps. Per app de SSO-methode, de
// Authentik-app, het account dat VaultX Invuller invult (ook voor apps zonder SSO, zoals NPM) en de
// noodlogin. Authentik doet de SSO zelf; hier verandert niets aan Authentik, NPM of de apps.
// Van kluisitems gaat enkel het id naar de server; namen ontsleutelt deze browser.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader, Stat } from "../components/ui";
import { formatDate } from "../format";
import { originKey } from "../vault/appCoverage";
import type { ItemView } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { loadWebVault, SYNC_KEY } from "./VaultItems";
import { autofillOptions, type SsoApp, type SsoBeheer } from "./ssoBeheerModel";

const KEY = ["sso-beheer"];

function base(row: SsoApp) {
  return `/api/v1/organizations/${row.organization_id}/applications/${row.application_id}`;
}

function MethodCell({ row }: { row: SsoApp }) {
  const m = row.method;
  return (
    <>
      <Badge tone={row.sso ? "good" : "neutral"} title={m.detail}>
        {m.label}
      </Badge>
      {m.upgrade_pending && (
        <div className="small muted" title="Forward-auth beschermt de proxy host, niet de login van de app zelf">
          doel: {m.target}
        </div>
      )}
      {m.double_login.length > 0 && (
        <div>
          <Badge tone="warn" title={m.double_login.join(", ")}>
            dubbele login
          </Badge>
        </div>
      )}
    </>
  );
}

function AuthentikCell({ row }: { row: SsoApp }) {
  const a = row.authentik;
  if (!a.slug) return <span className="muted">—</span>;
  const label = <span className="mono">{a.slug}</span>;
  return (
    <>
      {a.url ? (
        <a href={a.url} target="_blank" rel="noreferrer">
          {label}
        </a>
      ) : (
        label
      )}
      {a.source === "vaultx" && <div className="small muted">aangemaakt door VaultX</div>}
    </>
  );
}

function AutofillCell({ row, names }: { row: SsoApp; names: Map<string, ItemView> | null }) {
  const a = row.autofill;
  if (!a.cipher_id) {
    return row.sso ? <span className="muted">—</span> : <Badge tone="warn">niet ingesteld</Badge>;
  }
  if (!a.present) return <Badge tone="bad">kluisitem weg</Badge>;
  const item = names?.get(a.cipher_id);
  if (!item) return <Badge tone="good">ingesteld</Badge>;
  return (
    <>
      {item.name}
      {item.login.username && <div className="small muted mono">{item.login.username}</div>}
    </>
  );
}

function BreakglassCell({ row }: { row: SsoApp }) {
  const b = row.breakglass;
  if (!b.cipher_id) return row.sso ? <Badge tone="warn">ontbreekt</Badge> : <span className="muted">—</span>;
  return (
    <>
      <span className="mono">{b.username}</span>
      <div>
        {!b.present ? (
          <Badge tone="bad">kluisitem weg</Badge>
        ) : b.tested_at ? (
          <Badge tone="good" title={`Getest op ${formatDate(b.tested_at)}`}>
            getest
          </Badge>
        ) : (
          <Badge tone="warn">niet getest</Badge>
        )}
      </div>
    </>
  );
}

function ItemSelect({
  label,
  value,
  onChange,
  items,
  suggested,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  items: ItemView[];
  suggested: Set<string>;
}) {
  const first = items.filter((i) => suggested.has(i.id));
  const rest = items.filter((i) => !suggested.has(i.id));
  const opt = (i: ItemView) => (
    <option key={i.id} value={i.id}>
      {i.name}
      {i.login.username ? ` (${i.login.username})` : ""}
    </option>
  );
  return (
    <label className="field">
      <span>{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">— geen —</option>
        {first.length > 0 && <optgroup label="Past op het adres van de app">{first.map(opt)}</optgroup>}
        <optgroup label="Andere items">{rest.map(opt)}</optgroup>
      </select>
    </label>
  );
}

function EditDialog({ row, items, onClose }: { row: SsoApp; items: ItemView[] | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [slug, setSlug] = useState(row.authentik.source === "handmatig" ? (row.authentik.slug ?? "") : "");
  const [notes, setNotes] = useState(row.notes ?? "");
  const [autofill, setAutofill] = useState(row.autofill.cipher_id ?? "");
  const [breakglass, setBreakglass] = useState("");
  const { personal, suggested } = autofillOptions(
    items ?? [],
    row.hosts.map((h) => originKey(h)),
  );

  const save = useMutation({
    mutationFn: async () => {
      await api.put(base(row) + "/sso-beheer", { authentik_slug: slug.trim() || null, notes: notes.trim() || null });
      if (items && autofill !== (row.autofill.cipher_id ?? "")) {
        await api.put(base(row) + "/sso-beheer/autofill", { cipher_id: autofill || null });
      }
      if (items && breakglass) {
        const item = personal.find((i) => i.id === breakglass);
        await api.post(base(row) + "/sso-migration/breakglass", {
          username: item?.login.username || item?.name || "",
          cipher_id: breakglass,
        });
      }
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: KEY });
      onClose();
    },
  });

  return (
    <Modal title={`SSO-beheer: ${row.name}`} open onClose={onClose}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <label className="field">
          <span>Authentik-app (slug)</span>
          <input
            value={slug}
            placeholder={row.authentik.vaultx_slug ?? "bv. proxmoxve"}
            onChange={(e) => setSlug(e.target.value)}
            autoComplete="off"
          />
        </label>
        <p className="small muted">
          De slug van de applicatie in Authentik. Leeg = die van VaultX zelf
          {row.authentik.vaultx_slug ? ` (${row.authentik.vaultx_slug})` : " (geen)"}.
        </p>
        {items === null ? (
          <div className="warn-box small">
            Je kluis is vergrendeld in dit tabblad. <Link to="/vault">Ontgrendel ze op Mijn kluis</Link> om het
            autofill-account of de noodlogin te kiezen.
          </div>
        ) : (
          <>
            <ItemSelect
              label="Autofill-account (VaultX Invuller vult dit item in op deze app)"
              value={autofill}
              onChange={setAutofill}
              items={personal}
              suggested={suggested}
            />
            <p className="small muted">
              Vooral voor apps zonder SSO, zoals NPM. Aan de app verandert niets; de Invuller vult het item in, ook als
              het adres van het item niet exact past. Deze keuze wint van een keuze in de extensie.
            </p>
            {!row.breakglass.cipher_id || !row.breakglass.present ? (
              <>
                <ItemSelect
                  label="Noodlogin: bestaand kluisitem met het lokale account"
                  value={breakglass}
                  onChange={setBreakglass}
                  items={personal}
                  suggested={suggested}
                />
                <p className="small muted">
                  Of maak een nieuw break-glass account op <Link to="/sso">SSO-migratie</Link>. Bevestig daar daarna dat
                  je ermee binnenkomt.
                </p>
              </>
            ) : (
              <p className="small">
                Noodlogin: <span className="mono">{row.breakglass.username}</span> (wijzigen op{" "}
                <Link to="/sso">SSO-migratie</Link>).
              </p>
            )}
          </>
        )}
        <label className="field">
          <span>Notitie</span>
          <textarea value={notes} rows={2} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <ErrorBox error={save.error} />
        <div className="row">
          <button className="btn btn-primary" type="submit" disabled={save.isPending}>
            {save.isPending ? "Bezig…" : "Opslaan"}
          </button>
          <button className="btn" type="button" onClick={onClose}>
            Annuleren
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function SsoBeheerPage() {
  const data = useQuery({ queryKey: KEY, queryFn: () => api.get<SsoBeheer>("/api/v1/sso-beheer") });
  const { key, request } = useWebVault();
  const vault = useQuery({
    queryKey: SYNC_KEY,
    queryFn: () => loadWebVault(request, key!),
    enabled: Boolean(key),
    staleTime: 30_000,
  });
  const [showStale, setShowStale] = useState(false);
  const [editing, setEditing] = useState<SsoApp | null>(null);
  const d = data.data;
  const names = vault.data ? new Map(vault.data.items.map((i) => [i.id, i])) : null;
  const rows = (d?.items ?? []).filter((r) => showStale || !r.stale);

  return (
    <>
      <PageHeader
        title="SSO-beheer"
        subtitle="Per app: hoe ze aanmeldt, de Authentik-app, het account dat VaultX Invuller invult en de noodlogin. Authentik doet de SSO; lokale login blijft altijd werken."
      />
      {data.isLoading && <Loading />}
      <ErrorBox error={data.error} />
      {d && (
        <Card>
          <div className="stats">
            <Stat label="via Authentik" value={d.counts.sso} />
            <Stat label="lokale login" value={d.counts.lokaal} />
            <Stat label="met autofill-account" value={d.counts.autofill} />
            <Stat
              label="zonder SSO en zonder autofill"
              value={d.counts.zonder_autofill}
              hint="Kies een kluisitem zodat de Invuller er invult"
            />
            <Stat label="SSO zonder noodlogin" value={d.counts.zonder_noodlogin} />
          </div>
          {!key && (
            <p className="muted small">
              VaultX bewaart enkel het id van een kluisitem. <Link to="/vault">Open de webkluis</Link> om de namen te
              zien en accounts te kiezen.
            </p>
          )}
          <label className="row small">
            <input type="checkbox" checked={showStale} onChange={(e) => setShowStale(e.target.checked)} />
            Verouderde apps tonen (niet meer in NPM)
          </label>
          {rows.length === 0 ? (
            <Empty>Nog geen apps in de catalogus.</Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">App</th>
                    <th scope="col">SSO-methode</th>
                    <th scope="col">Authentik-app</th>
                    <th scope="col">Autofill-account</th>
                    <th scope="col">Noodlogin</th>
                    <th scope="col">SSO-plugin</th>
                    <th scope="col">
                      <span className="sr-only">Acties</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.application_id}>
                      <td>
                        <strong>{r.name}</strong>
                        {r.stale && (
                          <>
                            {" "}
                            <Badge tone="warn">verouderd</Badge>
                          </>
                        )}
                        <div className="small muted">
                          {r.kind_label ? `${r.kind_label} · ` : ""}
                          {r.hosts.join(", ") || r.url}
                        </div>
                        {r.cluster.length > 0 && <div className="small muted">ook: {r.cluster.join(", ")}</div>}
                        {r.notes && <div className="small">{r.notes}</div>}
                      </td>
                      <td>
                        <MethodCell row={r} />
                      </td>
                      <td>
                        <AuthentikCell row={r} />
                      </td>
                      <td>
                        <AutofillCell row={r} names={names} />
                      </td>
                      <td>
                        <BreakglassCell row={r} />
                      </td>
                      <td>
                        {r.sso_plugins.length === 0 ? (
                          <span className="muted">—</span>
                        ) : (
                          r.sso_plugins.map((t) => (
                            <div key={t.id}>
                              <Link to="/sso-plugins">{t.name}</Link>{" "}
                              <Badge tone={t.status === "geinstalleerd" ? "good" : "warn"}>{t.status}</Badge>
                            </div>
                          ))
                        )}
                      </td>
                      <td>
                        <button
                          className="btn btn-ghost small"
                          onClick={() => setEditing(r)}
                          aria-label={`${r.name} instellen`}
                        >
                          Instellen
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
      {editing && (
        <EditDialog
          key={editing.application_id}
          row={editing}
          items={key ? (vault.data?.items ?? null) : null}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  );
}
