/**
 * Staan al je apps in de kluis? (backlog 50): apps uit ClusterForge en de catalogus naast je
 * kluisitems. Met de plugin Wachtwoordgezondheid ook per app of het wachtwoord zwak, hergebruikt of
 * gelekt is (backlog 117); dat rekent de browser uit, de server ziet geen wachtwoorden.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import { labels, useT } from "../i18n";
import { coverage, type AppCoverage, type VaultApp } from "./appCoverage";
import { problemsOf, type HealthReport } from "./health";
import { ProblemBadges } from "./healthBadges";
import type { ItemView } from "./items";

export const VAULT_APPS_KEY = ["webvault", "apps"];

export function useVaultApps() {
  return useQuery({
    queryKey: VAULT_APPS_KEY,
    queryFn: () => api.get<{ apps: VaultApp[]; clusterforge_synced_at: string | null }>("/api/v1/me/vault/apps"),
    staleTime: 60_000,
  });
}

// Vertaald bij het lezen; "unknown" heeft geen label.
const LOGIN_LABEL = labels("items.appsDialog.login", ["app", "sso", "none"]) as Partial<Record<VaultApp["login"], string>>;

export function AppsDialog({
  items,
  health,
  leaks = null,
  onCreate,
  onOpen,
  onClose,
}: {
  items: ItemView[];
  /** Enkel als de plugin Wachtwoordgezondheid aan staat. */
  health?: HealthReport;
  leaks?: Map<string, number> | null;
  onCreate: (app: VaultApp) => void;
  onOpen: (item: ItemView) => void;
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const apps = useVaultApps();
  const rows = useMemo(() => coverage(apps.data?.apps ?? [], items), [apps.data, items]);
  const mark = useMutation({
    mutationFn: ({ key, noLogin }: { key: string; noLogin: boolean }) =>
      api.put("/api/v1/me/vault/apps/mark", { key, no_login: noLogin }),
    onSuccess: () => qc.invalidateQueries({ queryKey: VAULT_APPS_KEY }),
  });
  const missing = rows.filter((r) => r.status === "missing");
  const problems = (i: ItemView) => (health ? problemsOf(i.id, health, leaks) : []);
  const unhealthy = (r: AppCoverage) => r.items.some((i) => problems(i).length > 0);
  // Apps met een zwak, hergebruikt of gelekt wachtwoord eerst.
  const covered = rows
    .filter((r) => r.status === "covered")
    .sort((a, b) => Number(unhealthy(b)) - Number(unhealthy(a)));
  const atRisk = covered.filter(unhealthy);
  const noLogin = rows.filter((r) => r.status === "no_login");

  const where = (a: VaultApp) => (
    <span className="small muted">
      {" "}
      {a.url}
      {a.group && ` · ${a.group}`}
      {LOGIN_LABEL[a.login] && ` · ${LOGIN_LABEL[a.login]}`}
      {a.source === "catalog" && t("items.appsDialog.catalog")}
    </span>
  );

  const row = (r: AppCoverage) => (
    <li key={r.app.key} className="wv-app-row">
      <div>
        <strong>{r.app.name}</strong>
        {where(r.app)}
      </div>
      <div className="row">
        {r.status === "missing" && (
          <>
            <button className="btn btn-primary" onClick={() => onCreate(r.app)}>
              {t("items.appsDialog.createItem")}
            </button>
            <button
              className="btn btn-ghost"
              disabled={mark.isPending}
              onClick={() => mark.mutate({ key: r.app.key, noLogin: true })}
              aria-label={t("items.appsDialog.noLoginOf", { name: r.app.name })}
            >
              {t("items.appsDialog.noLogin")}
            </button>
          </>
        )}
        {r.status === "covered" &&
          r.items.map((i) => (
            <span key={i.id} className="row">
              <button className="btn btn-ghost" onClick={() => onOpen(i)}>
                {i.name}
              </button>
              <ProblemBadges problems={problems(i)} />
            </span>
          ))}
        {r.status === "no_login" &&
          (r.app.marked ? (
            <button
              className="btn btn-ghost"
              disabled={mark.isPending}
              onClick={() => mark.mutate({ key: r.app.key, noLogin: false })}
              aria-label={t("items.appsDialog.hasLoginOf", { name: r.app.name })}
            >
              {t("items.appsDialog.hasLogin")}
            </button>
          ) : (
            <Badge title={t("items.appsDialog.reportedBy")}>{t("items.appsDialog.noLoginLower")}</Badge>
          ))}
      </div>
    </li>
  );

  return (
    <Modal title={t("items.appsDialog.title")} open onClose={onClose}>
      {apps.isLoading ? (
        <Loading />
      ) : apps.error ? (
        <ErrorBox error={apps.error} />
      ) : rows.length === 0 ? (
        <Empty>
          {t("items.appsDialog.emptyBefore")}{" "}<code>docs/clusterforge.md</code>{t("items.appsDialog.emptyAfter")}
        </Empty>
      ) : (
        <div className="form">
          <p className="small">
            {t("items.appsDialog.covered", { length: covered.length, length2: rows.length - noLogin.length })}
            {apps.data?.clusterforge_synced_at &&
              t("items.appsDialog.syncedAt", { date: formatDate(apps.data.clusterforge_synced_at) })}{" "}{t("items.appsDialog.countsWhen")}
          </p>
          {health && covered.length > 0 && (
            <p className="small">
              {atRisk.length === 0
                ? t("items.appsDialog.noRisk")
                : atRisk.length === 1
                  ? t("items.appsDialog.riskOne", { length: covered.length })
                  : t("items.appsDialog.riskMany", { length: atRisk.length, length2: covered.length })}
              {!leaks && t("items.appsDialog.notChecked")}
            </p>
          )}
          <ErrorBox error={mark.error} />
          {missing.length > 0 && (
            <section aria-label={t("items.appsDialog.missing")}>
              <h3>{t("items.appsDialog.missingN", { length: missing.length })}</h3>
              <ul className="wv-app-list">{missing.map(row)}</ul>
            </section>
          )}
          {covered.length > 0 && (
            <section aria-label={t("items.appsDialog.inVault")}>
              <h3>{t("items.appsDialog.inVaultN", { length: covered.length })}</h3>
              <ul className="wv-app-list">{covered.map(row)}</ul>
            </section>
          )}
          {noLogin.length > 0 && (
            <section aria-label={t("items.appsDialog.noLogin")}>
              <h3>{t("items.appsDialog.noLoginN", { length: noLogin.length })}</h3>
              <ul className="wv-app-list">{noLogin.map(row)}</ul>
            </section>
          )}
        </div>
      )}
    </Modal>
  );
}
