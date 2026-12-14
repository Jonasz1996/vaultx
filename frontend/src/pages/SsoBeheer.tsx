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
  checkText,
  lines,
  methodName,
  methodText,
  orElse,
  worstStatus,
  type IconPlan,
  type LiveApp,
  type SsoApp,
  type SsoBeheer,
} from "./ssoBeheerModel";

const KEY = ["sso-beheer"];

const TONE = { ok: "good", let_op: "warn", fout: "bad" } as const;

/** Enkel pictogrammen van VaultX zelf tonen: de CSP (img-src 'self') laat andere adressen niet toe. */
function ownIcon(url: string | null | undefined): string | null {
  return url && url.startsWith(`${window.location.origin}/icons/`) ? url : null;
}

function base(row: SsoApp) {
  return `/api/v1/organizations/${row.organization_id}/applications/${row.application_id}`;
}

function MethodCell({ row }: { row: SsoApp }) {
  const t = useT();
  const m = row.method;
  return (
    <>
      <Badge tone={row.sso ? "good" : "neutral"} title={m.detail}>
        {methodText(t, m.label)}
      </Badge>
      {m.upgrade_pending && (
        <div className="small muted" title={t("sso.method.targetTitle")}>
          {t("sso.method.target", { target: methodName(t, m.target) })}
        </div>
      )}
      {m.double_login.length > 0 && (
        <div>
          <Badge tone="warn" title={m.double_login.join(", ")}>
            {t("sso.method.doubleLogin")}
          </Badge>
        </div>
      )}
    </>
  );
}

function AuthentikCell({ row }: { row: SsoApp }) {
  const t = useT();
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
            <span className="small muted">{methodText(t, l.method_label)}</span>
            {l.groups.length > 0 && (
              <div className="small muted">{t("sso.app.groups", { groups: l.groups.join(", ") })}</div>
            )}
            {!l.groups_known && <div className="small muted">{t("sso.app.groupsUnknown")}</div>}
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
      {a.source === "vaultx" && <div className="small muted">{t("sso.app.byVaultx")}</div>}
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
  const messages = slugs.flatMap((s) => results.get(s)?.checks ?? []).map((c) => checkText(t, c));
  return (
    <button className="btn-link" onClick={onShow} title={messages.join("\n")}>
      <Badge tone={TONE[st]}>{t(`sso.status.${st}`)}</Badge>
    </button>
  );
}

function ChecksDialog({ row, check, onClose }: { row: SsoApp; check: SsoCheck; onClose: () => void }) {
  const t = useT();
  return (
    <Modal title={t("sso.checks.title", { name: row.name })} open onClose={onClose}>
      {row.authentik_apps.map((a) => (
        <section key={a.slug}>
          <h3 className="mono">{a.slug}</h3>
          <ul className="checks">
            {(check.results.get(a.slug)?.checks ?? []).map((c, i) => (
              <li key={i} className={`check-${c.level === "fout" ? "block" : c.level === "let_op" ? "warn" : "ok"}`}>
                {checkText(t, c)}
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
      <p className="small muted">{t("sso.checks.footer")}</p>
    </Modal>
  );
}

function AuthentikEditor({ app, onApplied }: { app: LiveApp; onApplied: (slug: string) => void }) {
  const t = useT();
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
        {t("sso.edit.inAuthentik")} <span className="mono">{app.slug}</span>{" "}
        <span className="small muted">({methodText(t, app.method_label)})</span>
      </h3>
      <label className="field">
        <span>{t("sso.edit.launch")}</span>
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
          <span>{t("sso.edit.redirects")}</span>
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
          <span>{t("sso.edit.external")}</span>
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
        <span>{t("sso.edit.groups")}</span>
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
          {t("sso.edit.icon")}
        </label>
      )}
      {app.client_id && (
        <p className="small muted">
          {t("sso.edit.clientId")} <span className="mono">{app.client_id}</span>
          {app.client_type ? ` (${app.client_type})` : ""}. {t("sso.edit.noSecret")}
        </p>
      )}
      <ErrorBox error={dry.error ?? apply.error} />
      {preview === null ? (
        <button type="button" className="btn" disabled={dry.isPending} onClick={() => dry.mutate()}>
          {dry.isPending ? t("common.busy") : t("sso.edit.preview")}
        </button>
      ) : preview.length === 0 ? (
        <p className="small">{t("sso.edit.nothing")}</p>
      ) : (
        <div className="info-box">
          <p className="small">{t("sso.edit.willChange")}</p>
          <ul className="small">
            {preview.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
          <button type="button" className="btn btn-primary" disabled={apply.isPending} onClick={() => apply.mutate()}>
            {apply.isPending ? t("common.busy") : t("sso.edit.apply")}
          </button>
        </div>
      )}
      {apply.isSuccess && <p className="small">{t("sso.edit.applied")}</p>}
    </section>
  );
}

/** Backlog 268: apps in Authentik zonder pictogram het pictogram geven dat VaultX van de app kent. */
function IconsDialog({ onClose }: { onClose: () => void }) {
  const t = useT();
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
    <Modal title={t("sso.icons.title")} open onClose={onClose}>
      <p className="small">{t("sso.icons.intro")}</p>
      {plan.isLoading && <Loading />}
      <ErrorBox error={plan.error ?? apply.error} />
      {done ? (
        <>
          <p className="small">{t("sso.icons.done", { count: done.apps.length })}</p>
          {done.errors.length > 0 && (
            <div className="warn-box small">
              {t("sso.icons.failed")} <ul>{done.errors.map((e) => <li key={e}>{e}</li>)}</ul>
            </div>
          )}
        </>
      ) : (
        plan.data &&
        (apps.length === 0 ? (
          <p className="small muted">
            {plan.data.without_icon === 0 ? t("sso.icons.allHave") : t("sso.icons.noneKnown")}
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
              {apply.isPending ? t("common.busy") : t("sso.icons.apply", { count: apps.length })}
            </button>
          </>
        ))
      )}
    </Modal>
  );
}

function AddToCatalog({ row, onDone }: { row: SsoApp; onDone: () => void }) {
  const t = useT();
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
      if (!target) throw new Error(t("sso.catalog.noOrg"));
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
      <h3>{t("sso.inVaultx")}</h3>
      <p className="small muted">{t("sso.catalog.intro")}</p>
      {(orgs.data?.length ?? 0) > 1 && (
        <label className="field">
          <span>{t("sso.catalog.organization")}</span>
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
        {add.isPending ? t("common.busy") : t("sso.catalog.add")}
      </button>
    </section>
  );
}

/** Zwak, hergebruikt of gelekt wachtwoord van een kluisitem (plugin Wachtwoordgezondheid, backlog 117). */
type Problems = (cipherId: string | null) => string[];

function AutofillCell({ row, names, problems }: { row: SsoApp; names: Map<string, ItemView> | null; problems: Problems }) {
  const t = useT();
  const a = row.autofill;
  if (!a.cipher_id) {
    return row.sso ? <span className="muted">—</span> : <Badge tone="warn">{t("sso.autofill.notSet")}</Badge>;
  }
  if (!a.present) return <Badge tone="bad">{t("sso.itemGone")}</Badge>;
  const item = names?.get(a.cipher_id);
  if (!item) {
    return (
      <>
        <Badge tone="good">{t("sso.autofill.set")}</Badge>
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
  const t = useT();
  const b = row.breakglass;
  if (!b.cipher_id) return row.sso ? <Badge tone="warn">{t("sso.breakglass.missing")}</Badge> : <span className="muted">—</span>;
  return (
    <>
      <span className="mono">{b.username}</span>
      <div>
        {!b.present ? (
          <Badge tone="bad">{t("sso.itemGone")}</Badge>
        ) : b.tested_at ? (
          <Badge tone="good" title={t("sso.breakglass.testedOn", { date: formatDate(b.tested_at) })}>
            {t("sso.breakglass.tested")}
          </Badge>
        ) : (
          <Badge tone="warn">{t("sso.breakglass.untested")}</Badge>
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
  const t = useT();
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
        <option value="">{t("sso.select.none")}</option>
        {first.length > 0 && <optgroup label={t("sso.select.matching")}>{first.map(opt)}</optgroup>}
        <optgroup label={t("sso.select.other")}>{rest.map(opt)}</optgroup>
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
  const t = useT();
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
      <h3>{t("sso.inVaultx")}</h3>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <label className="field">
          <span>{t("sso.settings.slug")}</span>
          <input
            value={slug}
            placeholder={row.authentik.vaultx_slug ?? t("sso.settings.slugPlaceholder")}
            onChange={(e) => setSlug(e.target.value)}
            autoComplete="off"
          />
        </label>
        <p className="small muted">
          {t("sso.settings.slugHelp", { slug: row.authentik.vaultx_slug ?? t("sso.settings.none") })}
        </p>
        {items === null ? (
          <div className="warn-box small">
            {t("sso.settings.locked.before")} <Link to="/vault">{t("sso.settings.locked.link")}</Link>{" "}
            {t("sso.settings.locked.after")}
          </div>
        ) : (
          <>
            <ItemSelect
              label={t("sso.settings.autofill")}
              value={autofill}
              onChange={setAutofill}
              items={personal}
              suggested={suggested}
            />
            <p className="small muted">{t("sso.settings.autofillHelp")}</p>
            {!row.breakglass.cipher_id || !row.breakglass.present ? (
              <>
                <ItemSelect
                  label={t("sso.settings.breakglass")}
                  value={breakglass}
                  onChange={setBreakglass}
                  items={personal}
                  suggested={suggested}
                />
                <p className="small muted">
                  {t("sso.settings.breakglassNew.before")}{" "}
                  <Link to="/sso/migratie">{t("sso.settings.breakglassNew.link")}</Link>
                  {t("sso.settings.breakglassNew.after")}
                </p>
              </>
            ) : (
              <p className="small">
                {t("sso.settings.breakglassSet")} <span className="mono">{row.breakglass.username}</span> (
                {t("sso.settings.changeOn")} <Link to="/sso/migratie">{t("sso.settings.breakglassNew.link")}</Link>).
              </p>
            )}
          </>
        )}
        <label className="field">
          <span>{t("sso.settings.notes")}</span>
          <textarea value={notes} rows={2} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <ErrorBox error={save.error} />
        <div className="row">
          <button className="btn btn-primary" type="submit" disabled={save.isPending}>
            {save.isPending ? t("common.busy") : t("common.save")}
          </button>
          <button className="btn" type="button" onClick={onClose}>
            {t("common.cancel")}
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
        title={t("sso.title")}
        subtitle={t("sso.subtitle")}
        actions={
          admin && d?.authentik_live ? (
            <>
              <button className="btn" onClick={() => setIconsOpen(true)}>
                {t("sso.iconsButton")}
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
        <div className="warn-box small">{t("sso.notLive")}</div>
      )}
      {d?.authentik_error && <div className="error-box">{t("sso.readError", { error: d.authentik_error })}</div>}
      {(d?.authentik_warnings.length ?? 0) > 0 && (
        <div className="warn-box small">
          {t("sso.partial")}
          <ul>
            {d?.authentik_warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {d?.authentik_counts && (
        <p className="small muted">
          {t("sso.counts", { apps: d.authentik_counts.applicaties, providers: d.authentik_counts.providers })}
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
          {t("sso.unregistered", {
            list: unregistered.map((x) => t("sso.pluginOnHost", { plugin: x.plugin_name, host: x.host })).join(", "),
          })}{" "}
          <Link to="/sso/plugins">{t("sso.registerLink")}</Link>
        </div>
      )}
      {d && (
        <Card>
          <div className="stats">
            <Stat label={t("sso.stats.sso")} value={d.counts.sso} />
            <Stat label={t("sso.stats.local")} value={d.counts.lokaal} />
            <Stat label={t("sso.stats.autofill")} value={d.counts.autofill} />
            <Stat
              label={t("sso.stats.noAutofill")}
              value={d.counts.zonder_autofill}
              hint={t("sso.stats.noAutofillHint")}
            />
            <Stat label={t("sso.stats.noBreakglass")} value={d.counts.zonder_noodlogin} />
          </div>
          {!key && (
            <p className="muted small">
              {t("sso.openVault.before")} <Link to="/vault">{t("sso.openVault.link")}</Link> {t("sso.openVault.after")}
            </p>
          )}
          <label className="row small">
            <input type="checkbox" checked={showStale} onChange={(e) => setShowStale(e.target.checked)} />
            {t("sso.showStale")}
          </label>
          {rows.length === 0 ? (
            <Empty>{t("sso.empty")}</Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">{t("sso.columns.app")}</th>
                    <th scope="col">{t("sso.columns.method")}</th>
                    <th scope="col">{t("sso.columns.authentik")}</th>
                    <th scope="col">{t("sso.columns.works")}</th>
                    <th scope="col">{t("sso.columns.autofill")}</th>
                    <th scope="col">{t("sso.columns.breakglass")}</th>
                    <th scope="col">{t("sso.columns.plugin")}</th>
                    <th scope="col">
                      <span className="sr-only">{t("sso.columns.actions")}</span>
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
                            <Badge tone="warn">{t("sso.stale")}</Badge>
                          </>
                        )}
                        <div className="small muted">
                          {r.kind_label ? `${r.kind_label} · ` : ""}
                          {r.hosts.join(", ") || r.url}
                        </div>
                        {r.cluster.length > 0 && (
                          <div className="small muted">{t("sso.also", { list: r.cluster.join(", ") })}</div>
                        )}
                        {r.notes && <div className="small">{r.notes}</div>}
                        {r.source === "authentik" && <div className="small muted">{t("sso.onlyAuthentik")}</div>}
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
                          r.sso_plugins.map((target) => (
                            <div key={target.id}>
                              <Link to="/sso/plugins">{target.name}</Link>{" "}
                              <Badge tone={target.status === "geinstalleerd" ? "good" : "warn"}>
                                {orElse(t, `sso.pluginStatus.${target.status}`, target.status)}
                              </Badge>
                            </div>
                          ))
                        )}
                      </td>
                      <td>
                        <button
                          className="btn btn-ghost small nowrap"
                          onClick={() => setEditing(r)}
                          aria-label={t("sso.setupLabel", { name: r.name })}
                        >
                          {t("sso.setup")}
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
