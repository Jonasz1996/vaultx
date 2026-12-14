import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { usePluginOn } from "../api/hooks";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Stat } from "../components/ui";
import { formatDate, relative } from "../format";
import { t as translate, useT } from "../i18n";

export interface VaultAccountRow {
  user_id: string;
  name: string;
  email: string | null;
  is_active: boolean;
  has_vault: boolean;
  vault_email: string | null;
  created_at: string | null;
  kdf: string | null;
  kdf_weak: boolean;
  totp: boolean;
  security_keys: number;
  /** Passkeys die de kluis openen zonder master password (plugin kluis-passkey). */
  unlock_passkeys: number;
  devices: number;
  last_sync_at: string | null;
  items: number;
  trashed: number;
  sends: number;
  shared_vaults: number;
  emergency_contacts: number;
  api_key: boolean;
  locked_until: string | null;
}

interface VaultAdminPage {
  items: VaultAccountRow[];
  total: number;
  limit: number;
  offset: number;
  totals: { users: number; vaults: number; with_2fa: number; without_2fa: number; with_unlock_passkey: number };
}

const PAGE = 100;

/** Tweestapsverificatie van een kluis in woorden, voor de badge. */
export function twoFactorLabel(r: Pick<VaultAccountRow, "totp" | "security_keys">): string | null {
  const parts: string[] = [];
  if (r.totp) parts.push(translate("vaults.twoFa.app"));
  if (r.security_keys > 0) parts.push(translate("vaults.twoFa.keys", { count: r.security_keys }));
  return parts.length ? parts.join(" + ") : null;
}

/** Passkeys om de kluis te ontgrendelen in woorden (backlog 274); nooit hun namen. */
export function unlockLabel(count: number): string | null {
  if (count <= 0) return null;
  return translate("vaults.unlock", { count });
}

export function VaultsPage() {
  const t = useT();
  const [q, setQ] = useState("");
  const [onlyVault, setOnlyVault] = useState(true);
  const [offset, setOffset] = useState(0);
  const unlockOn = usePluginOn("kluis-passkey");
  const { data, error, isLoading } = useQuery({
    queryKey: ["admin-vaults", q, onlyVault, offset],
    queryFn: () =>
      api.get<VaultAdminPage>("/api/v1/admin/vaults", { q, only_vault: onlyVault, limit: PAGE, offset }),
    placeholderData: keepPreviousData,
  });
  const totals = data?.totals;
  return (
    <>
      <PageHeader
        title={t("vaults.title")}
        subtitle={t("vaults.subtitle")}
      />
      {totals && (
        <div className="stats">
          <Stat label={t("vaults.stats.users")} value={totals.users} />
          <Stat label={t("vaults.stats.vaults")} value={totals.vaults} />
          <Stat label={t("vaults.stats.with2fa")} value={totals.with_2fa} />
          <Stat label={t("vaults.stats.without2fa")} value={totals.without_2fa} />
          {(unlockOn || totals.with_unlock_passkey > 0) && (
            <Stat
              label={t("vaults.stats.withUnlock")}
              value={totals.with_unlock_passkey}
              hint={unlockOn ? undefined : t("vaults.stats.pluginOff")}
            />
          )}
        </div>
      )}
      <Card
        actions={
          <>
            <label className="check">
              <input
                type="checkbox"
                checked={onlyVault}
                onChange={(e) => {
                  setOnlyVault(e.target.checked);
                  setOffset(0);
                }}
              />{" "}
              {t("vaults.onlyVault")}
            </label>
            <input
              className="search"
              placeholder={t("common.search")}
              aria-label={t("common.searchLabel")}
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setOffset(0);
              }}
            />
          </>
        }
      >
        <ErrorBox error={error} />
        {isLoading ? (
          <Loading />
        ) : !data?.items.length ? (
          <Empty>{t("vaults.empty")}</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("vaults.columns.user")}</th>
                  <th>{t("vaults.columns.vault")}</th>
                  <th>{t("vaults.columns.twoFa")}</th>
                  <th>{t("vaults.columns.devices")}</th>
                  <th>{t("vaults.columns.lastSync")}</th>
                  <th>{t("vaults.columns.items")}</th>
                  <th>{t("vaults.columns.other")}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => {
                  const twoFa = twoFactorLabel(r);
                  const unlock = unlockLabel(r.unlock_passkeys);
                  return (
                    <tr key={r.user_id}>
                      <td>
                        <Link to={`/users/${r.user_id}`}>{r.name}</Link>
                        {!r.is_active && <Badge tone="bad">{t("common.deactivated")}</Badge>}
                        <div className="small muted">{r.vault_email ?? r.email}</div>
                      </td>
                      <td className="small">
                        {r.has_vault ? (
                          <>
                            <Badge tone="good">{t("common.active")}</Badge> {t("vaults.since", { date: formatDate(r.created_at) })}
                            <div className={r.kdf_weak ? "" : "muted"}>
                              {r.kdf}{" "}
                              {r.kdf_weak && (
                                <Badge tone="warn" title={t("vaults.weakTitle")}>
                                  {t("vaults.weak")}
                                </Badge>
                              )}
                            </div>
                            {unlock && (
                              <div title={t("vaults.unlockTitle")}>
                                {unlock}
                                {!unlockOn && <span className="muted"> {t("vaults.pluginOff")}</span>}
                              </div>
                            )}
                            {r.locked_until && <Badge tone="bad">{t("vaults.lockedUntil", { date: formatDate(r.locked_until) })}</Badge>}
                          </>
                        ) : (
                          <span className="muted">{t("vaults.noVault")}</span>
                        )}
                      </td>
                      <td>{r.has_vault && (twoFa ? <Badge tone="good">{twoFa}</Badge> : <Badge tone="warn">{t("vaults.off")}</Badge>)}</td>
                      <td>{r.has_vault ? r.devices : ""}</td>
                      <td className="nowrap">{r.has_vault ? relative(r.last_sync_at) : ""}</td>
                      <td>
                        {r.has_vault && (
                          <>
                            {r.items}
                            {r.trashed > 0 && <span className="small muted"> {t("vaults.trashed", { count: r.trashed })}</span>}
                          </>
                        )}
                      </td>
                      <td className="small">
                        {r.shared_vaults > 0 && <div>{t("vaults.other.shared", { count: r.shared_vaults })}</div>}
                        {r.sends > 0 && <div>{t("vaults.other.sends", { count: r.sends })}</div>}
                        {r.emergency_contacts > 0 && (
                          <div>{t("vaults.other.emergency", { count: r.emergency_contacts })}</div>
                        )}
                        {r.api_key && <div>{t("vaults.other.apiKey")}</div>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {data && data.total > PAGE && (
          <div className="pager">
            <button className="btn" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
              {t("common.previous")}
            </button>
            <span className="muted">
              {t("common.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
            </span>
            <button className="btn" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>
              {t("common.next")}
            </button>
          </div>
        )}
      </Card>
      <p className="muted small">
        {t("vaults.footer")}
      </p>
    </>
  );
}
