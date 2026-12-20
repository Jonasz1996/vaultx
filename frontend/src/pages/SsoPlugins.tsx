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
import { labels, t as tx, useT } from "../i18n";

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

const STATUS_TONE: Record<Target["status"], "neutral" | "good" | "warn" | "bad"> = {
  nieuw: "neutral",
  geinstalleerd: "good",
  verouderd: "warn",
  fout: "bad",
  verwijderd: "neutral",
};
const STATUS_LABEL = labels("ssoPlugins.statuses", Object.keys(STATUS_TONE));

/** Naam, beschrijving, bron of uitrolnota van een plugin uit het register: vertaald als de
 * webinterface de plugin kent (ssoPlugins.registry.<key>), anders de tekst van de server. */
function registryText(
  t: (key: string) => string,
  key: string,
  part: "name" | "description" | "source" | "deployNote",
  fallback: string | null | undefined,
): string {
  const id = `ssoPlugins.registry.${key}.${part}`;
  const text = t(id);
  return text === id ? (fallback ?? "") : text;
}

const KEY = ["sso-plugins"];

export function SsoPluginsPage() {
  const t = useT();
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
        title={t("ssoPlugins.ssoPluginsPage.ssoPlugins")}
        subtitle={t("ssoPlugins.ssoPluginsPage.keepYourOwnSso")}
        actions={
          <button className="btn btn-primary" onClick={() => setEdit("new")}>
            {t("ssoPlugins.ssoPluginsPage.addDevice")}
          </button>
        }
      />
      <Card title={t("ssoPlugins.ssoPluginsPage.registry")}>
        <ul className="plugin-list">
          {plugins.map((p) => (
            <li key={p.key} className="plugin-row">
              <div className="row">
                <strong>{registryText(t, p.key, "name", p.name)}</strong>
                <Badge tone="info">{t("ssoPlugins.ssoPluginsPage.version", { version: p.version })}</Badge>
                <span className="muted small">{p.platform}</span>
              </div>
              <p className="muted small">{registryText(t, p.key, "description", p.description)}</p>
              {p.deploy === "extern" ? (
                <p className="muted small">
                  {t("ssoPlugins.ssoPluginsPage.sourceRolledOutOutside", {
                    source: registryText(t, p.key, "source", p.source),
                    deploy_note: registryText(t, p.key, "deployNote", p.deploy_note),
                  })}
                </p>
              ) : (
                <p className="muted small">
                  {t("ssoPlugins.ssoPluginsPage.source", { source: registryText(t, p.key, "source", p.source) })}{" "}
                  <a href={`/api/v1/sso-plugins/${encodeURIComponent(p.key)}/bundle`} download>
                    {t("ssoPlugins.ssoPluginsPage.downloadBundleTarGz")}
                  </a>
                  {p.bundle_sha256 && (
                    <>
                      {" "}{t("ssoPlugins.ssoPluginsPage.bundle")}{" "}<Sha value={p.bundle_sha256} />
                    </>
                  )}
                </p>
              )}
              {p.integrity.length > 0 && (
                <p className="small save-error" role="alert">
                  {t("ssoPlugins.ssoPluginsPage.theFilesDoNot", { join: p.integrity.join("; ") })}
                </p>
              )}
            </li>
          ))}
        </ul>
      </Card>
      {detected.length > 0 && (
        <Card title={t("ssoPlugins.ssoPluginsPage.foundInAuthentik")}>
          <p className="muted small">
            {t("ssoPlugins.ssoPluginsPage.theseDevicesAlreadyHave")}
          </p>
          <ul>
            {detected.map((x) => (
              <li key={`${x.plugin_key}-${x.host}`} className="row wrap">
                <span>
                  {t("ssoPlugins.ssoPluginsPage.on", { plugin_name: registryText(t, x.plugin_key, "name", x.plugin_name) })}{" "}<strong>{x.host}</strong>{" "}
                  <span className="muted small">
                    {t("ssoPlugins.ssoPluginsPage.authentikApp")}{" "}<span className="mono">{x.slug}</span>)
                  </span>
                </span>
                <button
                  className="btn btn-ghost small"
                  onClick={() => {
                    setPreset(x);
                    setEdit("new");
                  }}
                >
                  {t("ssoPlugins.ssoPluginsPage.registerButton")}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card title={t("ssoPlugins.ssoPluginsPage.devices")}>
        {targets.length === 0 ? (
          <Empty>{t("ssoPlugins.ssoPluginsPage.noDevicesYetAdd")}</Empty>
        ) : (
          <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("ssoPlugins.ssoPluginsPage.device")}</th>
                <th>{t("ssoPlugins.ssoPluginsPage.plugin")}</th>
                <th>{t("ssoPlugins.ssoPluginsPage.status")}</th>
                <th>{t("ssoPlugins.ssoPluginsPage.version2")}</th>
                <th>{t("ssoPlugins.ssoPluginsPage.last")}</th>
                <th><span className="sr-only">{t("ssoPlugins.ssoPluginsPage.actions")}</span></th>
              </tr>
            </thead>
            <tbody>
              {targets.map((row) => (
                <TargetRow
                  key={row.id}
                  target={row}
                  plugin={plugins.find((p) => p.key === row.plugin_key)}
                  onRollout={(action) => setRollout({ target: row, action })}
                  onEdit={() => setEdit(row)}
                  onLog={() => setLog(row)}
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
      <Modal title={t("ssoPlugins.ssoPluginsPage.log", { name: log?.name ?? "" })} open={log !== null} onClose={() => setLog(null)} wide>
        <pre className="sso-log" tabIndex={0}>{log?.last_log || t("ssoPlugins.ssoPluginsPage.nothingRolledOutYet")}</pre>
      </Modal>
    </>
  );
}

function TargetRow({
  target,
  plugin,
  onRollout,
  onEdit,
  onLog,
}: {
  target: Target;
  plugin: PluginDef | undefined;
  onRollout: (a: SshAction) => void;
  onEdit: () => void;
  onLog: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const check = useMutation({
    mutationFn: () => api.post(`/api/v1/sso-plugins/targets/${target.id}/check`),
    onSettled: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/api/v1/sso-plugins/targets/${target.id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const status = Object.hasOwn(STATUS_TONE, target.status) ? target.status : "nieuw";
  const s = { label: STATUS_LABEL[status], tone: STATUS_TONE[status] };
  const installed = target.status === "geinstalleerd" || target.status === "verouderd";
  const extern = plugin?.deploy === "extern";
  const a = target.authentik;
  return (
    <tr>
      <td>
        <strong>{target.name}</strong>
        <div className="muted small">{extern ? target.web_url : `${target.ssh_user}@${target.host}:${target.ssh_port} · ${target.web_url}`}</div>
        {extern && a && (
          <div className="muted small">
            {t("ssoPlugins.targetRow.authentik", { client_type: a.client_type, join: a.grant_types.join(", ") })}
            {a.sub_mode === "hashed_user_id" ? t("ssoPlugins.targetRow.subjectHashedUserId") : a.sub_mode ? t("ssoPlugins.targetRow.subject", { sub_mode: a.sub_mode }) : ""}{t("ssoPlugins.targetRow.redirectUri", { value: a.redirect_matching === "strict" ? t("ssoPlugins.targetRow.strict") : "" })}{" "}<code>{a.redirect_uri}</code>
            {a.slug ? (
              <>
                {t("ssoPlugins.targetRow.app")}{" "}<code>{a.slug}</code>
              </>
            ) : null}
            {a.group ? (
              <>
                {t("ssoPlugins.targetRow.group")}{" "}<code>{a.group}</code>
              </>
            ) : null}
          </div>
        )}
      </td>
      <td className="small">
        {plugin ? registryText(t, plugin.key, "name", plugin.name) : target.plugin_key}
        {extern && <div className="muted">{t("ssoPlugins.targetRow.rolledOutOutsideVaultx")}</div>}
      </td>
      <td>
        <Badge tone={s.tone}>{s.label}</Badge>
        {target.last_error && <div className="small save-error">{target.last_error}</div>}
        {!extern && <DeviceChanges target={target} />}
      </td>
      <td className="small">
        {target.installed_version ?? "—"}
        {target.status === "verouderd" && <span className="muted"> → {target.available_version}</span>}
        {!extern && installed && (
          <div className="muted">
            {target.installed_sha256 ? (
              <>
                {t("ssoPlugins.targetRow.bundle")}{" "}<Sha value={target.installed_sha256} />
                {target.available_sha256 && target.available_sha256 !== target.installed_sha256 && (
                  <>
                    {" "}
                    → <Sha value={target.available_sha256} />
                  </>
                )}
              </>
            ) : (
              t("ssoPlugins.targetRow.bundleUnknown")
            )}
          </div>
        )}
      </td>
      <td className="small muted">{formatDate(target.last_checked_at ?? target.last_action_at)}</td>
      <td>
        <div className="row wrap">
          {!extern && (
            <button className="btn btn-primary" onClick={() => onRollout("install")}>
              {target.status === "verouderd" ? t("ssoPlugins.targetRow.update") : installed ? t("ssoPlugins.targetRow.rollOutAgain") : t("ssoPlugins.targetRow.rollOut")}
            </button>
          )}
          <button className="btn" onClick={() => check.mutate()} disabled={check.isPending}>
            {check.isPending ? t("ssoPlugins.targetRow.checking") : t("ssoPlugins.targetRow.check")}
          </button>
          {!extern && target.status !== "nieuw" && (
            <button className="btn btn-ghost" onClick={() => onRollout("inspect")}>
              {t("ssoPlugins.targetRow.inspectOnTheDevice")}
            </button>
          )}
          <button className="btn btn-ghost" onClick={onEdit}>
            {t("ssoPlugins.targetRow.settings")}
          </button>
          <button className="btn btn-ghost" onClick={onLog}>
            {t("ssoPlugins.targetRow.log")}
          </button>
          {installed && !extern ? (
            <button className="btn btn-ghost" onClick={() => onRollout("uninstall")}>
              {t("ssoPlugins.targetRow.removeFromDevice")}
            </button>
          ) : (
            <button
              className="btn btn-ghost"
              onClick={() => {
                if (window.confirm(t("ssoPlugins.targetRow.removeFromTheList", { name: target.name }))) remove.mutate();
              }}
            >
              {t("ssoPlugins.targetRow.removeFromList")}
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
function DeviceChanges({ target }: { target: Pick<Target, "device_changes" | "device_checked_at"> }) {
  const t = useT();
  if (!target.device_changes) return null;
  if (target.device_changes.length === 0) {
    return <div className="muted small">{t("ssoPlugins.deviceChanges.filesUnchanged", { date: formatDate(target.device_checked_at) })}</div>;
  }
  return (
    <div className="small sso-device-changes">
      <Badge tone="warn">{t("ssoPlugins.deviceChanges.changedOnTheDevice")}</Badge>
      <ul aria-label={t("ssoPlugins.deviceChanges.changedOnTheDevice2")}>
        {target.device_changes.map((c) => (
          <li key={c.path}>
            <code>{c.path}</code> {c.state}
          </li>
        ))}
      </ul>
      <span className="muted">
        {t("ssoPlugins.deviceChanges.inspectedRollingOutAgain", { date: formatDate(target.device_checked_at) })}
      </span>
    </div>
  );
}

/** Korte SHA-256 (12 tekens) met de volledige hash als tooltip, zoals git een commit toont. */
function Sha({ value }: { value: string }) {
  const t = useT();
  return (
    <code className="mono" title={t("ssoPlugins.sha.sha256", { value })}>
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
  const t = useT();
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
    <Modal title={target ? t("ssoPlugins.targetForm.settings", { name: target.name }) : t("ssoPlugins.targetForm.addDevice")} open onClose={onClose}>
      <form onSubmit={submit} className="sso-form">
        {!target && !extern && (
          <label className="row small">
            <input type="checkbox" checked={installed} onChange={(e) => setInstalled(e.target.checked)} />
            {t("ssoPlugins.targetForm.thePluginIsAlready")}
          </label>
        )}
        {!target && (
          <label className="field">
            {t("ssoPlugins.targetForm.plugin")}
            <select value={f.plugin_key} onChange={(e) => choosePlugin(e.target.value)}>
              {plugins.map((p) => (
                <option key={p.key} value={p.key}>
                  {registryText(t, p.key, "name", p.name)}
                </option>
              ))}
            </select>
          </label>
        )}
        {extern && plugin?.deploy_note && (
          <p className="callout callout-info small">
            {t("ssoPlugins.targetForm.registeringInstallsNothingVaultx", { deploy_note: registryText(t, plugin.key, "deployNote", plugin.deploy_note) })}
          </p>
        )}
        <label className="field">
          {t("ssoPlugins.targetForm.name")}
          <input value={f.name} onChange={set("name")} placeholder={extern ? t("ssoPlugins.targetForm.homeAssistant") : t("ssoPlugins.targetForm.firewall")} required />
        </label>
        {!extern && (
          <div className="row wrap">
            <label className="field">
              {t("ssoPlugins.targetForm.addressSsh")}
              <input value={f.host} onChange={set("host")} placeholder="192.168.1.1" required />
            </label>
            <label className="field">
              {t("ssoPlugins.targetForm.port")}
              <input value={f.ssh_port} onChange={set("ssh_port")} inputMode="numeric" size={5} />
            </label>
            <label className="field">
              {t("ssoPlugins.targetForm.user")}
              <input value={f.ssh_user} onChange={set("ssh_user")} size={8} />
            </label>
          </div>
        )}
        <label className="field">
          {t("ssoPlugins.targetForm.webInterface")}
          <input
            value={f.web_url}
            onChange={set("web_url")}
            placeholder={extern ? tx("ui.ssoPlugins.httpsAppExample") : `https://${f.host || "192.168.1.1"}`}
            required={extern}
          />
          <small className="muted">
            {plugin?.domain_only
              ? t("ssoPlugins.targetForm.theDomainHttpsNot")
              : t("ssoPlugins.targetForm.vaultxChecksTheLogin")}
          </small>
        </label>
        <label className="field">
          {t("ssoPlugins.targetForm.clientIdSlugOf")}
          <input
            value={f.client_id}
            onChange={set("client_id")}
            placeholder={plugin?.defaults.client_id || "opnsense-fw"}
            required={!extern}
          />
        </label>
        <label className="field">
          {extern ? t("ssoPlugins.targetForm.linkAuthentikUserUser") : t("ssoPlugins.targetForm.linkAuthentikUserLocal")}
          <input value={f.user_map} onChange={set("user_map")} placeholder={extern ? "jonas=jonas" : "jonas=root"} required={!extern} />
          <small className="muted">
            {extern
              ? t("ssoPlugins.targetForm.theLinkItselfLives")
              : t("ssoPlugins.targetForm.onlyTheseUsersGet")}
          </small>
        </label>
        <label className="field">
          {t("ssoPlugins.targetForm.requiredGroupInAuthentik")}
          <input value={f.required_group} onChange={set("required_group")} />
        </label>
        {!extern && (
          <>
            <label className="field">
              {t("ssoPlugins.targetForm.issuerEmptyAuthentikFrom")}
              <input value={f.issuer} onChange={set("issuer")} placeholder={tx("ui.ssoPlugins.httpsAuthentikExampleApplicationO")} />
            </label>
            <label className="field">
              {t("ssoPlugins.targetForm.fixedAddressesOptional")}
              <input value={f.resolve} onChange={set("resolve")} placeholder={tx("ui.ssoPlugins.authentikExample4431920")} />
              <small className="muted">{t("ssoPlugins.targetForm.onlyIfTheDevices")}</small>
            </label>
          </>
        )}
        {save.error && <ErrorBox error={save.error} />}
        <div className="row">
          <button className="btn btn-primary" disabled={save.isPending}>
            {extern && !target ? t("ssoPlugins.targetForm.registerButton") : t("ssoPlugins.targetForm.save")}
          </button>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            {t("common.cancel")}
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
  const t = useT();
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
      ? t("ssoPlugins.rolloutDialog.rollOutTo", { name: target.name })
      : action === "inspect"
        ? t("ssoPlugins.rolloutDialog.inspect", { name: target.name })
        : t("ssoPlugins.rolloutDialog.removeFrom", { name: target.name });
  return (
    <Modal title={title} open onClose={onClose} wide>
      <div className="sso-rollout">
        {action === "inspect" && (
          <p className="small">
            {t("ssoPlugins.rolloutDialog.vaultxCopiesTheBundle")}{" "}<code>{t("ssoPlugins.rolloutDialog.rootVaultxSso")}</code>{" "}{t("ssoPlugins.rolloutDialog.andRuns")}{" "}
            <code>{t("ssoPlugins.rolloutDialog.vaultxInstallShStatus")}</code>{t("ssoPlugins.rolloutDialog.whichVersionAndBundle")}
          </p>
        )}
        <section>
          <h3>{t("ssoPlugins.rolloutDialog.1HostKey")}</h3>
          {fp ? (
            <p className="small">
              {t("ssoPlugins.rolloutDialog.confirmed")}{" "}<code>{fp}</code>{" "}
              <button className="btn btn-ghost" onClick={() => scan.mutate()} disabled={scan.isPending}>
                {t("ssoPlugins.rolloutDialog.fetchAgain")}
              </button>
            </p>
          ) : (
            <p className="small">
              {t("ssoPlugins.rolloutDialog.notConfirmedYet")}{" "}
              <button className="btn" onClick={() => scan.mutate()} disabled={scan.isPending}>
                {scan.isPending ? t("ssoPlugins.rolloutDialog.fetching") : t("ssoPlugins.rolloutDialog.fetchHostKey")}
              </button>
            </p>
          )}
          {scanned && (
            <div className="callout callout-info">
              <p className="small">
                {t("ssoPlugins.rolloutDialog.fingerprintOf", { host: target.host })}{" "}<code>{scanned.fingerprint}</code>
                {scanned.known ? t("ssoPlugins.rolloutDialog.sameAsConfirmed") : ""}
              </p>
              <p className="small muted">
                {t("ssoPlugins.rolloutDialog.compareWithTheDevices")}<code>{t("ssoPlugins.rolloutDialog.sshKeygenLfEtc")}</code>).
              </p>
              <button className="btn btn-primary" onClick={() => confirm.mutate(scanned.host_key)} disabled={confirm.isPending}>
                {t("ssoPlugins.rolloutDialog.correctConfirm")}
              </button>
            </div>
          )}
          {(scan.error || confirm.error) && <ErrorBox error={scan.error ?? confirm.error} />}
        </section>
        {action === "install" && a && (
          <section>
            <h3>{t("ssoPlugins.rolloutDialog.2Authentik")}</h3>
            <p className="small">
              {t("ssoPlugins.rolloutDialog.providerOauth2OpenidClient")}{" "}<strong>{a.client_type}</strong>{t("ssoPlugins.rolloutDialog.grantType")}{" "}
              <strong>{a.grant_types.join(", ")}</strong>{t("ssoPlugins.rolloutDialog.redirectUri")}{" "}<code>{a.redirect_uri}</code>{t("ssoPlugins.rolloutDialog.scopesApplicationWithSlug", { join: a.scopes.join(" ") })}{" "}<code>{a.slug}</code>
              {a.group ? (
                <>
                  {t("ssoPlugins.rolloutDialog.bindingToGroup")}{" "}<code>{a.group}</code>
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
          <h3>{t("ssoPlugins.rolloutDialog.sshLogin", { value: action === "install" ? "3." : "2." })}</h3>
          <div className="row small" role="radiogroup" aria-label={t("ssoPlugins.rolloutDialog.sshLoginWith")}>
            <label className="row">
              <input type="radio" name="ssh-method" checked={method === "password"} onChange={() => setMethod("password")} />
              {t("ssoPlugins.rolloutDialog.password")}
            </label>
            <label className="row">
              <input type="radio" name="ssh-method" checked={method === "key"} onChange={() => setMethod("key")} />
              {t("ssoPlugins.rolloutDialog.privateKey")}
            </label>
          </div>
          {method === "password" ? (
            <label className="field">
              {t("ssoPlugins.rolloutDialog.passwordOf", { ssh_user: target.ssh_user, host: target.host })}
              <input
                type="password"
                autoComplete="off"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
              <small className="muted">{t("ssoPlugins.rolloutDialog.onlyForThisRequest")}</small>
            </label>
          ) : (
            <>
              <label className="field">
                {t("ssoPlugins.rolloutDialog.privateKeyFor", { ssh_user: target.ssh_user, host: target.host })}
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
                  {t("ssoPlugins.rolloutDialog.pasteTheKeyOpenssh")}
                </small>
              </label>
              <label className="field">
                {t("ssoPlugins.rolloutDialog.passphraseIfTheKey")}
                <input type="password" autoComplete="off" value={passphrase} onChange={(e) => setPassphrase(e.target.value)} />
              </label>
            </>
          )}
          {action === "install" && (
            <label className="row small">
              <input type="checkbox" checked={breakglass} onChange={(e) => setBreakglass(e.target.checked)} />
              {t("ssoPlugins.rolloutDialog.iCanGetInto")}
            </label>
          )}
          <div className="row">
            <button className="btn btn-primary" disabled={!fp || !(method === "password" ? password : privateKey.trim()) || run.isPending}>
              {run.isPending
                ? t("common.busy")
                : action === "install"
                  ? t("ssoPlugins.rolloutDialog.rollOut")
                  : action === "inspect"
                    ? t("ssoPlugins.rolloutDialog.inspect2")
                    : t("ssoPlugins.rolloutDialog.removeFromDevice")}
            </button>
          </div>
        </form>
        {run.error && <ErrorBox error={run.error} />}
        {run.data && (
          <section>
            <p>
              {run.data.ok ? (
                <Badge tone="good">{t("ssoPlugins.rolloutDialog.succeeded")}</Badge>
              ) : (
                <Badge tone="bad">{t("ssoPlugins.rolloutDialog.failed")}</Badge>
              )}{" "}
              {run.data.error ?? run.data.target.last_error ?? ""}
            </p>
            {action === "inspect" && run.data.ok && (
              <DeviceChanges target={run.data.target} />
            )}
            {action === "inspect" && run.data.ok && !run.data.target.device_changes && (
              <p className="muted small">
                {run.data.target.installed_version
                  ? t("ssoPlugins.rolloutDialog.cannotBeInspectedThe")
                  : t("ssoPlugins.rolloutDialog.thePluginIsNot")}
              </p>
            )}
            <pre className="sso-log" tabIndex={0}>{run.data.target.last_log}</pre>
          </section>
        )}
      </div>
    </Modal>
  );
}
