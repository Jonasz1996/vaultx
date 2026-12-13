import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { usePluginOn } from "../api/hooks";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Stat } from "../components/ui";
import { formatDate, relative } from "../format";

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
  if (r.totp) parts.push("authenticator-app");
  if (r.security_keys > 0) parts.push(r.security_keys === 1 ? "1 sleutel" : `${r.security_keys} sleutels`);
  return parts.length ? parts.join(" + ") : null;
}

/** Passkeys om de kluis te ontgrendelen in woorden (backlog 274); nooit hun namen. */
export function unlockLabel(count: number): string | null {
  if (count <= 0) return null;
  return count === 1 ? "1 passkey om te ontgrendelen" : `${count} passkeys om te ontgrendelen`;
}

export function VaultsPage() {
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
  const t = data?.totals;
  return (
    <>
      <PageHeader
        title="Kluizen"
        subtitle="Per gebruiker: kluis, tweestapsverificatie, apparaten en aantallen. VaultX toont hier nooit inhoud of sleutels."
      />
      {t && (
        <div className="stats">
          <Stat label="Actieve gebruikers" value={t.users} />
          <Stat label="Kluizen" value={t.vaults} />
          <Stat label="Met tweestapsverificatie" value={t.with_2fa} />
          <Stat label="Zonder tweestapsverificatie" value={t.without_2fa} />
          {(unlockOn || t.with_unlock_passkey > 0) && (
            <Stat
              label="Met passkey om te ontgrendelen"
              value={t.with_unlock_passkey}
              hint={unlockOn ? undefined : "plugin uit: ze werken nu niet"}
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
              Enkel met kluis
            </label>
            <input
              className="search"
              placeholder="Zoeken…"
              aria-label="Zoeken"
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
          <Empty>Geen gebruikers gevonden.</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Gebruiker</th>
                  <th>Kluis</th>
                  <th>Tweestapsverificatie</th>
                  <th>Apparaten</th>
                  <th>Laatste sync</th>
                  <th>Items</th>
                  <th>Overig</th>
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
                        {!r.is_active && <Badge tone="bad">gedeactiveerd</Badge>}
                        <div className="small muted">{r.vault_email ?? r.email}</div>
                      </td>
                      <td className="small">
                        {r.has_vault ? (
                          <>
                            <Badge tone="good">actief</Badge> sinds {formatDate(r.created_at)}
                            <div className={r.kdf_weak ? "" : "muted"}>
                              {r.kdf}{" "}
                              {r.kdf_weak && (
                                <Badge tone="warn" title="Lager dan de Bitwarden-standaard. Te wijzigen in de app bij Instellingen > Beveiliging > Sleutels.">
                                  zwak
                                </Badge>
                              )}
                            </div>
                            {unlock && (
                              <div title="Deze passkeys openen de webkluis, Notities en de Configs-kluis zonder master password. Namen toont VaultX hier nooit.">
                                {unlock}
                                {!unlockOn && <span className="muted"> (plugin uit)</span>}
                              </div>
                            )}
                            {r.locked_until && <Badge tone="bad">geblokkeerd tot {formatDate(r.locked_until)}</Badge>}
                          </>
                        ) : (
                          <span className="muted">geen kluis</span>
                        )}
                      </td>
                      <td>{r.has_vault && (twoFa ? <Badge tone="good">{twoFa}</Badge> : <Badge tone="warn">uit</Badge>)}</td>
                      <td>{r.has_vault ? r.devices : ""}</td>
                      <td className="nowrap">{r.has_vault ? relative(r.last_sync_at) : ""}</td>
                      <td>
                        {r.has_vault && (
                          <>
                            {r.items}
                            {r.trashed > 0 && <span className="small muted"> (+{r.trashed} in prullenbak)</span>}
                          </>
                        )}
                      </td>
                      <td className="small">
                        {r.shared_vaults > 0 && <div>{r.shared_vaults} gedeelde kluis(en)</div>}
                        {r.sends > 0 && <div>{r.sends} Send(s)</div>}
                        {r.emergency_contacts > 0 && <div>{r.emergency_contacts} noodcontact(en)</div>}
                        {r.api_key && <div>API-sleutel (CLI)</div>}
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
              Vorige
            </button>
            <span className="muted">
              {offset + 1}–{Math.min(offset + PAGE, data.total)} van {data.total}
            </span>
            <button className="btn" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>
              Volgende
            </button>
          </div>
        )}
      </Card>
      <p className="muted small">
        Tweestapsverificatie van een kluis uitzetten (telefoon en herstelcode kwijt) doe je op de pagina van de gebruiker.
      </p>
    </>
  );
}
