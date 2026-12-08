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

const LOGIN_LABEL: Record<VaultApp["login"], string> = {
  app: "eigen login",
  sso: "via Authentik",
  none: "geen login",
  unknown: "",
};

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
      {a.source === "catalog" && " · catalogus"}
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
              Item maken
            </button>
            <button
              className="btn btn-ghost"
              disabled={mark.isPending}
              onClick={() => mark.mutate({ key: r.app.key, noLogin: true })}
              aria-label={`${r.app.name}: geen login`}
            >
              Geen login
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
              aria-label={`${r.app.name}: heeft toch een login`}
            >
              Heeft toch een login
            </button>
          ) : (
            <Badge title="Zo doorgegeven door ClusterForge of de catalogus">geen login</Badge>
          ))}
      </div>
    </li>
  );

  return (
    <Modal title="Apps in je kluis" open onClose={onClose}>
      {apps.isLoading ? (
        <Loading />
      ) : apps.error ? (
        <ErrorBox error={apps.error} />
      ) : rows.length === 0 ? (
        <Empty>
          Nog geen apps bekend. Laat ClusterForge zijn apps doorgeven (zie <code>docs/clusterforge.md</code>) of vul de
          catalogus via de NPM-koppeling.
        </Empty>
      ) : (
        <div className="form">
          <p className="small">
            {covered.length} van {rows.length - noLogin.length} apps met een login staan in je kluis.
            {apps.data?.clusterforge_synced_at &&
              ` ClusterForge gaf de lijst laatst door op ${formatDate(apps.data.clusterforge_synced_at)}.`}{" "}
            Een item telt als het een adres met dezelfde host en poort heeft; dan vult de Invuller het daar ook in.
          </p>
          {health && covered.length > 0 && (
            <p className="small">
              {atRisk.length === 0
                ? "Geen enkele app in je kluis heeft een zwak, hergebruikt of gelekt wachtwoord."
                : atRisk.length === 1
                  ? `1 van de ${covered.length} apps in je kluis heeft een zwak, hergebruikt of gelekt wachtwoord; die staat bovenaan.`
                  : `${atRisk.length} van de ${covered.length} apps in je kluis hebben een zwak, hergebruikt of gelekt wachtwoord; die staan bovenaan.`}
              {!leaks && " Gelekte wachtwoorden zijn nog niet gecontroleerd."}
            </p>
          )}
          <ErrorBox error={mark.error} />
          {missing.length > 0 && (
            <section aria-label="Ontbreekt in je kluis">
              <h3>Ontbreekt ({missing.length})</h3>
              <ul className="wv-app-list">{missing.map(row)}</ul>
            </section>
          )}
          {covered.length > 0 && (
            <section aria-label="In je kluis">
              <h3>In je kluis ({covered.length})</h3>
              <ul className="wv-app-list">{covered.map(row)}</ul>
            </section>
          )}
          {noLogin.length > 0 && (
            <section aria-label="Geen login">
              <h3>Geen login ({noLogin.length})</h3>
              <ul className="wv-app-list">{noLogin.map(row)}</ul>
            </section>
          )}
        </div>
      )}
    </Modal>
  );
}
