/**
 * Noodtoegang (backlog 24 en 37): een vertrouwd persoon kan na een wachttijd je kluis bekijken, of
 * (als je dat toestaat) overnemen met een nieuw master password.
 *
 * Toegang geven: je browser versleutelt je user key met de publieke sleutel van die persoon (na je
 * master password). De server geeft die blob pas vrij als je een aanvraag goedkeurt, of na de
 * wachttijd als je niet weigert. De vertrouwde persoon ontsleutelt alles in de eigen browser.
 * Voor je toegang geeft, toont de webkluis de vingerafdrukzin van die persoon (backlog 187).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import { openOrgKey, openPrivateKey, takeoverPayload, type UserKey } from "./crypto";
import { OwnPhrase, Phrase, phraseKey, usePhrases, WhereOwnPhrase } from "./fingerprint";
import { decryptCipher, type ItemView, type RawCipher } from "./items";
import { useWebVault } from "./webSession";
import { t, t as tx, useT } from "../i18n";

export const EMERGENCY_KEY = ["webvault", "emergency"];
const BASE = "/api/v1/me/vault/emergency";
export const WAIT_CHOICES = [1, 2, 3, 7, 14, 30];

export interface EmergencyRow {
  id: string;
  user_id: string;
  name: string;
  email: string | null;
  wait_days: number;
  access_type: "view" | "takeover";
  status: "confirmed" | "requested" | "approved";
  requested_at: string | null;
  auto_approve_at: string | null;
  approved_at: string | null;
  last_viewed_at: string | null;
  taken_over_at: string | null;
  key_valid: boolean;
  created_at: string;
}

interface Overview {
  granted: EmergencyRow[];
  trusted: EmergencyRow[];
}

interface Candidate {
  user_id: string;
  name: string;
  email: string;
  public_key: string;
  fingerprint: string;
}

function days(n: number): string {
  return t("sharing.days", { count: n });
}

/** Statuslabel vanuit het standpunt van de eigenaar of van de vertrouwde persoon. */
export function statusLabel(row: EmergencyRow, side: "granted" | "trusted"): { text: string; tone: "neutral" | "warn" | "bad" | "good" } {
  if (!row.key_valid)
    return side === "granted"
      ? { text: t("sharing.statusLabel.reconfirm"), tone: "warn" }
      : { text: t("sharing.statusLabel.awaitingConfirm"), tone: "warn" };
  if (row.status === "approved") return { text: t("sharing.statusLabel.hasAccess"), tone: "bad" };
  if (row.status === "requested") return { text: t("sharing.statusLabel.requested", { date: formatDate(row.auto_approve_at) }), tone: "warn" };
  return { text: t("sharing.statusLabel.ready", { days: days(row.wait_days) }), tone: "neutral" };
}

function useOverview(fresh = false) {
  // De melding kijkt elke minuut opnieuw; het venster haalt altijd de laatste stand op.
  return useQuery({
    queryKey: EMERGENCY_KEY,
    queryFn: () => api.get<Overview>(BASE),
    refetchInterval: fresh ? false : 60_000,
    refetchOnMount: fresh ? "always" : true,
  });
}

/** Melding bovenaan de webkluis: iemand vraagt noodtoegang tot jouw kluis. */
export function EmergencyBanner({ onOpen }: { onOpen: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const overview = useOverview();
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => api.post(`${BASE}/${id}/decision`, { approve }),
    onSettled: () => qc.invalidateQueries({ queryKey: EMERGENCY_KEY }),
  });
  const asking = (overview.data?.granted ?? []).filter((r) => r.status !== "confirmed");
  if (!asking.length) return null;
  return (
    <div className="warn-box wv-pending" role="alert">
      {asking.map((r) => (
        <div key={r.id} className="row wrap">
          <span>
            {r.status === "approved" ? (
              <>
                <strong>{r.name}</strong>{" "}{t("sharing.emergencyBanner.bannerHasAccess")}
              </>
            ) : (
              <>
                <strong>{r.name}</strong>{" "}{t("sharing.emergencyBanner.bannerRequested", { date: formatDate(r.auto_approve_at) })}
              </>
            )}
          </span>
          <span className="row">
            <button className="btn" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: false })}>
              {r.status === "approved" ? t("sharing.emergencyBanner.closeAccess") : t("sharing.emergencyBanner.refuse")}
            </button>
            {r.status === "requested" && (
              <button className="btn btn-ghost" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: true })}>
                {t("sharing.emergencyBanner.approveNow")}
              </button>
            )}
            <button className="btn-link" onClick={onOpen}>
              {t("sharing.emergencyBanner.details")}
            </button>
          </span>
        </div>
      ))}
      <ErrorBox error={decide.error} />
    </div>
  );
}

export function EmergencyDialog({
  userKey,
  privateKey,
  onClose,
}: {
  userKey: UserKey;
  privateKey: string | null;
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const overview = useOverview(true);
  const me = useMe();
  const [viewing, setViewing] = useState<EmergencyRow | null>(null);
  const [regrant, setRegrant] = useState<EmergencyRow | null>(null);
  const [takingOver, setTakingOver] = useState<EmergencyRow | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: EMERGENCY_KEY });
  const act = useMutation({
    mutationFn: async ({ row, what }: { row: EmergencyRow; what: "revoke" | "request" | "approve" | "reject" }) => {
      if (what === "revoke") return api.delete(`${BASE}/${row.id}`);
      if (what === "request") return api.post(`${BASE}/${row.id}/request`, {});
      return api.post(`${BASE}/${row.id}/decision`, { approve: what === "approve" });
    },
    onSettled: refresh,
  });

  if (viewing) {
    return (
      <Modal title={t("sharing.emergencyDialog.vaultOf", { name: viewing.name })} open onClose={onClose} wide>
        <button className="btn-link" onClick={() => setViewing(null)}>
          {t("sharing.emergencyDialog.back")}
        </button>
        <EmergencyVault row={viewing} userKey={userKey} privateKey={privateKey} />
      </Modal>
    );
  }

  if (takingOver) {
    return (
      <Modal title={t("sharing.emergencyDialog.takeOverOf", { name: takingOver.name })} open onClose={onClose}>
        <button className="btn-link" onClick={() => setTakingOver(null)}>
          {t("sharing.emergencyDialog.back")}
        </button>
        <TakeoverForm row={takingOver} userKey={userKey} privateKey={privateKey} onDone={() => void refresh()} />
      </Modal>
    );
  }

  const data = overview.data;
  return (
    <Modal title={t("sharing.emergencyDialog.title")} open onClose={onClose} wide>
      <p className="small muted">
        {t("sharing.emergencyDialog.introBefore")}{" "}<strong>{t("sharing.emergencyDialog.introView")}</strong>{t("sharing.emergencyDialog.introMiddle")}{" "}<strong>{t("sharing.emergencyDialog.introTakeOver")}</strong>{" "}{t("sharing.emergencyDialog.introAfter")}
      </p>
      {overview.isLoading && <Loading />}
      <ErrorBox error={overview.error ?? act.error} />
      {data && (
        <>
          <section className="stack">
            <h3>{t("sharing.emergencyDialog.whoMay")}</h3>
            {data.granted.length === 0 ? (
              <Empty>{t("sharing.emergencyDialog.nobodyYet")}</Empty>
            ) : (
              <ul className="plain-list">
                {data.granted.map((r) => {
                  const label = statusLabel(r, "granted");
                  return (
                    <li key={r.id} className="row wrap">
                      <span>
                        {r.name} {r.email && <span className="muted small">({r.email})</span>}{" "}
                        <Badge tone={label.tone}>{label.text}</Badge>{" "}
                        {r.access_type === "takeover" && <Badge tone="warn">{t("sharing.emergencyDialog.mayTakeOver")}</Badge>}
                        {r.taken_over_at && <span className="muted small">{" "}{t("sharing.emergencyDialog.takenOver", { date: formatDate(r.taken_over_at) })}</span>}
                        {r.last_viewed_at && <span className="muted small">{" "}{t("sharing.emergencyDialog.lastViewed", { date: formatDate(r.last_viewed_at) })}</span>}
                      </span>
                      <span className="row">
                        {r.status === "requested" && (
                          <button className="btn" onClick={() => act.mutate({ row: r, what: "approve" })}>
                            {t("sharing.emergencyDialog.approveNow")}
                          </button>
                        )}
                        {r.status !== "confirmed" && (
                          <button className="btn" onClick={() => act.mutate({ row: r, what: "reject" })}>
                            {r.status === "approved" ? t("sharing.emergencyDialog.close") : t("sharing.emergencyDialog.refuse")}
                          </button>
                        )}
                        <button className="btn" onClick={() => setRegrant(r)} aria-label={t("sharing.emergencyDialog.changeOf", { name: r.name })}>
                          {r.key_valid ? t("sharing.emergencyDialog.change") : t("sharing.emergencyDialog.reconfirmButton")}
                        </button>
                        <button
                          className="btn btn-ghost"
                          aria-label={t("sharing.emergencyDialog.revokeOf", { name: r.name })}
                          onClick={() => act.mutate({ row: r, what: "revoke" })}
                        >
                          {t("sharing.emergencyDialog.revoke")}
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
            <GrantForm again={regrant} onDone={() => setRegrant(null)} />
          </section>

          <section className="stack">
            <h3>{t("sharing.emergencyDialog.whereMay")}</h3>
            <OwnPhrase
              meId={me.data?.id ?? null}
              userKey={userKey}
              privateKey={privateKey}
              hint={t("sharing.emergencyDialog.ownPhraseHint")}
            />
            {data.trusted.length === 0 ? (
              <Empty>{t("sharing.emergencyDialog.nobodyChoseYou")}</Empty>
            ) : (
              <ul className="plain-list">
                {data.trusted.map((r) => {
                  const label = statusLabel(r, "trusted");
                  return (
                    <li key={r.id} className="row wrap">
                      <span>
                        {r.name} {r.email && <span className="muted small">({r.email})</span>}{" "}
                        <Badge tone={label.tone === "bad" ? "good" : label.tone}>{label.text}</Badge>{" "}
                        {r.access_type === "takeover" && <Badge tone="info">{t("sharing.emergencyDialog.mayTakeOver")}</Badge>}
                      </span>
                      <span className="row">
                        {r.status === "confirmed" && r.key_valid && (
                          <button className="btn" onClick={() => act.mutate({ row: r, what: "request" })}>
                            {t("sharing.emergencyDialog.request")}
                          </button>
                        )}
                        {r.status === "approved" && r.key_valid && (
                          <button className="btn btn-primary" onClick={() => setViewing(r)}>
                            {t("sharing.emergencyDialog.viewVault")}
                          </button>
                        )}
                        {r.status === "approved" && r.key_valid && r.access_type === "takeover" && (
                          <button className="btn" onClick={() => setTakingOver(r)}>
                            {t("sharing.emergencyDialog.takeOverVault")}
                          </button>
                        )}
                        <button className="btn btn-ghost" onClick={() => act.mutate({ row: r, what: "revoke" })}>
                          {t("sharing.emergencyDialog.withdraw")}
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </>
      )}
    </Modal>
  );
}

function GrantForm({ again, onDone }: { again: EmergencyRow | null; onDone: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const { wrapUserKey } = useWebVault();
  const [email, setEmail] = useState("");
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [wait, setWait] = useState(7);
  const [kind, setKind] = useState<"view" | "takeover">(again?.access_type ?? "view");
  const [password, setPassword] = useState("");
  const target = again?.email ?? email;
  // De zin uit precies de sleutel waarvoor "Toegang geven" zo meteen versleutelt.
  const phrases = usePhrases(candidate ? [candidate] : []);
  const phrase = candidate ? phrases.data?.[phraseKey(candidate)] : undefined;

  const lookup = useMutation({
    mutationFn: (addr: string) => api.get<Candidate>(`${BASE}/lookup`, { email: addr }),
    onSuccess: (c) => setCandidate(c),
  });
  const grant = useMutation({
    mutationFn: async () => {
      if (!candidate) return;
      const key = await wrapUserKey(password, candidate.public_key);
      await api.post(BASE, {
        grantee_id: candidate.user_id,
        wait_days: again?.wait_days ?? wait,
        key_encrypted: key,
        fingerprint: candidate.fingerprint,
        access_type: kind,
      });
    },
    onSuccess: async () => {
      setCandidate(null);
      setEmail("");
      setPassword("");
      onDone();
      await qc.invalidateQueries({ queryKey: EMERGENCY_KEY });
    },
  });

  const search = (e: FormEvent) => {
    e.preventDefault();
    if (target.trim()) lookup.mutate(target.trim());
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password && phrase) grant.mutate();
  };

  return (
    <div className="stack wv-grant">
      <h4>
        {again
          ? t(again.key_valid ? "sharing.grantForm.titleChange" : "sharing.grantForm.titleReconfirm", { name: again.name })
          : t("sharing.grantForm.titleAdd")}
      </h4>
      {!candidate ? (
        <form className="row wrap" onSubmit={search}>
          {!again && (
            <label>
              {t("sharing.grantForm.vaultEmail")}
              <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </label>
          )}
          <button className="btn">{again ? t("sharing.grantForm.fetchKey") : t("common.searchLabel")}</button>
        </form>
      ) : (
        <form className="stack" onSubmit={submit}>
          <p>
            <strong>{candidate.name}</strong> ({candidate.email})
          </p>
          <p className="small">
            {t("sharing.grantForm.phrase")}{" "}<Phrase value={phrase} />
            <br />
            {t("sharing.grantForm.compareFirst", { name: candidate.name })}{" "}<WhereOwnPhrase inVaultX={t("sharing.grantForm.where")} />{t("sharing.grantForm.onlyIfMatch")}
          </p>
          {!again && (
            <label>
              {t("sharing.grantForm.wait")}
              <select aria-label={t("sharing.grantForm.wait")} value={wait} onChange={(e) => setWait(Number(e.target.value))}>
                {WAIT_CHOICES.map((d) => (
                  <option key={d} value={d}>
                    {days(d)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <fieldset className="stack">
            <legend>{t("sharing.grantForm.allowed")}</legend>
            <label className="check">
              <input type="radio" name="ea-kind" checked={kind === "view"} onChange={() => setKind("view")} />{" "}{t("sharing.grantForm.allowView")}
            </label>
            <label className="check">
              <input type="radio" name="ea-kind" checked={kind === "takeover"} onChange={() => setKind("takeover")} />{" "}{t("sharing.grantForm.allowTakeOver")}
            </label>
            {kind === "takeover" && (
              <span className="small muted">
                {t("sharing.grantForm.takeOverNote")}
              </span>
            )}
          </fieldset>
          <label>
            {t("sharing.grantForm.yourMaster")}
            <input
              type="password"
              aria-label={t("sharing.grantForm.masterLabel")}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <div className="row">
            <button className="btn btn-primary" disabled={grant.isPending || !password || !phrase}>
              {grant.isPending ? t("common.busy") : t("sharing.grantForm.grant")}
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => {
                setCandidate(null);
                if (again) onDone();
              }}
            >
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
      <ErrorBox error={lookup.error ?? phrases.error ?? grant.error} />
    </div>
  );
}

/** Nieuw master password zetten op de kluis van de eigenaar, berekend in deze browser. */
function TakeoverForm({
  row,
  userKey,
  privateKey,
  onDone,
}: {
  row: EmergencyRow;
  userKey: UserKey;
  privateKey: string | null;
  onDone: () => void;
}) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [sure, setSure] = useState(false);
  const takeover = useMutation({
    mutationFn: async () => {
      if (!privateKey) throw new Error(t("sharing.takeoverForm.noKeyPair"));
      const p = await api.get<{
        key_encrypted: string;
        email: string;
        salt: string;
        kdf: number;
        iterations: number;
        memory: number | null;
        parallelism: number | null;
      }>(`${BASE}/${row.id}/takeover`);
      const body = await takeoverPayload(p.key_encrypted, await openPrivateKey(privateKey, userKey), p, password);
      return api.post<{ email: string }>(`${BASE}/${row.id}/takeover`, body);
    },
    onSuccess: () => {
      setPassword("");
      setAgain("");
      onDone();
    },
  });
  const mismatch = again !== "" && again !== password;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password && password === again && sure) takeover.mutate();
  };
  if (takeover.data)
    return (
      <div className="info-box stack" role="status">
        <strong>{t("sharing.takeoverForm.done")}</strong>
        <span>
          {t("sharing.takeoverForm.doneBefore")}{" "}<code>{takeover.data.email}</code>{" "}{t("sharing.takeoverForm.doneAfter", { name: row.name })}
        </span>
      </div>
    );
  return (
    <form className="stack" onSubmit={submit}>
      <p className="small">
        {t("sharing.takeoverForm.introBefore")}{" "}<strong>{row.name}</strong>{t("sharing.takeoverForm.introAfter", { name: row.name })}
      </p>
      <label>
        {t("sharing.takeoverForm.newMaster")}
        <input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
      </label>
      <label>
        {t("sharing.takeoverForm.again")}
        <input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} />
      </label>
      {mismatch && <Badge tone="bad">{t("sharing.takeoverForm.mismatch")}</Badge>}
      <label className="check">
        <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />{" "}{t("sharing.takeoverForm.understand")}
      </label>
      <div>
        <button className="btn btn-danger" disabled={takeover.isPending || !password || password !== again || !sure}>
          {takeover.isPending ? t("common.busy") : t("sharing.takeoverForm.submit")}
        </button>
      </div>
      <ErrorBox error={takeover.error} />
    </form>
  );
}

/** De kluis van de eigenaar, enkel lezen, ontsleuteld in deze browser. */
function EmergencyVault({ row, userKey, privateKey }: { row: EmergencyRow; userKey: UserKey; privateKey: string | null }) {
  const t = useT();
  const [shown, setShown] = useState<Set<string>>(new Set());
  const vault = useQuery({
    queryKey: [...EMERGENCY_KEY, row.id, "vault"],
    staleTime: 0,
    gcTime: 0,
    queryFn: async () => {
      if (!privateKey) throw new Error(t("sharing.emergencyVault.noKeyPair"));
      const data = await api.get<{ key_encrypted: string; ciphers: RawCipher[] }>(`${BASE}/${row.id}/vault`);
      const key = await openOrgKey(data.key_encrypted, await openPrivateKey(privateKey, userKey));
      const items: ItemView[] = [];
      for (const raw of data.ciphers) items.push(await decryptCipher(raw, key));
      return items.sort((a, b) => a.name.localeCompare(b.name));
    },
  });
  if (vault.isLoading) return <Loading />;
  if (vault.error) return <ErrorBox error={vault.error} />;
  const items = vault.data ?? [];
  if (!items.length) return <Empty>{t("sharing.emergencyVault.empty")}</Empty>;
  const toggle = (id: string) =>
    setShown((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  return (
    <div className="table-wrap">
    <table>
      <thead>
        <tr>
          <th>{t("sharing.emergencyVault.name")}</th>
          <th>{t("sharing.emergencyVault.username")}</th>
          <th>{t("sharing.emergencyVault.password")}</th>
          <th>{t("sharing.emergencyVault.websiteOrNote")}</th>
        </tr>
      </thead>
      <tbody>
        {items.map((i) => (
          <tr key={i.id}>
            <td>{i.name}</td>
            <td className="mono">{i.login.username}</td>
            <td className="mono">
              {i.login.password && (
                <>
                  {shown.has(i.id) ? i.login.password : "••••••••"}{" "}
                  <button className="btn-link" onClick={() => toggle(i.id)} aria-label={t("sharing.emergencyVault.showPassword", { name: i.name })}>
                    {shown.has(i.id) ? tx("ui.emergency.hide") : tx("ui.emergency.show")}
                  </button>
                </>
              )}
            </td>
            <td className="small">{i.login.uris[0]?.uri || i.notes.slice(0, 80)}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}
