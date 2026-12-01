/** Staan al je apps in de kluis? (backlog 50): apps uit ClusterForge en de catalogus naast je kluisitems. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import { coverage, type AppCoverage, type VaultApp } from "./appCoverage";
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
  onCreate,
  onOpen,
  onClose,
}: {
  items: ItemView[];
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
  const covered = rows.filter((r) => r.status === "covered");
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
            <button key={i.id} className="btn btn-ghost" onClick={() => onOpen(i)}>
              {i.name}
            </button>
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
