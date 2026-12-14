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
import { useT } from "../i18n";
import { type BrowserInfo, detectBrowser, installState, invullerDevices } from "./browserExtensionsModel";

const SIGNED_XPI = "/api/v1/browser-extensions/firefox.xpi";

async function loadPackages(): Promise<InvullerPackages> {
  const res = await fetch("/extensies/versie.json", { cache: "no-store", credentials: "same-origin" });
  const data = res.ok ? await res.json().catch(() => null) : null;
  if (!data?.version) {
    throw new Error(
      "Geen downloads gevonden (/extensies/versie.json). De webinterface is gebouwd zonder de map extension/.",
    );
  }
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
  const page = browser?.family === "chromium" ? browser.extensionsPage : "chrome://extensions";
  return (
    <>
      <p>
        <a className="btn btn-primary" href={`/extensies/${pkg.files.chromium}`} download>
          Download voor Chrome, Edge en Chromium ({pkg.version})
        </a>
      </p>
      <Checksums entries={[{ file: pkg.files.chromium, sha256: pkg.sha256.chromium }]} />
      <ol className="steps small">
        <li>
          Pak de zip uit naar een vaste plaats, bv. <Code>Documenten/vaultx-invuller</Code>. Laat die map staan: de
          browser laadt de extensie daaruit.
        </li>
        <li>
          Open <Code>{page}</Code> (typ het in de adresbalk) en zet <strong>Ontwikkelaarsmodus</strong> aan.
        </li>
        <li>
          Klik <strong>Uitgepakte extensie laden</strong> en kies de map <Code>vaultx-invuller</Code>.
        </li>
        <li>Maak VaultX Invuller vast in de werkbalk (puzzelstukje, punaise) en meld je aan met je kluis.</li>
      </ol>
      <p className="small muted">
        Bijwerken: pak de nieuwe zip uit over dezelfde map en klik op ↻ bij VaultX Invuller in {page}. Je blijft
        aangemeld. Een nieuwe map gebruiken kan ook, maar dan meld je je opnieuw aan.
      </p>
    </>
  );
}

function FirefoxSteps({ pkg, signed }: { pkg: InvullerPackages; signed: BrowserExtensionsOut["firefox_signed"] }) {
  const signedCurrent = signed && signed.version === pkg.version;
  return (
    <>
      {signed ? (
        <>
          <p>
            <a className={`btn ${signedCurrent ? "btn-primary" : ""}`} href={SIGNED_XPI}>
              Installeren in Firefox, LibreWolf of Zen ({signed.version}, ondertekend door Mozilla)
            </a>
          </p>
          <Checksums entries={[{ file: `vaultx-invuller-${signed.version}-firefox.xpi`, sha256: signed.sha256 }]} />
          <p className="small muted">
            Eén klik: Firefox vraagt eerst of deze site extensies mag installeren (Toestaan) en toont dan wat de
            extensie mag. Bijwerken gaat op dezelfde manier.
            {!signedCurrent &&
              ` De ondertekende versie is ${signed.version}; de nieuwste is ${pkg.version} (nog niet ondertekend).`}
          </p>
        </>
      ) : (
        <p className="small muted">
          Er is nog geen door Mozilla ondertekende versie in VaultX. Gewone Firefox en Zen installeren enkel
          ondertekende extensies blijvend; een beheerder kan ze hieronder opladen.
        </p>
      )}
      {!signedCurrent && (
        <>
          <p>
            <a className={`btn ${signed ? "" : "btn-primary"}`} href={`/extensies/${pkg.files.firefox}`} download>
              Download voor Firefox ({pkg.version}, niet ondertekend)
            </a>
          </p>
          <Checksums entries={[{ file: pkg.files.firefox, sha256: pkg.sha256.firefox }]} />
          <ul className="steps small">
            <li>
              <strong>Even testen</strong> (elke Firefox, ook Zen): open{" "}
              <Code>about:debugging#/runtime/this-firefox</Code>, klik <strong>Tijdelijke add-on laden</strong> en kies
              het .xpi-bestand. Weg na een herstart.
            </li>
            <li>
              <strong>Blijvend in LibreWolf, Firefox Developer Edition, Nightly of ESR</strong>: zet in{" "}
              <Code>about:config</Code> <Code>xpinstall.signatures.required</Code> op <Code>false</Code>, open dan{" "}
              <Code>about:addons</Code>, tandwiel, <strong>Add-on installeren via bestand</strong>.
            </li>
            <li>
              <strong>Blijvend in gewone Firefox en Zen</strong>: enkel met de ondertekende versie (hierboven, zodra een
              beheerder ze opliet).
            </li>
          </ul>
        </>
      )}
      <p className="small muted">Firefox {pkg.firefox_min_version.replace(/\.0$/, "")} of nieuwer.</p>
    </>
  );
}

function StateBadge({ state, available }: { state: ReturnType<typeof installState>; available?: string }) {
  switch (state) {
    case "onbekend":
      return <Badge>bezig met zoeken…</Badge>;
    case "niet-gevonden":
      return <Badge tone="info">niet gevonden</Badge>;
    case "update":
      return <Badge tone="warn">update naar {available}</Badge>;
    case "nieuwer":
      return <Badge tone="info">nieuwer dan VaultX aanbiedt</Badge>;
    default:
      return <Badge tone="good">actueel</Badge>;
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
    <Card title="Ondertekende Firefox-versie (beheerder)">
      {s ? (
        <dl className="kv">
          <dt>Versie</dt>
          <dd>{s.version}</dd>
          <dt>Opgeladen</dt>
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
        <Empty>Nog geen ondertekende versie.</Empty>
      )}
      <p className="small">
        {t("extensions.signed.channel")} <Code>{data.updates_url}</Code>
      </p>
      <p className="small muted">
        Mozilla ondertekent gratis en zonder dat de extensie openbaar wordt ("unlisted"). Maak een API-sleutel op
        addons.mozilla.org (Tools, Manage API Keys) en draai in een map met de uitgepakte Firefox-XPI{" "}
        <Code>npx web-ext sign --channel=unlisted --api-key=… --api-secret=…</Code>, of start de GitHub-workflow{" "}
        <em>Invuller ondertekenen voor Firefox</em> (met de sleutel als repository-secrets). Laad het ondertekende .xpi
        hier op; VaultX controleert dat het VaultX Invuller is ({data.firefox_id}) en dat Mozilla tekende.
      </p>
      <div className="row wrap">
        <label className="btn">
          {upload.isPending ? "Bezig…" : "Ondertekend .xpi opladen"}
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
            Weghalen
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
      <PageHeader
        title="Browserextensies"
        subtitle="VaultX Invuller vult je logins in, ontgrendelt met Authentik en synct je bladwijzers en instellingen (VaultX-profiel). Eén extensie voor Chrome, Edge en Firefox."
      />
      <ErrorBox error={pkg.error} />
      <ErrorBox error={signed.error} />
      <div className="grid-2">
        <Card title="Deze browser">
          <dl className="kv">
            <dt>Browser</dt>
            <dd>{browser.name}</dd>
            <dt>Geïnstalleerd</dt>
            <dd>
              {installed.version ?? "—"} <StateBadge state={state} available={available} />
            </dd>
            <dt>Beschikbaar</dt>
            <dd>{available ?? "—"}</dd>
            {installed.version && (
              <>
                <dt>VaultX-profiel</dt>
                <dd>
                  {installed.profileOn ? "aan in deze browser" : "uit (aanzetten in het venster van de extensie)"}
                </dd>
              </>
            )}
          </dl>
          {state === "niet-gevonden" && (
            <p className="small muted">
              Niet gevonden: de extensie staat niet in deze browser, is ouder dan 0.5.0, of is ingesteld op een ander
              VaultX-adres dan {window.location.origin}.
            </p>
          )}
          {pkg.data && browser.family === "chromium" && <ChromiumSteps pkg={pkg.data} browser={browser} />}
          {pkg.data && browser.family === "firefox" && signed.data && (
            <FirefoxSteps pkg={pkg.data} signed={signed.data.firefox_signed} />
          )}
          {browser.family === "anders" && (
            <p className="small">VaultX Invuller werkt in Chrome, Edge, Chromium, Brave, Firefox, LibreWolf en Zen.</p>
          )}
        </Card>
        <Card title={browser.family === "anders" ? "Downloads" : "Andere browsers"}>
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
      <Card title={`Je browsers met VaultX Invuller (${devices.length})`}>
        {devices.length === 0 ? (
          <Empty>
            Nog geen browser aangemeld met VaultX Invuller 0.5.0 of nieuwer (oudere versies melden hun versie niet).
          </Empty>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Apparaat</th>
                <th>Soort</th>
                <th>Versie</th>
                <th>Laatst gezien</th>
              </tr>
            </thead>
            <tbody>
              {devices.map((d) => (
                <tr key={d.id}>
                  <td>{d.name}</td>
                  <td>{d.browser}</td>
                  <td>
                    {d.version ?? "?"} {d.update && <Badge tone="warn">update naar {available}</Badge>}
                  </td>
                  <td>{formatDate(d.lastSeen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="small muted">
          De extensie meldt zelf ook in haar venster wanneer VaultX een nieuwere versie aanbiedt. Intrekken kan op Mijn
          kluis, bij de apparaten.
        </p>
      </Card>
      {me?.is_admin && signed.data && <SignedXpiCard data={signed.data} />}
      {me?.is_admin && pkg.data && <StoreCard pkg={pkg.data} />}
      <Card title="Automatisch installeren (beheerders)">
        <p className="small">
          Voor browsers die je zelf uitrolt, zoals straks de media-plugin Browser. Firefox (policies.json), met de
          ondertekende versie:
        </p>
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
          Chromium in een container: pak de zip uit en start <Code>chromium --load-extension=/opt/vaultx-invuller</Code>
          ; instellingen gaan via de policy <Code>3rdparty</Code> (zie docs/vaultx-profiel.md). Aanmelden doet een mens,
          één keer: er staat nergens een master password in een policy.
        </p>
      </Card>
    </>
  );
}
