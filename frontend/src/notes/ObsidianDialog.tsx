// Notities > ⋯ > Obsidian: de plugin VaultX Sync downloaden uit VaultX zelf (gebouwd samen met de
// webinterface, zie vite.config.ts) en de stappen om hem in een Obsidian-kluis te zetten. Zonder
// plugin: het commando vaultx-notes houdt een gewone map gelijk (backlog 115).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { Checksums, releaseFiles, useRelease } from "../components/downloads";
import { Badge, ErrorBox, Modal } from "../components/ui";
import { relative } from "../format";
import { t } from "../i18n";

const BASE = "/obsidian/vaultx-sync";

interface Manifest {
  version: string;
  minAppVersion?: string;
}

interface SyncDevice {
  id: string;
  name: string;
  client_version: string;
  last_seen_at: string;
  /** Laatste keer (24 uur) dat dit toestel te veel aanvragen stuurde. */
  throttled_at?: string | null;
  rate_per_minute?: number;
}

/** Het commando vaultx-notes meldt "<versie>-cli": zelfde versie als de plugin, uit dezelfde bron. */
export const isCli = (version: string) => version.endsWith("-cli");

/** -1, 0 of 1 voor versies als 0.2.0 (een achtervoegsel zoals -beta telt als ouder dan zonder). */
export function compareVersions(a: string, b: string): number {
  const parse = (v: string) => {
    const [core, pre = ""] = v.split(/-(.*)/s, 2);
    return {
      nums: core.split(".").map((n) => Number.parseInt(n, 10) || 0),
      pre,
    };
  };
  const x = parse(a);
  const y = parse(b);
  for (let i = 0; i < Math.max(x.nums.length, y.nums.length); i++) {
    const d = (x.nums[i] ?? 0) - (y.nums[i] ?? 0);
    if (d) return d < 0 ? -1 : 1;
  }
  if (x.pre === y.pre) return 0;
  if (!x.pre) return 1;
  if (!y.pre) return -1;
  return x.pre < y.pre ? -1 : 1;
}

export function ObsidianDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const manifest = useQuery({
    queryKey: ["obsidian-manifest"],
    queryFn: async () => {
      const r = await fetch(`${BASE}/manifest.json`, { cache: "no-cache" });
      const type = r.headers.get("content-type") ?? "";
      // Zonder gebouwde plugin geeft de server de webinterface (index.html) terug.
      if (!r.ok || !type.includes("json")) throw new Error(t("notesUi.obsidianDialog.notBuilt"));
      return (await r.json()) as Manifest;
    },
    enabled: open,
    retry: false,
    staleTime: 300_000,
  });
  const release = useRelease(BASE, open);
  const devices = useQuery({
    queryKey: ["obsidian-sync-devices"],
    queryFn: () => api.get<SyncDevice[]>("/api/v1/me/notes/sync-devices"),
    enabled: open,
    retry: false,
  });
  const qc = useQueryClient();
  // Afmelden = hetzelfde als bij Mijn kluis > apparaten (refresh token vervalt, met audit).
  const revoke = useMutation({
    mutationFn: (id: string) => api.post(`/api/v1/me/vault/devices/${id}/revoke`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["obsidian-sync-devices"] });
      void qc.invalidateQueries({ queryKey: ["vault"] });
    },
  });
  const latest = manifest.data?.version;
  return (
    <Modal title="Obsidian: VaultX Sync" open={open} onClose={onClose}>
      <p>
        {t("notesUi.obsidianDialog.useObsidianAsEditorWith")}
      </p>
      {manifest.isError ? (
        <p className="small">
          {t("notesUi.obsidianDialog.thisServerDidnTBuild")}{" "}
          <code>cd obsidian-plugin &amp;&amp; npm ci &amp;&amp; npm run build</code>.
        </p>
      ) : (
        <p className="row">
          <span>{t("notesUi.obsidianDialog.download")}</span>
          <a className="btn btn-primary" href={`${BASE}/main.js`} download="main.js">
            main.js
          </a>
          <a className="btn" href={`${BASE}/manifest.json`} download="manifest.json">
            manifest.json
          </a>
          {manifest.data && <span className="muted small">{t("notesUi.obsidianDialog.versionN", { n: manifest.data.version })}</span>}
        </p>
      )}
      <Checksums entries={releaseFiles(release.data, ["main.js", "manifest.json"])} />
      <ol className="small">
        <li>
          {t("notesUi.obsidianDialog.putBothFilesIn")} <code>{t("notesUi.obsidianDialog.yourVaultObsidianPluginsVaultx")}</code>.
        </li>
        <li>{t("notesUi.obsidianDialog.obsidianSettingsCommunityPluginsTurn")}</li>
        <li>
          {t("notesUi.obsidianDialog.vaultxSyncSettingsServer")} <code>{window.location.origin}</code> {t("notesUi.obsidianDialog.andYourEmailAddress")}
        </li>
        <li>{t("notesUi.obsidianDialog.unlockWithYourMasterPassword")}</li>
      </ol>
      <h3>{t("notesUi.obsidianDialog.withoutThePluginANormal")}</h3>
      <p className="small">
        {t("notesUi.obsidianDialog.theCommand")} <strong>vaultx-notes</strong> {t("notesUi.obsidianDialog.keepsAFolderWithMarkdown")}
      </p>
      {!manifest.isError && (
        <p className="row">
          <span>{t("notesUi.obsidianDialog.download")}</span>
          <a className="btn" href={`${BASE}/vaultx-notes.mjs`} download="vaultx-notes.mjs">
            vaultx-notes.mjs
          </a>
        </p>
      )}
      <Checksums entries={releaseFiles(release.data, ["vaultx-notes.mjs"])} />
      <pre className="command small mono">
        {t("notesUi.obsidianDialog.nodeVaultxNotesMjsSync")} {window.location.origin} {t("notesUi.obsidianDialog.emailYouExampleCom")}
      </pre>
      <p className="muted small">
        {t("notesUi.obsidianDialog.theFirstTimeItAsks")} <code>--watch</code>{" "}
        {t("notesUi.obsidianDialog.itKeepsRunning")} <code>--help</code> {t("notesUi.obsidianDialog.showsAllOptionsTheFolder")}
      </p>
      <h3>{t("notesUi.obsidianDialog.yourDevices")}</h3>
      {devices.data && devices.data.length > 0 ? (
        <div className="table-wrap">
          <table className="small">
            <thead>
              <tr>
                <th scope="col">{t("notesUi.obsidianDialog.device")}</th>
                <th scope="col">{t("notesUi.obsidianDialog.version")}</th>
                <th scope="col">{t("notesUi.obsidianDialog.lastSeen")}</th>
                <th scope="col">
                  <span className="sr-only">{t("notesUi.obsidianDialog.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {devices.data.map((d) => (
                <tr key={d.id}>
                  <td>
                    {d.name}
                    {isCli(d.client_version) && (
                      <>
                        {" "}
                        <Badge tone="info">vaultx-notes</Badge>
                      </>
                    )}
                  </td>
                  <td>
                    <code>{d.client_version}</code>{" "}
                    {latest &&
                      (compareVersions(d.client_version.replace(/-cli$/, ""), latest) < 0 ? (
                        <Badge tone="warn" title={t("notesUi.obsidianDialog.versionLatestIsReadyTo", { latest })}>
                          {t("notesUi.obsidianDialog.newerVersion")} {latest}
                        </Badge>
                      ) : (
                        <Badge tone="good">{t("notesUi.obsidianDialog.upToDate")}</Badge>
                      ))}
                  </td>
                  <td>
                    {relative(d.last_seen_at)}
                    {d.throttled_at && (
                      <>
                        {" "}
                        <Badge
                          tone="warn"
                          title={t("notesUi.obsidianDialog.thisDeviceSentTooMany")}
                        >
                          {t("notesUi.obsidianDialog.tooManyRequests")} {relative(d.throttled_at)}
                        </Badge>
                      </>
                    )}
                  </td>
                  <td className="right">
                    <button
                      className="btn btn-ghost btn-danger-text"
                      onClick={() => revoke.mutate(d.id)}
                      disabled={revoke.isPending}
                      aria-label={t("notesUi.obsidianDialog.signOutName", { name: d.name })}
                    >
                      {t("notesUi.obsidianDialog.signOut")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!!devices.data[0]?.rate_per_minute && (
            <p className="muted small">
              {t("notesUi.obsidianDialog.everyDeviceMaySendAt")} {devices.data[0].rate_per_minute} {t("notesUi.obsidianDialog.requestsPerMinuteAboveThat")}
            </p>
          )}
          <ErrorBox error={revoke.error} />
        </div>
      ) : (
        <p className="muted small">
          {devices.isError
            ? t("notesUi.obsidianDialog.couldnTFetchTheDevices")
            : t("notesUi.obsidianDialog.noDeviceWithVaultxSync")}
        </p>
      )}
      <p className="muted small">
        {t("notesUi.obsidianDialog.moreExplanation")} <code>docs/obsidian.md</code>{t("notesUi.obsidianDialog.youInstallANewVersion")}
      </p>
    </Modal>
  );
}
