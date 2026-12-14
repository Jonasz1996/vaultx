// SSO > Overzicht (plugin sso-beheer): alle apps met de echte stand uit Authentik (methode,
// provider, groepen, werkt het), het account dat VaultX Invuller invult (ook voor apps zonder SSO,
// zoals NPM) en de noodlogin. Instellingen in Authentik pas je aan met een voorbeeld vooraf; aan de
// apps zelf verandert niets, hun lokale login blijft werken. Van kluisitems gaat enkel het id naar
// de server; namen ontsleutelt deze browser.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { useMe, usePluginOn } from "../api/hooks";
import type { Organization } from "../api/types";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader, Stat } from "../components/ui";
import { formatDate } from "../format";
import { useT } from "../i18n";
import { originKey } from "../vault/appCoverage";
import { analyze, knownLeaks, problemsOf } from "../vault/health";
import { ProblemBadges, useSavedLeaks } from "../vault/healthBadges";
import type { ItemView } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { slugsOf, useSsoCheck, type SsoCheck } from "./ssoCheck";
import { loadWebVault, SYNC_KEY } from "./VaultItems";
import {
  autofillOptions,
  lines,
  worstStatus,
  type IconPlan,
  type LiveApp,
  type SsoApp,
  type SsoBeheer,
} from "./ssoBeheerModel";

const KEY = ["sso-beheer"];

const STATUS = {
  ok: { tone: "good", label: "werkt" },
  let_op: { tone: "warn", label: "let op" },
  fout: { tone: "bad", label: "werkt niet" },
} as const;

/** Enkel pictogrammen van VaultX zelf tonen: de CSP (img-src 'self') laat andere adressen niet toe. */
function ownIcon(url: string | null | undefined): string | null {
  return url && url.startsWith(`${window.location.origin}/icons/`) ? url : null;
}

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
  if (row.authentik_apps.length) {
    return (
      <>
        {row.authentik_apps.map((l) => (
          <div key={l.slug}>
            {ownIcon(l.icon_url) && (
              <img src={ownIcon(l.icon_url)!} alt="" width={16} height={16} className="sso-app-icon" />
            )}
            {l.admin_url ? (
              <a href={l.admin_url} target="_blank" rel="noreferrer" className="mono">
                {l.slug}
              </a>
            ) : (
              <span className="mono">{l.slug}</span>
            )}{" "}
            <span className="small muted">{l.method_label}</span>
            {l.groups.length > 0 && <div className="small muted">groep: {l.groups.join(", ")}</div>}
            {!l.groups_known && <div className="small muted">groep: onbekend</div>}
          </div>
        ))}
      </>
    );
  }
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

function WorksCell({ row, check, onShow }: { row: SsoApp; check: SsoCheck; onShow: () => void }) {
  const t = useT();
  const slugs = row.authentik_apps.map((a) => a.slug);
  if (!slugs.length) return <span className="muted">—</span>;
  if (slugs.some((s) => check.pending.has(s))) return <span className="muted small">{t("sso.check.checking")}</span>;
  const results = check.results;
  const st = worstStatus(slugs, results);
  const failed = slugs.flatMap((s) => check.failed.get(s) ?? []);
  if (!st) {
    if (!failed.length) return <span className="muted">—</span>;
    // Webcheck 13/12: de reden tonen in plaats van eeuwig "controleren…".
    return (
      <button className="btn-link" onClick={onShow} title={[...new Set(failed)].join("\n")}>
        <Badge tone="neutral">{t("sso.check.failedShort")}</Badge>
      </button>
    );
  }
  const messages = slugs.flatMap((s) => results.get(s)?.checks ?? []).map((c) => c.message);
  return (
    <button className="btn-link" onClick={onShow} title={messages.join("\n")}>
      <Badge tone={STATUS[st].tone}>{STATUS[st].label}</Badge>
    </button>
  );
}

function ChecksDialog({ row, check, onClose }: { row: SsoApp; check: SsoCheck; onClose: () => void }) {
  const t = useT();
  return (
    <Modal title={`Werkt de SSO? ${row.name}`} open onClose={onClose}>
      {row.authentik_apps.map((a) => (
        <section key={a.slug}>
          <h3 className="mono">{a.slug}</h3>
          <ul className="checks">
            {(check.results.get(a.slug)?.checks ?? []).map((c, i) => (
              <li key={i} className={`check-${c.level === "fout" ? "block" : c.level === "let_op" ? "warn" : "ok"}`}>
                {c.message}
              </li>
            ))}
            {check.failed.has(a.slug) && (
              <li className="check-warn">
                {t("sso.check.failedShort")}: {check.failed.get(a.slug)}
              </li>
            )}
            {check.pending.has(a.slug) && <li className="muted">{t("sso.check.checking")}</li>}
          </ul>
        </section>
      ))}
      <p className="small muted">
        VaultX leest enkel: Authentik (discovery, metadata, outposts, groepen) en het adres van de app. Er verandert
        niets.
      </p>
    </Modal>
  );
}

function AuthentikEditor({ app, onApplied }: { app: LiveApp; onApplied: (slug: string) => void }) {
  const qc = useQueryClient();
  const [launch, setLaunch] = useState(app.launch_url ?? "");
  const [redirects, setRedirects] = useState(app.redirect_uris.join("\n"));
  const [external, setExternal] = useState(app.external_host ?? "");
  const [groups, setGroups] = useState(app.groups.join(", "));
  const [icon, setIcon] = useState(false);
  const [preview, setPreview] = useState<string[] | null>(null);
  const body = () => {
    const b: Record<string, unknown> = { launch_url: launch, groups: lines(groups) };
    if (app.method === "oidc") b.redirect_uris = lines(redirects);
    if (app.method === "forward_auth" && external.trim()) b.external_host = external;
    if (icon) b.icon = true;
    return b;
  };
  const url = `/api/v1/sso-beheer/authentik/${encodeURIComponent(app.slug)}`;
  const dry = useMutation({
    mutationFn: () => api.post<{ steps: string[] }>(`${url}/preview`, body()),
    onSuccess: (r) => setPreview(r.steps),
  });
  const apply = useMutation({
    mutationFn: () => api.put<{ steps: string[] }>(url, body()),
    onSuccess: () => {
      setPreview(null);
      void qc.invalidateQueries({ queryKey: KEY });
      onApplied(app.slug);
    },
  });
  const edit = () => setPreview(null);
  return (
    <section className="form">
      <h3>
        In Authentik: <span className="mono">{app.slug}</span> <span className="small muted">({app.method_label})</span>
      </h3>
      <label className="field">
        <span>Adres van de app (launch URL)</span>
        <input
          value={launch}
          onChange={(e) => {
            setLaunch(e.target.value);
            edit();
          }}
          placeholder="https://app.example.org"
        />
      </label>
      {app.method === "oidc" && (
        <label className="field">
          <span>Redirect URI's (één per regel)</span>
          <textarea
            rows={3}
            value={redirects}
            onChange={(e) => {
              setRedirects(e.target.value);
              edit();
            }}
          />
        </label>
      )}
      {app.method === "forward_auth" && (
        <label className="field">
          <span>External host</span>
          <input
            value={external}
            onChange={(e) => {
              setExternal(e.target.value);
              edit();
            }}
          />
        </label>
      )}
      <label className="field">
        <span>Groepen met toegang (komma's)</span>
        <input
          value={groups}
          onChange={(e) => {
            setGroups(e.target.value);
            edit();
          }}
        />
      </label>
      {app.has_icon === false && (
        <label className="check">
          <input
            type="checkbox"
            checked={icon}
            onChange={(e) => {
              setIcon(e.target.checked);
              edit();
            }}
          />
          Pictogram van VaultX zetten (de app heeft er nog geen in Authentik)
        </label>
      )}
      {app.client_id && (
        <p className="small muted">
          Client-id <span className="mono">{app.client_id}</span>
          {app.client_type ? ` (${app.client_type})` : ""}. Het client secret toont VaultX nooit.
        </p>
      )}
      <ErrorBox error={dry.error ?? apply.error} />
      {preview === null ? (
        <button type="button" className="btn" disabled={dry.isPending} onClick={() => dry.mutate()}>
          {dry.isPending ? "Bezig…" : "Voorbeeld"}
        </button>
      ) : preview.length === 0 ? (
        <p className="small">Niets te veranderen.</p>
      ) : (
        <div className="info-box">
          <p className="small">
            Dit past VaultX aan in Authentik (de app zelf en haar lokale login blijven zoals ze zijn):
          </p>
          <ul className="small">
            {preview.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
          <button type="button" className="btn btn-primary" disabled={apply.isPending} onClick={() => apply.mutate()}>
            {apply.isPending ? "Bezig…" : "Toepassen in Authentik"}
          </button>
        </div>
      )}
      {apply.isSuccess && <p className="small">Aangepast in Authentik.</p>}
    </section>
  );
}

/** Backlog 268: apps in Authentik zonder pictogram het pictogram geven dat VaultX van de app kent. */
function IconsDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const plan = useQuery({
    queryKey: ["sso-beheer", "pictogrammen"],
    queryFn: () => api.post<IconPlan>("/api/v1/sso-beheer/pictogrammen/preview"),
    gcTime: 0,
  });
  const apply = useMutation({
    mutationFn: () => api.put<IconPlan>("/api/v1/sso-beheer/pictogrammen", {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const apps = plan.data?.apps ?? [];
  const done = apply.data;
  return (
    <Modal title="Pictogrammen uit VaultX" open onClose={onClose}>
      <p className="small">
        Apps in Authentik zonder pictogram krijgen het pictogram dat VaultX van de app kent (hetzelfde als naast je
        kluisitems). Authentik toont het vanaf het adres van VaultX. Een pictogram dat al in Authentik staat, blijft
        staan.
      </p>
      {plan.isLoading && <Loading />}
      <ErrorBox error={plan.error ?? apply.error} />
      {done ? (
        <>
          <p className="small">
            {done.apps.length} {done.apps.length === 1 ? "app kreeg" : "apps kregen"} een pictogram in Authentik.
          </p>
          {done.errors.length > 0 && (
            <div className="warn-box small">
              Niet gelukt: <ul>{done.errors.map((e) => <li key={e}>{e}</li>)}</ul>
            </div>
          )}
        </>
      ) : (
        plan.data &&
        (apps.length === 0 ? (
          <p className="small muted">
            {plan.data.without_icon === 0
              ? "Elke app in Authentik heeft al een pictogram."
              : "VaultX kent geen pictogram voor de apps zonder pictogram (of VaultX heeft geen https-adres)."}
          </p>
        ) : (
          <>
            <ul className="plain-list small">
              {apps.map((a) => (
                <li key={a.slug}>
                  {ownIcon(a.icon_url) && (
                    <img src={a.icon_url} alt="" width={16} height={16} className="sso-app-icon" />
                  )}{" "}
                  {a.name} 
                  <span className="mono muted">{a.slug}</span>
                </li>
              ))}
            </ul>
            <button className="btn btn-primary" disabled={apply.isPending} onClick={() => apply.mutate()}>
              {apply.isPending ? "Bezig…" : `Zetten in Authentik (${apps.length})`}
            </button>
          </>
        ))
      )}
    </Modal>
  );
}

function AddToCatalog({ row, onDone }: { row: SsoApp; onDone: () => void }) {
  const qc = useQueryClient();
  const orgs = useQuery({
    queryKey: ["organizations"],
    queryFn: () => api.get<Organization[]>("/api/v1/organizations"),
  });
  const [org, setOrg] = useState("");
  const slug = row.authentik_apps[0]?.slug ?? null;
  const add = useMutation({
    mutationFn: async () => {
      const target = org || orgs.data?.[0]?.id;
      if (!target) throw new Error("Maak eerst een organisatie aan.");
      const url = row.url || (row.hosts[0] ? `https://${row.hosts[0]}` : null);
      const created = await api.post<{ id: string }>(`/api/v1/organizations/${target}/applications`, {
        name: row.name,
        url,
      });
      await api.put(`/api/v1/organizations/${target}/applications/${created.id}/sso-beheer`, { authentik_slug: slug });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: KEY });
      onDone();
    },
  });
  return (
    <section className="form">
      <h3>In VaultX</h3>
      <p className="small muted">
        Deze app staat enkel in Authentik. Zet ze in de catalogus om een autofill-account, noodlogin en migratie te
        kunnen instellen.
      </p>
      {(orgs.data?.length ?? 0) > 1 && (
        <label className="field">
          <span>Organisatie</span>
          <select value={org} onChange={(e) => setOrg(e.target.value)}>
            {orgs.data?.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <ErrorBox error={add.error} />
      <button type="button" className="btn" disabled={add.isPending} onClick={() => add.mutate()}>
        {add.isPending ? "Bezig…" : "In de catalogus zetten"}
      </button>
    </section>
  );
}

/** Zwak, hergebruikt of gelekt wachtwoord van een kluisitem (plugin Wachtwoordgezondheid, backlog 117). */
type Problems = (cipherId: string | null) => string[];

function AutofillCell({ row, names, problems }: { row: SsoApp; names: Map<string, ItemView> | null; problems: Problems }) {
  const a = row.autofill;
  if (!a.cipher_id) {
    return row.sso ? <span className="muted">—</span> : <Badge tone="warn">niet ingesteld</Badge>;
  }
  if (!a.present) return <Badge tone="bad">kluisitem weg</Badge>;
  const item = names?.get(a.cipher_id);
  if (!item) {
    return (
      <>
        <Badge tone="good">ingesteld</Badge>
        <ProblemBadges problems={problems(a.cipher_id)} />
      </>
    );
  }
  return (
    <>
      {item.name}
      <ProblemBadges problems={problems(a.cipher_id)} />
      {item.login.username && <div className="small muted mono">{item.login.username}</div>}
    </>
  );
}

function BreakglassCell({ row, problems }: { row: SsoApp; problems: Problems }) {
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
        {b.present && <ProblemBadges problems={problems(b.cipher_id)} />}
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

function EditDialog({
  row,
  items,
  admin,
  onClose,
  onApplied,
}: {
  row: SsoApp;
  items: ItemView[] | null;
  admin: boolean;
  onClose: () => void;
  onApplied: (slug: string) => void;
}) {
  return (
    <Modal title={`SSO: ${row.name}`} open onClose={onClose} wide>
      {admin && row.authentik_apps.map((a) => <AuthentikEditor key={a.slug} app={a} onApplied={onApplied} />)}
      {row.application_id ? (
        <VaultxSettings row={row} items={items} onClose={onClose} />
      ) : (
        <AddToCatalog row={row} onDone={onClose} />
      )}
    </Modal>
  );
}

function VaultxSettings({ row, items, onClose }: { row: SsoApp; items: ItemView[] | null; onClose: () => void }) {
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
    <>
      <h3>In VaultX</h3>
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
                  Of maak een nieuw break-glass account op <Link to="/sso/migratie">SSO-migratie</Link>. Bevestig daar
                  daarna dat je ermee binnenkomt.
                </p>
              </>
            ) : (
              <p className="small">
                Noodlogin: <span className="mono">{row.breakglass.username}</span> (wijzigen op{" "}
                <Link to="/sso/migratie">SSO-migratie</Link>).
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
    </>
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
  const me = useMe();
  const admin = Boolean(me.data?.is_admin);
  const t = useT();
  // Webcheck 13/12: in stukken van een tiental apps, met de uitkomst zodra ze binnenkomt.
  const allSlugs = useMemo(() => slugsOf(data.data?.items ?? []), [data.data]);
  const check = useSsoCheck(allSlugs, admin && Boolean(data.data?.authentik_live));
  const failedReasons = [...new Set(check.failed.values())];
  const [showStale, setShowStale] = useState(false);
  const [iconsOpen, setIconsOpen] = useState(false);
  const [editing, setEditing] = useState<SsoApp | null>(null);
  const [details, setDetails] = useState<SsoApp | null>(null);
  const d = data.data;
  const unregistered = (d?.detected_plugins ?? []).filter((x) => !x.registered);
  const names = vault.data ? new Map(vault.data.items.map((i) => [i.id, i])) : null;
  // Gelekt kent de server (enkel ids); zwak en hergebruikt enkel met een ontgrendelde kluis.
  const healthOn = usePluginOn("wachtwoordgezondheid");
  const savedLeaks = useSavedLeaks(healthOn);
  const vaultItems = vault.data?.items;
  const health = useMemo(() => (vaultItems ? analyze(vaultItems) : null), [vaultItems]);
  const leaked = useMemo(() => knownLeaks(null, savedLeaks.data, vaultItems), [savedLeaks.data, vaultItems]);
  const problems: Problems = (id) => (healthOn && id ? problemsOf(id, health, leaked) : []);
  const rows = (d?.items ?? []).filter((r) => showStale || !r.stale);

  return (
    <>
      <PageHeader
        title="SSO"
        subtitle="Alle apps met de echte stand uit Authentik: methode, groepen en of het werkt, plus het account dat VaultX Invuller invult en de noodlogin. Authentik doet de SSO; lokale login blijft altijd werken."
        actions={
          admin && d?.authentik_live ? (
            <>
              <button className="btn" onClick={() => setIconsOpen(true)}>
                Pictogrammen uit VaultX…
              </button>
              <button
                className="btn"
                disabled={check.running}
                onClick={() => {
                  // Eerst de stand uit Authentik vers lezen, dan opnieuw controleren.
                  void data.refetch().then(() => check.restart());
                }}
              >
                {check.running ? t("sso.check.running", { done: check.done, total: check.total }) : t("sso.check.again")}
              </button>
            </>
          ) : undefined
        }
      />
      {iconsOpen && <IconsDialog onClose={() => setIconsOpen(false)} />}
      {data.isLoading && <Loading />}
      <ErrorBox error={data.error} />
      {d && !d.authentik_live && (
        <div className="warn-box small">
          Authentik is niet gekoppeld (Instellingen &gt; Integraties) of de plugin Authentik staat uit: je ziet enkel
          wat VaultX zelf weet, niet de echte stand.
        </div>
      )}
      {d?.authentik_error && <div className="error-box">Authentik lezen lukte niet: {d.authentik_error}</div>}
      {(d?.authentik_warnings.length ?? 0) > 0 && (
        <div className="warn-box small">
          Niet alles uit Authentik was te lezen (rechten van het token van VaultX):
          <ul>
            {d?.authentik_warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {d?.authentik_counts && (
        <p className="small muted">
          Gelezen uit Authentik: {d.authentik_counts.applicaties} applicaties, {d.authentik_counts.providers} providers.
        </p>
      )}
      {check.error && <div className="error-box">{t("sso.check.error", { message: check.error })}</div>}
      {!check.error && !check.running && check.failed.size > 0 && (
        <div className="warn-box small">
          {t("sso.check.failedSummary", { count: check.failed.size, reason: failedReasons.join("; ") })}
        </div>
      )}
      {unregistered.length > 0 && (
        <div className="info-box small">
          In Authentik gevonden maar nog niet als toestel geregistreerd:{" "}
          {unregistered.map((x) => `${x.plugin_name} op ${x.host}`).join(", ")}.{" "}
          <Link to="/sso/plugins">Registreren op SSO-plugins</Link>
        </div>
      )}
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
                    <th scope="col">Werkt</th>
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
                    <tr key={r.application_id ?? `ak-${r.authentik.slug}`}>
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
                        {r.source === "authentik" && <div className="small muted">enkel in Authentik</div>}
                      </td>
                      <td>
                        <MethodCell row={r} />
                      </td>
                      <td>
                        <AuthentikCell row={r} />
                      </td>
                      <td>
                        <WorksCell row={r} check={check} onShow={() => setDetails(r)} />
                      </td>
                      <td>
                        <AutofillCell row={r} names={names} problems={problems} />
                      </td>
                      <td>
                        <BreakglassCell row={r} problems={problems} />
                      </td>
                      <td>
                        {r.sso_plugins.length === 0 ? (
                          <span className="muted">—</span>
                        ) : (
                          r.sso_plugins.map((t) => (
                            <div key={t.id}>
                              <Link to="/sso/plugins">{t.name}</Link>{" "}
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
          key={editing.application_id ?? editing.authentik.slug ?? editing.name}
          row={editing}
          admin={admin}
          items={key ? (vault.data?.items ?? null) : null}
          onClose={() => setEditing(null)}
          onApplied={(slug) => check.recheck([slug])}
        />
      )}
      {details && <ChecksDialog row={details} check={check} onClose={() => setDetails(null)} />}
    </>
  );
}
