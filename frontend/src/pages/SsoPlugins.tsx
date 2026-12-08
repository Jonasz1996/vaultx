// SSO-plugins: eigen SSO-scripts per app (bv. de Authentik-knop voor OPNsense) bijhouden en via SSH
// uitrollen. Het SSH-wachtwoord of de private key geef je per uitrol in; ze gaan enkel mee met die ene aanvraag.
// Een externe plugin (bv. Home Assistant: ClusterForge zet de integratie in /config) rolt VaultX niet uit:
// enkel registreren, de Authentik-instellingen tonen en dagelijks controleren.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import { usePluginOn } from "../api/hooks";
import type { DetectedPlugin, SsoBeheer } from "./ssoBeheerModel";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { formatDate } from "../format";

interface PluginDef {
  key: string;
  name: string;
  description: string;
  version: string;
  source: string;
  platform: string;
  deploy: "ssh" | "extern";
  deploy_note: string | null;
  domain_only: boolean;
  defaults: { client_id: string; required_group: string };
  // SHA-256 van SHA256SUMS: dezelfde hash als in de audit en op het toestel (null = uitrol buiten VaultX).
  bundle_sha256: string | null;
  // Bestanden die afwijken van de pinnen in plugin.json; niet leeg = VaultX rolt niets uit.
  integrity: string[];
}

interface AuthentikHint {
  client_type: string;
  grant_types: string[];
  scopes: string[];
  redirect_uri: string;
  slug: string | null;
  group: string | null;
  sub_mode: string | null;
  redirect_matching: string | null;
}

interface Target {
  id: string;
  plugin_key: string;
  name: string;
  host: string;
  ssh_port: number;
  ssh_user: string;
  web_url: string;
  application_id: string | null;
  host_key_fingerprint: string | null;
  settings: {
    client_id?: string;
    user_map?: Record<string, string>;
    required_group?: string;
    issuer?: string;
    resolve?: string[];
  };
  installed_version: string | null;
  installed_sha256: string | null;
  // Backlog 124: geplaatste bestanden die niet meer kloppen met de bundel (null = nog niet nagekeken).
  device_changes: DeviceChange[] | null;
  device_checked_at: string | null;
  available_version: string | null;
  available_sha256: string | null;
  status: "nieuw" | "geinstalleerd" | "verouderd" | "fout" | "verwijderd";
  last_action_at: string | null;
  last_checked_at: string | null;
  last_error: string | null;
  last_log: string | null;
  authentik: AuthentikHint | null;
}

interface DeviceChange {
  path: string;
  state: "gewijzigd" | "ontbreekt";
}

type SshAction = "install" | "uninstall" | "inspect";

interface Overview {
  plugins: PluginDef[];
  targets: Target[];
}

const STATUS: Record<Target["status"], { label: string; tone: "neutral" | "good" | "warn" | "bad" }> = {
  nieuw: { label: "nog niet uitgerold", tone: "neutral" },
  geinstalleerd: { label: "geïnstalleerd", tone: "good" },
  verouderd: { label: "verouderd", tone: "warn" },
  fout: { label: "fout", tone: "bad" },
  verwijderd: { label: "verwijderd", tone: "neutral" },
};

const KEY = ["sso-plugins"];

export function SsoPluginsPage() {
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<Overview>("/api/v1/sso-plugins") });
  const [rollout, setRollout] = useState<{ target: Target; action: SshAction } | null>(null);
  const [edit, setEdit] = useState<Target | "new" | null>(null);
  const [preset, setPreset] = useState<DetectedPlugin | null>(null);
  const [log, setLog] = useState<Target | null>(null);
  // SSO-plugins die volgens Authentik al op een toestel staan (redirect URI van de plugin).
  const overviewOn = usePluginOn("sso-beheer");
  const live = useQuery({
    queryKey: ["sso-beheer"],
    queryFn: () => api.get<SsoBeheer>("/api/v1/sso-beheer"),
    enabled: overviewOn,
  });
  const detected = (live.data?.detected_plugins ?? []).filter((x) => !x.registered);
  if (q.isLoading) return <Loading />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const { plugins, targets } = q.data;
  return (
    <>
      <PageHeader
        title="SSO-plugins"
        subtitle="Eigen SSO-scripts per app bijhouden en via SSH uitrollen, of enkel controleren als ClusterForge ze uitrolt. Het SSH-wachtwoord of de private key geef je per uitrol in en wordt nooit bewaard. De gewone login van het toestel blijft altijd werken."
        actions={
          <button className="btn btn-primary" onClick={() => setEdit("new")}>
            Toestel toevoegen
          </button>
        }
      />
      <Card title="Register">
        <ul className="plugin-list">
          {plugins.map((p) => (
            <li key={p.key} className="plugin-row">
              <div className="row">
                <strong>{p.name}</strong>
                <Badge tone="info">versie {p.version}</Badge>
                <span className="muted small">{p.platform}</span>
              </div>
              <p className="muted small">{p.description}</p>
              {p.deploy === "extern" ? (
                <p className="muted small">
                  Bron: {p.source} · Uitrol buiten VaultX: {p.deploy_note}
                </p>
              ) : (
                <p className="muted small">
                  Bron: {p.source} ·{" "}
                  <a href={`/api/v1/sso-plugins/${encodeURIComponent(p.key)}/bundle`} download>
                    Bundel downloaden (tar.gz)
                  </a>
                  {p.bundle_sha256 && (
                    <>
                      {" "}
                      · bundel <Sha value={p.bundle_sha256} />
                    </>
                  )}
                </p>
              )}
              {p.integrity.length > 0 && (
                <p className="small save-error" role="alert">
                  De bestanden kloppen niet met plugin.json ({p.integrity.join("; ")}). VaultX rolt deze bundel niet uit.
                </p>
              )}
            </li>
          ))}
        </ul>
      </Card>
      {detected.length > 0 && (
        <Card title="Gevonden in Authentik">
          <p className="muted small">
            Deze toestellen hebben de plugin al (Authentik kent hun redirect URI), maar staan nog niet in de lijst.
            Registreren installeert niets: VaultX controleert enkel de loginpagina en de SSO-knop.
          </p>
          <ul>
            {detected.map((x) => (
              <li key={`${x.plugin_key}-${x.host}`} className="row wrap">
                <span>
                  {x.plugin_name} op <strong>{x.host}</strong>{" "}
                  <span className="muted small">
                    (Authentik-app <span className="mono">{x.slug}</span>)
                  </span>
                </span>
                <button
                  className="btn btn-ghost small"
                  onClick={() => {
                    setPreset(x);
                    setEdit("new");
                  }}
                >
                  Registreren
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card title="Toestellen">
        {targets.length === 0 ? (
          <Empty>Nog geen toestellen. Voeg je firewall toe met “Toestel toevoegen”.</Empty>
        ) : (
          <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Toestel</th>
                <th>Plugin</th>
                <th>Status</th>
                <th>Versie</th>
                <th>Laatst</th>
                <th><span className="sr-only">Acties</span></th>
              </tr>
            </thead>
            <tbody>
              {targets.map((t) => (
                <TargetRow
                  key={t.id}
                  t={t}
                  plugin={plugins.find((p) => p.key === t.plugin_key)}
                  onRollout={(action) => setRollout({ target: t, action })}
                  onEdit={() => setEdit(t)}
                  onLog={() => setLog(t)}
                />
              ))}
            </tbody>
          </table>
          </div>
        )}
      </Card>
      {edit && (
        <TargetForm
          plugins={plugins}
          target={edit === "new" ? null : edit}
          preset={edit === "new" ? preset : null}
          onClose={() => {
            setEdit(null);
            setPreset(null);
          }}
        />
      )}
      {rollout && <RolloutDialog {...rollout} onClose={() => setRollout(null)} />}
      <Modal title={`Logboek: ${log?.name ?? ""}`} open={log !== null} onClose={() => setLog(null)} wide>
        <pre className="sso-log" tabIndex={0}>{log?.last_log || "Nog niets uitgerold."}</pre>
      </Modal>
    </>
  );
}

function TargetRow({
  t,
  plugin,
  onRollout,
  onEdit,
  onLog,
}: {
  t: Target;
  plugin: PluginDef | undefined;
  onRollout: (a: SshAction) => void;
  onEdit: () => void;
  onLog: () => void;
}) {
  const qc = useQueryClient();
  const check = useMutation({
    mutationFn: () => api.post(`/api/v1/sso-plugins/targets/${t.id}/check`),
    onSettled: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/api/v1/sso-plugins/targets/${t.id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const s = STATUS[t.status] ?? STATUS.nieuw;
  const installed = t.status === "geinstalleerd" || t.status === "verouderd";
  const extern = plugin?.deploy === "extern";
  const a = t.authentik;
  return (
    <tr>
      <td>
        <strong>{t.name}</strong>
        <div className="muted small">{extern ? t.web_url : `${t.ssh_user}@${t.host}:${t.ssh_port} · ${t.web_url}`}</div>
        {extern && a && (
          <div className="muted small">
            Authentik: {a.client_type}, {a.grant_types.join(", ")}
            {a.sub_mode === "hashed_user_id" ? ", subject = gehashte gebruikers-id" : a.sub_mode ? `, subject ${a.sub_mode}` : ""}, redirect URI
            {a.redirect_matching === "strict" ? " (strikt)" : ""} <code>{a.redirect_uri}</code>
            {a.slug ? (
              <>
                , app <code>{a.slug}</code>
              </>
            ) : null}
            {a.group ? (
              <>
                , groep <code>{a.group}</code>
              </>
            ) : null}
          </div>
        )}
      </td>
      <td className="small">
        {plugin?.name ?? t.plugin_key}
        {extern && <div className="muted">uitrol buiten VaultX</div>}
      </td>
      <td>
        <Badge tone={s.tone}>{s.label}</Badge>
        {t.last_error && <div className="small save-error">{t.last_error}</div>}
        {!extern && <DeviceChanges t={t} />}
      </td>
      <td className="small">
        {t.installed_version ?? "—"}
        {t.status === "verouderd" && <span className="muted"> → {t.available_version}</span>}
        {!extern && installed && (
          <div className="muted">
            {t.installed_sha256 ? (
              <>
                bundel <Sha value={t.installed_sha256} />
                {t.available_sha256 && t.available_sha256 !== t.installed_sha256 && (
                  <>
                    {" "}
                    → <Sha value={t.available_sha256} />
                  </>
                )}
              </>
            ) : (
              "bundel onbekend"
            )}
          </div>
        )}
      </td>
      <td className="small muted">{formatDate(t.last_checked_at ?? t.last_action_at)}</td>
      <td>
        <div className="row wrap">
          {!extern && (
            <button className="btn btn-primary" onClick={() => onRollout("install")}>
              {t.status === "verouderd" ? "Bijwerken…" : installed ? "Opnieuw uitrollen…" : "Uitrollen…"}
            </button>
          )}
          <button className="btn" onClick={() => check.mutate()} disabled={check.isPending}>
            {check.isPending ? "Controleren…" : "Controleren"}
          </button>
          {!extern && t.status !== "nieuw" && (
            <button className="btn btn-ghost" onClick={() => onRollout("inspect")}>
              Nakijken op het toestel…
            </button>
          )}
          <button className="btn btn-ghost" onClick={onEdit}>
            Instellingen
          </button>
          <button className="btn btn-ghost" onClick={onLog}>
            Logboek
          </button>
          {installed && !extern ? (
            <button className="btn btn-ghost" onClick={() => onRollout("uninstall")}>
              Van toestel halen…
            </button>
          ) : (
            <button
              className="btn btn-ghost"
              onClick={() => {
                if (window.confirm(`${t.name} uit de lijst halen? Op het toestel verandert niets.`)) remove.mutate();
              }}
            >
              Uit de lijst
            </button>
          )}
        </div>
        {(check.error || remove.error) && <ErrorBox error={check.error ?? remove.error} />}
      </td>
    </tr>
  );
}

/** Wat het toestel bij het laatste contact (Nakijken via SSH, een uitrol of het rapport van
 * deploy/sso-plugin-install.sh) zei over de bestanden van de plugin. */
function DeviceChanges({ t }: { t: Pick<Target, "device_changes" | "device_checked_at"> }) {
  if (!t.device_changes) return null;
  if (t.device_changes.length === 0) {
    return <div className="muted small">bestanden ongewijzigd ({formatDate(t.device_checked_at)})</div>;
  }
  return (
    <div className="small sso-device-changes">
      <Badge tone="warn">gewijzigd op het toestel</Badge>
      <ul aria-label="Gewijzigd op het toestel">
        {t.device_changes.map((c) => (
          <li key={c.path}>
            <code>{c.path}</code> {c.state}
          </li>
        ))}
      </ul>
      <span className="muted">
        nagekeken {formatDate(t.device_checked_at)}; opnieuw uitrollen zet de bundel terug
      </span>
    </div>
  );
}

/** Korte SHA-256 (12 tekens) met de volledige hash als tooltip, zoals git een commit toont. */
function Sha({ value }: { value: string }) {
  return (
    <code className="mono" title={`sha256 ${value}`}>
      {value.slice(0, 12)}
    </code>
  );
}

function mapText(m: Record<string, string> | undefined): string {
  return Object.entries(m ?? {})
    .map(([a, l]) => `${a}=${l}`)
    .join(", ");
}

function TargetForm({
  plugins,
  target,
  preset = null,
  onClose,
}: {
  plugins: PluginDef[];
  target: Target | null;
  preset?: DetectedPlugin | null;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [installed, setInstalled] = useState(preset !== null);
  // Standaard de eerste plugin die VaultX zelf uitrolt; een externe registreer je meestal via "Gevonden in Authentik".
  const first = plugins.find((p) => p.deploy === "ssh") ?? plugins[0];
  const startKey = target?.plugin_key ?? preset?.plugin_key ?? first?.key ?? "";
  const defaultsOf = (key: string) => plugins.find((p) => p.key === key)?.defaults ?? { client_id: "", required_group: "" };
  const [f, setF] = useState({
    plugin_key: startKey,
    name: target?.name ?? preset?.host.split(".")[0] ?? "",
    host: target?.host ?? preset?.host ?? "",
    ssh_port: String(target?.ssh_port ?? 22),
    ssh_user: target?.ssh_user ?? "root",
    web_url: target?.web_url ?? preset?.web_url ?? "",
    client_id: target?.settings.client_id ?? preset?.slug ?? "",
    user_map: mapText(target?.settings.user_map),
    required_group: target?.settings.required_group ?? defaultsOf(startKey).required_group,
    issuer: target?.settings.issuer ?? "",
    resolve: (target?.settings.resolve ?? []).join(", "),
  });
  const plugin = plugins.find((p) => p.key === f.plugin_key);
  const extern = plugin?.deploy === "extern";
  const save = useMutation({
    mutationFn: () => {
      const webUrl = f.web_url.trim() || `https://${f.host.trim()}`;
      // Extern: geen SSH, het adres volgt uit de webinterface (voor de herkenning in Authentik).
      let host = f.host.trim();
      if (extern) {
        try {
          host = new URL(webUrl).hostname || host;
        } catch {
          /* de server meldt een ongeldig adres */
        }
      }
      const body = {
        plugin_key: f.plugin_key,
        name: f.name,
        host,
        ssh_port: Number(f.ssh_port) || 22,
        ssh_user: f.ssh_user.trim(),
        web_url: webUrl,
        application_id: target?.application_id ?? null,
        settings: extern
          ? { client_id: f.client_id, user_map: f.user_map, required_group: f.required_group }
          : {
              client_id: f.client_id,
              user_map: f.user_map,
              required_group: f.required_group,
              issuer: f.issuer,
              resolve: f.resolve,
            },
        ...(target ? {} : { already_installed: installed }),
      };
      return target ? api.put(`/api/v1/sso-plugins/targets/${target.id}`, body) : api.post("/api/v1/sso-plugins/targets", body);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: KEY });
      onClose();
    },
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const choosePlugin = (key: string) => {
    // De standaardgroep volgt de plugin, tenzij je al een eigen groep koos.
    const group = f.required_group === defaultsOf(f.plugin_key).required_group ? defaultsOf(key).required_group : f.required_group;
    setF({ ...f, plugin_key: key, required_group: group });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };
  return (
    <Modal title={target ? `Instellingen: ${target.name}` : "Toestel toevoegen"} open onClose={onClose}>
      <form onSubmit={submit} className="sso-form">
        {!target && !extern && (
          <label className="row small">
            <input type="checkbox" checked={installed} onChange={(e) => setInstalled(e.target.checked)} />
            De plugin staat al op dit toestel (enkel registreren en controleren, niets installeren)
          </label>
        )}
        {!target && (
          <label className="field">
            Plugin
            <select value={f.plugin_key} onChange={(e) => choosePlugin(e.target.value)}>
              {plugins.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {extern && plugin?.deploy_note && (
          <p className="callout callout-info small">
            {plugin.deploy_note} Registreren installeert niets: VaultX controleert de lokale login en de integratie.
          </p>
        )}
        <label className="field">
          Naam
          <input value={f.name} onChange={set("name")} placeholder={extern ? "Home Assistant" : "Firewall"} required />
        </label>
        {!extern && (
          <div className="row wrap">
            <label className="field">
              Adres (SSH)
              <input value={f.host} onChange={set("host")} placeholder="192.168.1.1" required />
            </label>
            <label className="field">
              Poort
              <input value={f.ssh_port} onChange={set("ssh_port")} inputMode="numeric" size={5} />
            </label>
            <label className="field">
              Gebruiker
              <input value={f.ssh_user} onChange={set("ssh_user")} size={8} />
            </label>
          </div>
        )}
        <label className="field">
          Webinterface
          <input
            value={f.web_url}
            onChange={set("web_url")}
            placeholder={extern ? "https://app.voorbeeld" : `https://${f.host || "192.168.1.1"}`}
            required={extern}
          />
          <small className="muted">
            {plugin?.domain_only
              ? "Het domein (https://…), niet het IP-adres: de SSO-knop werkt enkel via het domein. Daar controleert VaultX de login."
              : "Daar controleert VaultX de loginpagina en de SSO-knop."}
          </small>
        </label>
        <label className="field">
          client_id (slug van de app in Authentik)
          <input
            value={f.client_id}
            onChange={set("client_id")}
            placeholder={plugin?.defaults.client_id || "opnsense-fw"}
            required={!extern}
          />
        </label>
        <label className="field">
          {extern ? "Koppeling Authentik-gebruiker = gebruiker in de app (ter info)" : "Koppeling Authentik-gebruiker = lokale gebruiker"}
          <input value={f.user_map} onChange={set("user_map")} placeholder={extern ? "jonas=jonas" : "jonas=root"} required={!extern} />
          <small className="muted">
            {extern
              ? "De koppeling zelf staat in de app; hier enkel om te onthouden welk account je gebruikt."
              : "Enkel deze gebruikers komen via Authentik binnen; er wordt nooit een gebruiker aangemaakt."}
          </small>
        </label>
        <label className="field">
          Verplichte groep in Authentik
          <input value={f.required_group} onChange={set("required_group")} />
        </label>
        {!extern && (
          <>
            <label className="field">
              Issuer (leeg = Authentik uit Integraties)
              <input value={f.issuer} onChange={set("issuer")} placeholder="https://authentik.voorbeeld/application/o/opnsense-fw/" />
            </label>
            <label className="field">
              Vaste adressen (optioneel)
              <input value={f.resolve} onChange={set("resolve")} placeholder="authentik.voorbeeld:443:192.0.2.10" />
              <small className="muted">Enkel als de DNS van het toestel Authentik verkeerd oplost: host:poort:ip.</small>
            </label>
          </>
        )}
        {save.error && <ErrorBox error={save.error} />}
        <div className="row">
          <button className="btn btn-primary" disabled={save.isPending}>
            {extern && !target ? "Registreren" : "Bewaren"}
          </button>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Annuleren
          </button>
        </div>
      </form>
    </Modal>
  );
}

interface RolloutResult {
  ok: boolean;
  error: string | null;
  target: Target;
}

function RolloutDialog({ target, action, onClose }: { target: Target; action: SshAction; onClose: () => void }) {
  const qc = useQueryClient();
  const [method, setMethod] = useState<"password" | "key">("password");
  const [password, setPassword] = useState("");
  const [privateKey, setPrivateKey] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [breakglass, setBreakglass] = useState(false);
  const [scanned, setScanned] = useState<{ host_key: string; fingerprint: string; known: boolean } | null>(null);
  const [fp, setFp] = useState(target.host_key_fingerprint);
  const scan = useMutation({
    mutationFn: () =>
      api.post<{ host_key: string; fingerprint: string; known: boolean }>(`/api/v1/sso-plugins/targets/${target.id}/host-key`),
    onSuccess: setScanned,
  });
  const confirm = useMutation({
    mutationFn: (key: string) => api.put<Target>(`/api/v1/sso-plugins/targets/${target.id}/host-key`, { host_key: key }),
    onSuccess: (t) => {
      setFp(t.host_key_fingerprint);
      setScanned(null);
      void qc.invalidateQueries({ queryKey: KEY });
    },
  });
  const run = useMutation({
    mutationFn: () => {
      const login = method === "password" ? { password } : { private_key: privateKey, passphrase: passphrase || null };
      if (action === "inspect") return api.post<RolloutResult>(`/api/v1/sso-plugins/targets/${target.id}/inspect`, login);
      return api.post<RolloutResult>(`/api/v1/sso-plugins/targets/${target.id}/rollout`, {
        action,
        ...login,
        breakglass_confirmed: breakglass,
      });
    },
    onSettled: () => {
      setPassword("");
      setPrivateKey("");
      setPassphrase("");
      void qc.invalidateQueries({ queryKey: KEY });
    },
  });
  const a = target.authentik;
  const title =
    action === "install"
      ? `Uitrollen naar ${target.name}`
      : action === "inspect"
        ? `Nakijken op ${target.name}`
        : `Van ${target.name} halen`;
  return (
    <Modal title={title} open onClose={onClose} wide>
      <div className="sso-rollout">
        {action === "inspect" && (
          <p className="small">
            VaultX kopieert de bundel naar <code>/root/vaultx-sso/</code> en draait{" "}
            <code>vaultx-install.sh status</code>: welke versie en bundel er staat en welke bestanden van de plugin niet
            meer kloppen met de bundel. Er wordt niets geïnstalleerd.
          </p>
        )}
        <section>
          <h3>1. Host key</h3>
          {fp ? (
            <p className="small">
              Bevestigd: <code>{fp}</code>{" "}
              <button className="btn btn-ghost" onClick={() => scan.mutate()} disabled={scan.isPending}>
                Opnieuw ophalen
              </button>
            </p>
          ) : (
            <p className="small">
              Nog niet bevestigd.{" "}
              <button className="btn" onClick={() => scan.mutate()} disabled={scan.isPending}>
                {scan.isPending ? "Ophalen…" : "Host key ophalen"}
              </button>
            </p>
          )}
          {scanned && (
            <div className="callout callout-info">
              <p className="small">
                Vingerafdruk van {target.host}: <code>{scanned.fingerprint}</code>
                {scanned.known ? " (dezelfde als bevestigd)" : ""}
              </p>
              <p className="small muted">
                Vergelijk met de console van het toestel (<code>ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub</code>).
              </p>
              <button className="btn btn-primary" onClick={() => confirm.mutate(scanned.host_key)} disabled={confirm.isPending}>
                Klopt, bevestigen
              </button>
            </div>
          )}
          {(scan.error || confirm.error) && <ErrorBox error={scan.error ?? confirm.error} />}
        </section>
        {action === "install" && a && (
          <section>
            <h3>2. Authentik</h3>
            <p className="small">
              Provider (OAuth2/OpenID): client type <strong>{a.client_type}</strong>, grant type{" "}
              <strong>{a.grant_types.join(", ")}</strong>, redirect URI <code>{a.redirect_uri}</code>, scopes{" "}
              {a.scopes.join(" ")}. Applicatie met slug <code>{a.slug}</code>
              {a.group ? (
                <>
                  , binding op groep <code>{a.group}</code>
                </>
              ) : null}
              .
            </p>
          </section>
        )}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run.mutate();
          }}
        >
          <h3>{action === "install" ? "3." : "2."} SSH-login</h3>
          <div className="row small" role="radiogroup" aria-label="SSH-login met">
            <label className="row">
              <input type="radio" name="ssh-method" checked={method === "password"} onChange={() => setMethod("password")} />
              Wachtwoord
            </label>
            <label className="row">
              <input type="radio" name="ssh-method" checked={method === "key"} onChange={() => setMethod("key")} />
              Private key
            </label>
          </div>
          {method === "password" ? (
            <label className="field">
              Wachtwoord van {target.ssh_user}@{target.host}
              <input
                type="password"
                autoComplete="off"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
              <small className="muted">Enkel voor deze aanvraag; VaultX bewaart het nergens.</small>
            </label>
          ) : (
            <>
              <label className="field">
                Private key voor {target.ssh_user}@{target.host}
                <textarea
                  className="mono"
                  rows={6}
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                  value={privateKey}
                  onChange={(e) => setPrivateKey(e.target.value)}
                  required
                />
                <small className="muted">
                  Plak de sleutel (OpenSSH- of PEM-formaat). Enkel voor deze aanvraag; VaultX bewaart hem nergens.
                </small>
              </label>
              <label className="field">
                Passphrase (als de sleutel versleuteld is)
                <input type="password" autoComplete="off" value={passphrase} onChange={(e) => setPassphrase(e.target.value)} />
              </label>
            </>
          )}
          {action === "install" && (
            <label className="row small">
              <input type="checkbox" checked={breakglass} onChange={(e) => setBreakglass(e.target.checked)} />
              Ik kom met een lokaal (break-glass) account op dit toestel binnen. Het gewone loginformulier blijft staan.
            </label>
          )}
          <div className="row">
            <button className="btn btn-primary" disabled={!fp || !(method === "password" ? password : privateKey.trim()) || run.isPending}>
              {run.isPending
                ? "Bezig…"
                : action === "install"
                  ? "Uitrollen"
                  : action === "inspect"
                    ? "Nakijken"
                    : "Van toestel halen"}
            </button>
          </div>
        </form>
        {run.error && <ErrorBox error={run.error} />}
        {run.data && (
          <section>
            <p>
              {run.data.ok ? (
                <Badge tone="good">gelukt</Badge>
              ) : (
                <Badge tone="bad">niet gelukt</Badge>
              )}{" "}
              {run.data.error ?? run.data.target.last_error ?? ""}
            </p>
            {action === "inspect" && run.data.ok && (
              <DeviceChanges t={run.data.target} />
            )}
            {action === "inspect" && run.data.ok && !run.data.target.device_changes && (
              <p className="muted small">
                {run.data.target.installed_version
                  ? "Niet na te kijken: de plugin staat er van vóór deze VaultX. Rol hem eenmaal opnieuw uit."
                  : "De plugin staat niet op het toestel."}
              </p>
            )}
            <pre className="sso-log" tabIndex={0}>{run.data.target.last_log}</pre>
          </section>
        )}
      </div>
    </Modal>
  );
}
