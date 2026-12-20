// Menu Browserextensies: VaultX Invuller installeren of bijwerken, met de juiste download voor deze
// browser (Chromium-zip of Firefox-XPI uit /extensies/, of de door Mozilla ondertekende XPI), de
// versie die in deze browser staat en welke van je browsers een update nodig hebben. Voor
// beheerders: het updatekanaal voor Firefox (updates.json) en het pakket voor de Chrome Web Store
// en Edge Add-ons (client-apps 14/12, punt 1 en 2).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ChangeEvent, type ReactNode, useEffect, useState } from "react";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import type { BrowserExtensionsOut, InvullerPackages, VaultStatus } from "../api/types";
import { Checksums } from "../components/downloads";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate } from "../format";
import { t as translate, t as tx, useT } from "../i18n";
import { type BrowserInfo, detectBrowser, installState, invullerDevices } from "./browserExtensionsModel";

const SIGNED_XPI = "/api/v1/browser-extensions/firefox.xpi";

async function loadPackages(): Promise<InvullerPackages> {
  const res = await fetch("/extensies/versie.json", { cache: "no-store", credentials: "same-origin" });
  const data = res.ok ? await res.json().catch(() => null) : null;
  if (!data?.version) throw new Error(translate("extensions.page.noPackages"));
  return data as InvullerPackages;
}

/**
 * Vraagt de extensie in deze browser naar haar versie. Ze antwoordt enkel als deze pagina op het
 * VaultX-adres staat dat in de extensie is ingesteld.
 */
function useInstalled(): { checked: boolean; version: string | null; profileOn: boolean } {
  const [state, setState] = useState({ checked: false, version: null as string | null, profileOn: false });
  useEffect(() => {
    let found = false;
    const onMessage = (e: MessageEvent) => {
      const d = e.data as { type?: string; version?: unknown; profile?: { on?: boolean } } | null;
      if (e.source !== window || d?.type !== "vaultx-invuller-pong") return;
      found = true;
      setState({ checked: true, version: String(d.version ?? ""), profileOn: d.profile?.on === true });
    };
    window.addEventListener("message", onMessage);
    const ping = () => window.postMessage({ type: "vaultx-invuller-ping" }, window.location.origin);
    ping();
    const timer = window.setInterval(ping, 500);
    const stop = window.setTimeout(() => {
      window.clearInterval(timer);
      if (!found) setState((s) => ({ ...s, checked: true }));
    }, 3000);
    return () => {
      window.removeEventListener("message", onMessage);
      window.clearInterval(timer);
      window.clearTimeout(stop);
    };
  }, []);
  return state;
}

function Code({ children }: { children: ReactNode }) {
  return <code className="copyable">{children}</code>;
}

function ChromiumSteps({ pkg, browser }: { pkg: InvullerPackages; browser?: BrowserInfo }) {
  const t = useT();
  const page = (browser?.family === "chromium" && browser.extensionsPage) || "chrome://extensions";
  return (
    <>
      <p>
        <a className="btn btn-primary" href={`/extensies/${pkg.files.chromium}`} download>
          {t("extensions.chromium.download", { version: pkg.version })}
        </a>
      </p>
      <Checksums entries={[{ file: pkg.files.chromium, sha256: pkg.sha256.chromium }]} />
      <ol className="steps small">
        <li>
          {t("extensions.chromium.unzip.before")} <Code>{t("extensions.chromium.unzip.folder")}</Code>
          {t("extensions.chromium.unzip.after")}
        </li>
        <li>
          {t("extensions.chromium.open.before")} <Code>{page}</Code> {t("extensions.chromium.open.middle")}{" "}
          <strong>{t("extensions.chromium.open.mode")}</strong>
          {t("extensions.chromium.open.after")}
        </li>
        <li>
          {t("extensions.chromium.load.before")} <strong>{t("extensions.chromium.load.button")}</strong>{" "}
          {t("extensions.chromium.load.middle")} <Code>vaultx-invuller</Code>
          {t("extensions.chromium.load.after")}
        </li>
        <li>{t("extensions.chromium.pin")}</li>
      </ol>
      <p className="small muted">{t("extensions.chromium.update", { page })}</p>
    </>
  );
}

function FirefoxSteps({ pkg, signed }: { pkg: InvullerPackages; signed: BrowserExtensionsOut["firefox_signed"] }) {
  const t = useT();
  const signedCurrent = signed && signed.version === pkg.version;
  return (
    <>
      {signed ? (
        <>
          <p>
            <a className={`btn ${signedCurrent ? "btn-primary" : ""}`} href={SIGNED_XPI}>
              {t("extensions.firefox.install", { version: signed.version })}
            </a>
          </p>
          <Checksums entries={[{ file: `vaultx-invuller-${signed.version}-firefox.xpi`, sha256: signed.sha256 }]} />
          <p className="small muted">
            {t("extensions.firefox.oneClick")}
            {!signedCurrent && ` ${t("extensions.firefox.older", { signed: signed.version, latest: pkg.version })}`}
          </p>
        </>
      ) : (
        <p className="small muted">{t("extensions.firefox.noSigned")}</p>
      )}
      {!signedCurrent && (
        <>
          <p>
            <a className={`btn ${signed ? "" : "btn-primary"}`} href={`/extensies/${pkg.files.firefox}`} download>
              {t("extensions.firefox.download", { version: pkg.version })}
            </a>
          </p>
          <Checksums entries={[{ file: pkg.files.firefox, sha256: pkg.sha256.firefox }]} />
          <ul className="steps small">
            <li>
              <strong>{t("extensions.firefox.test.title")}</strong> {t("extensions.firefox.test.before")}{" "}
              <Code>about:debugging#/runtime/this-firefox</Code>
              {t("extensions.firefox.test.middle")} <strong>{t("extensions.firefox.test.button")}</strong>{" "}
              {t("extensions.firefox.test.after")}
            </li>
            <li>
              <strong>{t("extensions.firefox.keep.title")}</strong>
              {t("extensions.firefox.keep.before")} <Code>about:config</Code>
              {t("extensions.firefox.keep.set")} <Code>xpinstall.signatures.required</Code>{" "}
              {t("extensions.firefox.keep.to")} <Code>false</Code>
              {t("extensions.firefox.keep.open")} <Code>about:addons</Code>
              {t("extensions.firefox.keep.gear")} <strong>{t("extensions.firefox.keep.button")}</strong>
              {t("extensions.firefox.keep.after")}
            </li>
            <li>
              <strong>{t("extensions.firefox.regular.title")}</strong>
              {t("extensions.firefox.regular.text")}
            </li>
          </ul>
        </>
      )}
      <p className="small muted">
        {t("extensions.firefox.min", { version: pkg.firefox_min_version.replace(/\.0$/, "") })}
      </p>
    </>
  );
}

function StateBadge({ state, available }: { state: ReturnType<typeof installState>; available?: string }) {
  const t = useT();
  switch (state) {
    case "onbekend":
      return <Badge>{t("extensions.state.searching")}</Badge>;
    case "niet-gevonden":
      return <Badge tone="info">{t("extensions.state.notFound")}</Badge>;
    case "update":
      return <Badge tone="warn">{t("extensions.state.update", { version: available ?? "" })}</Badge>;
    case "nieuwer":
      return <Badge tone="info">{t("extensions.state.newer")}</Badge>;
    default:
      return <Badge tone="good">{t("extensions.state.current")}</Badge>;
  }
}

function SignedXpiCard({ data }: { data: BrowserExtensionsOut }) {
  const t = useT();
  const qc = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const bytes = new Uint8Array(await file.arrayBuffer());
      let bin = "";
      for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      return api.put("/api/v1/browser-extensions/firefox", { data_b64: btoa(bin) });
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["browser-extensions"] }),
    onError: setError,
  });
  const remove = useMutation({
    mutationFn: () => api.delete("/api/v1/browser-extensions/firefox"),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["browser-extensions"] }),
    onError: setError,
  });
  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    setError(null);
    if (f) upload.mutate(f);
    e.target.value = "";
  };
  const s = data.firefox_signed;
  return (
    <Card title={t("extensions.admin.title")}>
      {s ? (
        <dl className="kv">
          <dt>{t("extensions.admin.version")}</dt>
          <dd>{s.version}</dd>
          <dt>{t("extensions.admin.uploaded")}</dt>
          <dd>{s.uploaded_at ? formatDate(s.uploaded_at) : "?"}</dd>
          <dt>SHA-256</dt>
          <dd>
            <code>{s.sha256}</code>
          </dd>
          <dt>{t("extensions.signed.autoUpdate")}</dt>
          <dd>
            {s.update_url ? (
              <>
                <Badge tone="good">{t("extensions.signed.autoUpdateOn")}</Badge> <code>{s.update_url}</code>
              </>
            ) : (
              <Badge tone="warn">{t("extensions.signed.autoUpdateOff")}</Badge>
            )}
          </dd>
        </dl>
      ) : (
        <Empty>{t("extensions.admin.none")}</Empty>
      )}
      <p className="small">
        {t("extensions.signed.channel")} <Code>{data.updates_url}</Code>
      </p>
      <p className="small muted">
        {t("extensions.admin.howTo.before")}{" "}
        <Code>npx web-ext sign --channel=unlisted --api-key=… --api-secret=…</Code>{" "}
        {t("extensions.admin.howTo.middle")} <em>{tx("ui.browserExtensions.signInvullerForFirefox")}</em>{" "}
        {t("extensions.admin.howTo.after", { id: data.firefox_id })}
      </p>
      <div className="row wrap">
        <label className="btn">
          {upload.isPending ? t("common.busy") : t("extensions.admin.upload")}
          <input
            type="file"
            accept=".xpi,application/x-xpinstall"
            hidden
            onChange={onFile}
            disabled={upload.isPending}
          />
        </label>
        {s && (
          <button className="btn btn-ghost" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t("extensions.admin.remove")}
          </button>
        )}
      </div>
      <ErrorBox error={error} />
    </Card>
  );
}

/** Het pakket voor de Chrome Web Store en Edge Add-ons: daar werken Chrome en Edge de extensie zelf bij. */
function StoreCard({ pkg }: { pkg: InvullerPackages }) {
  const t = useT();
  const file = pkg.files.store;
  const sha256 = pkg.sha256.store;
  if (!file) return null;
  return (
    <Card title={t("extensions.store.title")}>
      <p className="small">{t("extensions.store.intro")}</p>
      <p>
        <a className="btn" href={`/extensies/${file}`} download>
          {t("extensions.store.download", { version: pkg.version })}
        </a>
      </p>
      {sha256 && <Checksums entries={[{ file, sha256 }]} />}
      <p className="small muted">{t("extensions.store.notice")}</p>
    </Card>
  );
}

export function BrowserExtensionsPage() {
  const t = useT();
  const { data: me } = useMe();
  const pkg = useQuery({ queryKey: ["extensies-versie"], queryFn: loadPackages, retry: false });
  const signed = useQuery({
    queryKey: ["browser-extensions"],
    queryFn: () => api.get<BrowserExtensionsOut>("/api/v1/browser-extensions"),
  });
  const vault = useQuery({ queryKey: ["vault"], queryFn: () => api.get<VaultStatus>("/api/v1/me/vault") });
  const installed = useInstalled();
  const browser = detectBrowser(navigator.userAgent);
  if (pkg.isLoading || signed.isLoading) return <Loading />;
  const available = pkg.data?.version;
  const state = installState(installed.version, available, installed.checked);
  const devices = invullerDevices(vault.data?.devices, available);
  const other: BrowserInfo["family"] = browser.family === "firefox" ? "chromium" : "firefox";
  return (
    <>
      <PageHeader title={t("extensions.page.title")} subtitle={t("extensions.page.subtitle")} />
      <ErrorBox error={pkg.error} />
      <ErrorBox error={signed.error} />
      <div className="grid-2">
        <Card title={t("extensions.this.title")}>
          <dl className="kv">
            <dt>{t("extensions.this.browser")}</dt>
            <dd>{browser.name}</dd>
            <dt>{t("extensions.this.installed")}</dt>
            <dd>
              {installed.version ?? "—"} <StateBadge state={state} available={available} />
            </dd>
            <dt>{t("extensions.this.available")}</dt>
            <dd>{available ?? "—"}</dd>
            {installed.version && (
              <>
                <dt>{t("extensions.this.profile")}</dt>
                <dd>{installed.profileOn ? t("extensions.this.profileOn") : t("extensions.this.profileOff")}</dd>
              </>
            )}
          </dl>
          {state === "niet-gevonden" && (
            <p className="small muted">{t("extensions.this.notFound", { origin: window.location.origin })}</p>
          )}
          {pkg.data && browser.family === "chromium" && <ChromiumSteps pkg={pkg.data} browser={browser} />}
          {pkg.data && browser.family === "firefox" && signed.data && (
            <FirefoxSteps pkg={pkg.data} signed={signed.data.firefox_signed} />
          )}
          {browser.family === "anders" && (
            <p className="small">{t("extensions.this.worksIn")}</p>
          )}
        </Card>
        <Card title={browser.family === "anders" ? t("extensions.other.downloads") : t("extensions.other.title")}>
          {pkg.data && (other === "firefox" || browser.family === "anders") && signed.data && (
            <>
              <h3 className="small">Firefox, LibreWolf, Zen</h3>
              <FirefoxSteps pkg={pkg.data} signed={signed.data.firefox_signed} />
            </>
          )}
          {pkg.data && (other === "chromium" || browser.family === "anders") && (
            <>
              <h3 className="small">Chrome, Edge, Chromium, Brave</h3>
              <ChromiumSteps pkg={pkg.data} />
            </>
          )}
        </Card>
      </div>
      <Card title={t("extensions.devices.title", { count: devices.length })}>
        {devices.length === 0 ? (
          <Empty>{t("extensions.devices.none")}</Empty>
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t("extensions.devices.device")}</th>
                <th>{t("extensions.devices.kind")}</th>
                <th>{t("extensions.devices.version")}</th>
                <th>{t("extensions.devices.lastSeen")}</th>
              </tr>
            </thead>
            <tbody>
              {devices.map((d) => (
                <tr key={d.id}>
                  <td>{d.name}</td>
                  <td>{d.browser}</td>
                  <td>
                    {d.version ?? "?"}{" "}
                    {d.update && <Badge tone="warn">{t("extensions.state.update", { version: available ?? "" })}</Badge>}
                  </td>
                  <td>{formatDate(d.lastSeen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="small muted">{t("extensions.devices.note")}</p>
      </Card>
      {me?.is_admin && signed.data && <SignedXpiCard data={signed.data} />}
      {me?.is_admin && pkg.data && <StoreCard pkg={pkg.data} />}
      <Card title={t("extensions.policy.title")}>
        <p className="small">{t("extensions.policy.firefox")}</p>
        <pre className="wide-pre">
          {JSON.stringify(
            {
              policies: {
                ExtensionSettings: {
                  [signed.data?.firefox_id ?? "vaultx-invuller@vaultx.local"]: {
                    installation_mode: "force_installed",
                    install_url: `${window.location.origin}${SIGNED_XPI}`,
                  },
                },
                "3rdparty": {
                  Extensions: {
                    [signed.data?.firefox_id ?? "vaultx-invuller@vaultx.local"]: {
                      server: window.location.origin,
                      profileSync: true,
                    },
                  },
                },
              },
            },
            null,
            2,
          )}
        </pre>
        <p className="small">
          {t("extensions.policy.chromium.before")} <Code>chromium --load-extension=/opt/vaultx-invuller</Code>
          {t("extensions.policy.chromium.middle")} <Code>3rdparty</Code> {t("extensions.policy.chromium.after")}
        </p>
      </Card>
    </>
  );
}
