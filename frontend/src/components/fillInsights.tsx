import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { relative } from "../format";
import { loadWebVault, SYNC_KEY } from "../pages/VaultItems";
import type { ItemView } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { Badge, Card, Empty, ErrorBox, Stat } from "./ui";
import { useT } from "../i18n";

interface FillItem {
  item_id: string;
  host: string;
  fills: number;
  failures: number;
  last_fill_at: string | null;
  last_failure_at: string | null;
  /** Aangemeld met een passkey uit dit item (plugin passkeys; oudere servers sturen dit niet). */
  passkeys?: number;
  last_passkey_at?: string | null;
}

interface FillInsights {
  days: number;
  fills: number;
  failures: number;
  passkeys?: number;
  items: FillItem[];
}

/** Het laatste gebruik: invullen of een passkey. */
function lastUse(r: FillItem): string | null {
  const all = [r.last_fill_at, r.last_passkey_at].filter((x): x is string => Boolean(x));
  return all.sort().at(-1) ?? null;
}

/** Zoals de extensie: een adres zonder schema geldt als https. */
function scheme(uri: string): string | null {
  const u = uri.trim();
  if (!u) return null;
  const m = /^([a-z][a-z0-9+.-]*):\/\//i.exec(u);
  return m ? m[1].toLowerCase() : "https";
}

/** Login-items die de extensie nooit (veilig) kan invullen: zonder adres, of enkel via http. */
export function uriProblems(items: ItemView[]) {
  const logins = items.filter((i) => i.type === 1 && !i.deletedDate);
  const noUri: ItemView[] = [];
  const httpOnly: ItemView[] = [];
  for (const i of logins) {
    const schemes = i.login.uris.map((u) => scheme(u.uri)).filter((s): s is string => s !== null);
    const web = schemes.filter((s) => s === "http" || s === "https");
    if (!web.length) noUri.push(i);
    else if (web.every((s) => s === "http")) httpOnly.push(i);
  }
  return { noUri, httpOnly };
}

/** Mijn kluis: wat VaultX Invuller invulde, mislukte logins, en items zonder (veilig) adres. */
export function FillInsightCard() {
  const t = useT();
  const insights = useQuery({
    queryKey: ["fill-insights"],
    queryFn: () => api.get<FillInsights>("/api/v1/vault/fill-insights"),
  });
  const { key, request } = useWebVault();
  // Namen en adressen staan enkel versleuteld op de server: die toont enkel een open webkluis.
  const vault = useQuery({
    queryKey: SYNC_KEY,
    queryFn: () => loadWebVault(request, key!),
    enabled: Boolean(key),
    staleTime: 30_000,
  });
  const d = insights.data;
  if (!d) return <ErrorBox error={insights.error} />;
  const names = new Map((vault.data?.items ?? []).map((i) => [i.id, i.name]));
  const problems = vault.data ? uriProblems(vault.data.items) : null;
  const failed = d.items.filter((r) => r.failures > 0);
  const name = (id: string) => names.get(id) ?? <span className="muted small mono">{id.slice(0, 8)}…</span>;

  return (
    <Card title={t("myvault.fillInsightCard.vaultxInvuller")}>
      <div className="stats">
        <Stat label={t("myvault.fillInsightCard.fills", { days: d.days })} value={d.fills} />
        <Stat label={t("myvault.fillInsightCard.failedLogins")} value={d.failures} />
        <Stat label={t("myvault.fillInsightCard.itemsFilled")} value={new Set(d.items.filter((r) => r.fills).map((r) => r.item_id)).size} />
        {(d.passkeys ?? 0) > 0 && <Stat label={t("myvault.fillInsightCard.passkeySignIns")} value={d.passkeys ?? 0} />}
      </div>
      {!key && (
        <p className="muted small">
          {t("myvault.fillInsightCard.privacy")}{" "}
          <Link to="/vault">{t("myvault.fillInsightCard.openVault")}</Link>{" "}{t("myvault.fillInsightCard.openVaultAfter")}
        </p>
      )}
      {failed.length > 0 && (
        <div className="info-box small" role="alert">
          <strong>{t("myvault.fillInsightCard.failedTitle")}</strong>{t("myvault.fillInsightCard.failedQuestion")}{" "}
          {failed.map((r, n) => (
            <span key={`${r.item_id}-${r.host}`}>
              {n > 0 && ", "}
              {name(r.item_id)} {t("myvault.fillInsightCard.onHost", { host: r.host })}
            </span>
          ))}
          {t("myvault.fillInsightCard.failedAfter")}
        </div>
      )}
      {!d.items.length ? (
        <Empty>{t("myvault.fillInsightCard.nothing", { days: d.days })}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("myvault.fillInsightCard.item")}</th>
                <th>{t("myvault.fillInsightCard.host")}</th>
                <th>{t("myvault.fillInsightCard.filled")}</th>
                <th>{t("myvault.fillInsightCard.last")}</th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((r) => (
                <tr key={`${r.item_id}-${r.host}`}>
                  <td>{name(r.item_id)}</td>
                  <td className="mono small">{r.host}</td>
                  <td>
                    {r.fills}× {r.failures > 0 && <Badge tone="bad">{t("myvault.fillInsightCard.failures", { failures: r.failures })}</Badge>}{" "}
                    {(r.passkeys ?? 0) > 0 && <Badge tone="neutral">{t("myvault.fillInsightCard.passkeys", { passkeys: r.passkeys ?? 0 })}</Badge>}
                  </td>
                  <td>{lastUse(r) ? relative(lastUse(r)!) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {problems && (problems.noUri.length > 0 || problems.httpOnly.length > 0) && (
        <>
          <h3>{t("myvault.fillInsightCard.attention")}</h3>
          {problems.noUri.length > 0 && (
            <p className="small">
              <Badge tone="warn">{t("myvault.fillInsightCard.noAddress")}</Badge> {problems.noUri.map((i) => i.name).join(", ")}
            </p>
          )}
          {problems.httpOnly.length > 0 && (
            <p className="small">
              <Badge tone="warn">{t("myvault.fillInsightCard.httpOnly")}</Badge> {problems.httpOnly.map((i) => i.name).join(", ")}{" "}
              <span className="muted">{t("myvault.fillInsightCard.httpHint")}</span>
            </p>
          )}
        </>
      )}
      {problems && !problems.noUri.length && !problems.httpOnly.length && (
        <p className="muted small">{t("myvault.fillInsightCard.allHttps")}</p>
      )}
    </Card>
  );
}
