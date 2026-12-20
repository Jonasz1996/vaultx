// Verloopoverzicht (plugin verloopoverzicht): alles wat verloopt op één pagina. De server kent van
// kluisitems enkel id en datum; de naam zoekt deze pagina op in de ontgrendelde webkluis.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate } from "../format";
import { EXPIRY_FIELD, useExpiryMarksSync } from "../vault/expiry";
import { useWebVault } from "../vault/webSession";
import { loadWebVault, SYNC_KEY } from "./VaultItems";
import { locale, t } from "../i18n";

export interface ExpiryRow {
  key: string;
  kind: "npm-certificaat" | "authentik-certificaat" | "authentik-token" | "api-sleutel" | "kluisitem" | "noodtoegang";
  label: string;
  name: string;
  detail: string;
  expires_at: string | null;
  days_left: number | null;
  status: "verlopen" | "dringend" | "binnenkort" | "ok" | "nooit";
  link: string;
  reminders: boolean;
  /** Herinneringen komen van ClusterForge (infra, rolverdeling van de meldingen). */
  reminders_by?: "clusterforge";
  cipher_id: string | null;
  source: "veld" | "kaart" | null;
}

export interface ExpiryOverview {
  items: ExpiryRow[];
  errors: string[];
  is_admin: boolean;
  reminders: boolean;
  vault_marks_updated_at: string | null;
}

const KEY = ["verloop"];

const STATUS: Record<ExpiryRow["status"], { label: string; tone: "bad" | "warn" | "info" | "good" | "neutral" }> = {
  verlopen: { get label() { return t("ui.verloop.expired"); }, tone: "bad" },
  dringend: { get label() { return t("ui.verloop.within7Days"); }, tone: "warn" },
  binnenkort: { get label() { return t("ui.verloop.within30Days"); }, tone: "info" },
  ok: { get label() { return t("ui.verloop.fine"); }, tone: "good" },
  nooit: { get label() { return t("ui.verloop.doesnTExpire"); }, tone: "neutral" },
};


function when(row: ExpiryRow): string {
  if (!row.expires_at || row.days_left === null) return "—";
  const day = new Intl.DateTimeFormat(locale() === "nl" ? "nl-BE" : locale(), { dateStyle: "medium" }).format(new Date(row.expires_at));
  if (row.days_left <= 0) return `${day} (${row.kind === "noodtoegang" ? t("ui.verloop.open") : t("ui.verloop.expired")})`;
  return `${day} (${t("ui.verloop.daysLeft", { count: row.days_left })})`;
}

/** Noodtoegang verloopt niet maar gaat open: andere woorden bij dezelfde kleuren. */
function statusOf(row: ExpiryRow): { label: string; tone: "bad" | "warn" | "info" | "good" | "neutral" } {
  const st = STATUS[row.status];
  if (row.kind !== "noodtoegang") return st;
  if (row.status === "verlopen") return { ...st, label: t("ui.verloop.open") };
  return { ...st, label: row.status === "dringend" || row.status === "binnenkort" ? t("ui.verloop.opens") : t("ui.verloop.waiting") };
}

export function VerloopPage() {
  const qc = useQueryClient();
  const data = useQuery({ queryKey: KEY, queryFn: () => api.get<ExpiryOverview>("/api/v1/verloop") });
  const { key, request } = useWebVault();
  const vault = useQuery({
    queryKey: SYNC_KEY,
    queryFn: () => loadWebVault(request, key!),
    enabled: Boolean(key),
    staleTime: 30_000,
  });
  // Met de kluis open: meteen de vervaldata doorgeven (enkel id en datum) en daarna opnieuw tonen.
  useExpiryMarksSync(vault.data?.items, () => void qc.invalidateQueries({ queryKey: KEY }));
  const names = vault.data ? new Map(vault.data.items.map((i) => [i.id, i.name])) : null;
  const d = data.data;
  const rows = d?.items ?? [];
  const soon = rows.filter((r) => r.status === "verlopen" || r.status === "dringend").length;

  return (
    <>
      <PageHeader
        title={t("ui.verloop.expiryOverview")}
        subtitle={t("ui.verloop.everythingThatExpiresCertificatesVaultx")}
        actions={
          <button
            className="btn"
            disabled={data.isFetching}
            onClick={() => void qc.fetchQuery({ queryKey: KEY, queryFn: () => api.get<ExpiryOverview>("/api/v1/verloop", { vernieuwen: true }) })}
          >
            {data.isFetching ? t("ui.verloop.checking") : t("ui.verloop.checkAgain")}
          </button>
        }
      />
      {data.isLoading && <Loading />}
      <ErrorBox error={data.error} />
      {d && d.errors.length > 0 && (
        <div className="warn-box small">
          {t("ui.verloop.notEverythingCouldBeRead")}
          <ul>
            {d.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {d && d.is_admin && !d.reminders && (
        <div className="info-box small">
          {t("ui.verloop.remindersGoThroughNtfyAnd")}{" "}
          <Link to="/instellingen/integraties">{t("ui.verloop.integrationsNotificationsNtfy")}</Link>.
        </div>
      )}
      {d && !d.is_admin && (
        <p className="small muted">
          {t("ui.verloop.youSeeYourOwnApi")}
        </p>
      )}
      {!key && (
        <div className="info-box small">
          {t("ui.verloop.vaultItemsUnlockYourVault")} <Link to="/vault">{t("ui.verloop.myVault")}</Link> {t("ui.verloop.toSeeTheirNamesAnd")} <code>{EXPIRY_FIELD}</code> {t("ui.verloop.eG20270331")}
        </div>
      )}
      {d && (
        <Card title={t("ui.verloop.everythingRowscountWord", { rowsCount: rows.length, word: soon > 0 ? t("ui.verloop.ofWhichSoonWithin7", { soon }) : "" })}>
          {rows.length === 0 ? (
            <Empty>{t("ui.verloop.nothingThatExpires")}</Empty>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>{t("ui.verloop.expires")}</th>
                  <th>{t("ui.verloop.what")}</th>
                  <th>Status</th>
                  <th>{t("ui.verloop.explanation")}</th>
                  <th>
                    <span className="sr-only">{t("ui.verloop.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const st = statusOf(r);
                  const name =
                    r.kind === "kluisitem"
                      ? (r.cipher_id && names?.get(r.cipher_id)) || t("ui.verloop.vaultLocked")
                      : r.name;
                  return (
                    <tr key={r.key}>
                      <td>{when(r)}</td>
                      <td>
                        <div>{r.label}</div>
                        {name && <div className="small">{name}</div>}
                        {r.kind === "kluisitem" && (
                          <div className="small muted">{r.source === "kaart" ? t("ui.verloop.expiryDateOfTheCard") : EXPIRY_FIELD}</div>
                        )}
                      </td>
                      <td>
                        <Badge tone={st.tone}>{st.label}</Badge>
                        {!r.reminders && r.expires_at && (
                          <div className="small muted">
                            {r.reminders_by === "clusterforge" ? t("ui.verloop.reportedByClusterforge") : t("ui.verloop.noReminders")}
                          </div>
                        )}
                      </td>
                      <td className="small">{r.kind === "kluisitem" ? t("ui.verloop.anItemInYourVault") : r.detail}</td>
                      <td>
                        {r.link !== "/verloop" && (
                          <Link className="btn btn-ghost" to={r.link}>
                            {t("ui.verloop.open")}
                          </Link>
                        )}
                        {r.kind === "kluisitem" && (
                          <Link className="btn btn-ghost" to="/vault">
                            {t("ui.verloop.myVault")}
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
      )}
      {d?.vault_marks_updated_at && (
        <p className="small muted">{t("ui.verloop.expiryDatesOfYourVault")} {formatDate(d.vault_marks_updated_at)}.</p>
      )}
    </>
  );
}
