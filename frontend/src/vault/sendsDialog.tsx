/**
 * Sends in de webkluis (backlog 29, 36 en 119): tekst of een bestand delen via een link, zonder
 * Bitwarden-app; eenmalige links en een overzicht van welke links nog open staan.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import type { UserKey } from "./crypto";
import { localPath } from "./items";
import { decryptSend, encryptNewSend, encryptSendFile, type NewSend, type RawSend, type SendView } from "./send";
import { useWebVault } from "./webSession";
import { t, useT } from "../i18n";

export const SENDS_KEY = ["webvault", "sends"];

/** Hoe lang een link werkt; daarna verwijdert de server de Send (een uur = 1/24 dag). */
export const VALID_CHOICES = [1 / 24, 1, 2, 7, 14, 30].map((days) => ({
  days,
  /** "1 uur", "7 dagen": vertaald bij het lezen. */
  get label(): string {
    return days < 1 ? t("sharing.hours", { count: Math.round(days * 24) }) : t("sharing.days", { count: days });
  },
}));

/** Wat VaultX extra weet per Send (GET /api/vaultx/sends): niet in de Bitwarden-API. */
export interface SendExtra {
  id: string;
  once: boolean;
  createdAt: string | null;
  lastAccessAt: string | null;
  contentGone: boolean;
}

type StatusInput = Pick<SendView, "accessCount" | "maxAccessCount" | "disabled" | "expirationDate" | "deletionDate"> &
  Partial<Pick<SendExtra, "once" | "contentGone">>;

/** Werkt de link nog (zoals de server beslist)? */
export function isOpen(s: StatusInput, now = new Date()): boolean {
  if (s.disabled || s.contentGone) return false;
  if (s.expirationDate && new Date(s.expirationDate) <= now) return false;
  if (new Date(s.deletionDate) <= now) return false;
  return s.maxAccessCount === null || s.accessCount < s.maxAccessCount;
}

export function sendStatus(s: StatusInput, now = new Date()): string {
  if (s.disabled) return t("sharing.sendStatus.disabled");
  if (s.expirationDate && new Date(s.expirationDate) <= now) return t("sharing.sendStatus.expired");
  if (s.contentGone) return t("sharing.sendStatus.openedErased");
  if (s.maxAccessCount !== null && s.accessCount >= s.maxAccessCount) return t("sharing.sendStatus.usedUp");
  if (s.once) return t("sharing.sendStatus.notOpened");
  return s.maxAccessCount !== null ? t("sharing.sendStatus.openedOf", { accessCount: s.accessCount, maxAccessCount: s.maxAccessCount }) : t("sharing.sendStatus.openedTimes", { count: s.accessCount });
}

type Row = (SendView & { extra: SendExtra | null }) | { id: string; broken: true; raw: RawSend };

/** Een Send maken (tekst of bestand) zoals de Bitwarden-clients; geeft de link terug. */
export function useCreateSend(userKey: UserKey) {
  const { request, fetchRaw } = useWebVault();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: NewSend) => {
      const body = await encryptNewSend(input, userKey);
      const data = input.file?.data ?? null;
      if (!data) {
        const raw = await request<RawSend>("POST", "/api/sends", body);
        return (await decryptSend(raw, userKey, window.location.origin)).link;
      }
      const enc = await encryptSendFile(body, userKey, data);
      const res = await request<{ url: string; sendResponse: RawSend }>("POST", "/api/sends/file/v2", {
        ...body,
        fileLength: enc.length,
      });
      const form = new FormData();
      form.append("data", new Blob([enc]), (body.file as { fileName: string }).fileName);
      const up = await fetchRaw(localPath(res.url), { method: "POST", body: form });
      if (!up.ok) {
        // Half aangemaakt: weer weg, zoals de Bitwarden-apps doen.
        await request("DELETE", `/api/sends/${res.sendResponse.id}`).catch(() => {});
        const err = await up.json().catch(() => ({}));
        throw new Error((err as { message?: string }).message ?? t("sharing.useCreateSend.uploadFailed"));
      }
      return (await decryptSend(res.sendResponse, userKey, window.location.origin)).link;
    },
    onSettled: () => qc.invalidateQueries({ queryKey: SENDS_KEY }),
  });
}

export function LinkBox({ link, note }: { link: string; note: string }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(link);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };
  return (
    <div className="info-box stack" role="status">
      <span>{note}</span>
      <div className="row wrap">
        <input className="mono grow" readOnly aria-label={t("sharing.linkBox.linkLabel")} value={link} onFocus={(e) => e.target.select()} />
        <button type="button" className="btn btn-primary" onClick={() => void copy()}>
          {copied ? t("common.copied") : t("sharing.linkBox.copyLink")}
        </button>
      </div>
    </div>
  );
}

export function SendsDialog({ userKey, onClose }: { userKey: UserKey; onClose: () => void }) {
  const t = useT();
  const { request } = useWebVault();
  const qc = useQueryClient();
  const [created, setCreated] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const sends = useQuery({
    queryKey: SENDS_KEY,
    refetchOnMount: "always",
    queryFn: async () => {
      const [list, extra] = await Promise.all([
        request<{ data: RawSend[] }>("GET", "/api/sends"),
        request<{ sends: SendExtra[] }>("GET", "/api/vaultx/sends").catch(() => ({ sends: [] as SendExtra[] })),
      ]);
      const byId = new Map(extra.sends.map((e) => [e.id, e]));
      const out: Row[] = [];
      for (const raw of list.data) {
        try {
          out.push({ ...(await decryptSend(raw, userKey, window.location.origin)), extra: byId.get(raw.id) ?? null });
        } catch {
          // Eén beschadigde Send mag de lijst niet breken: tonen, zodat je hem kan verwijderen.
          out.push({ id: raw.id, broken: true, raw });
        }
      }
      // Nieuwste eerst.
      return out.reverse();
    },
  });
  const remove = useMutation({
    mutationFn: async (ids: string[]) => {
      for (const id of ids) await request("DELETE", `/api/sends/${id}`);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: SENDS_KEY }),
  });
  const copy = async (link: string) => {
    await navigator.clipboard.writeText(link);
    setCopied(link);
    window.setTimeout(() => setCopied(null), 2000);
  };
  const rows = sends.data ?? [];
  const status = (s: Exclude<Row, { broken: true }>) => ({ ...s, once: s.extra?.once, contentGone: s.extra?.contentGone });
  const open = rows.filter((s): s is Exclude<Row, { broken: true }> => !("broken" in s) && isOpen(status(s)));
  const closed = rows.filter((s) => "broken" in s || !isOpen(status(s)));

  return (
    <Modal title="Sends" open onClose={onClose} wide>
      <p className="small muted">
        {t("sharing.sendsDialog.introBefore")}{" "}<em>{t("sharing.sendsDialog.shareViaLink")}</em>{" "}{t("sharing.sendsDialog.introAfter")}
      </p>
      <NewSendForm userKey={userKey} onCreated={setCreated} />
      {created && <LinkBox link={created} note={t("sharing.sendsDialog.created")} />}

      {sends.isLoading && <Loading />}
      <ErrorBox error={sends.error ?? remove.error} />
      <h3>{t("sharing.sendsDialog.openLinks", { length: open.length })}</h3>
      {sends.isSuccess && open.length === 0 && <Empty>{t("sharing.sendsDialog.noOpen")}</Empty>}
      {open.length > 0 && (
        <ul className="send-links">
          {open.map((s) => (
            <li key={s.id}>
              <span>
                <strong>{s.name}</strong>
                {s.file && (
                  <span className="muted small">
                    {" "}
                    📎 {s.file.name} ({s.file.sizeName})
                  </span>
                )}{" "}
                {s.extra?.once && <Badge tone="info">{t("sharing.sendsDialog.once")}</Badge>} <Badge>{sendStatus(status(s))}</Badge>
                {s.hasPassword && <Badge tone="info">{t("sharing.sendsDialog.password")}</Badge>}
                <br />
                <span className="muted small">
                  {s.extra?.createdAt && <>{t("sharing.sendsDialog.createdOn", { date: formatDate(s.extra.createdAt) })}{" "}</>}
                  {t("sharing.sendsDialog.worksUntil", { date: formatDate(s.expirationDate ?? s.deletionDate) })}
                  {s.extra?.lastAccessAt && <>{" "}{t("sharing.sendsDialog.lastOpenedAfter", { date: formatDate(s.extra.lastAccessAt) })}</>}
                </span>
              </span>
              <span className="row">
                <button
                  className="btn"
                  onClick={() => void copy(s.link)}
                  aria-label={`${copied === s.link ? t("common.copied") : t("sharing.sendsDialog.copyLink")}: ${s.name}`}
                >
                  {copied === s.link ? t("common.copied") : t("sharing.sendsDialog.copyLink")}
                </button>
                <button
                  className="btn btn-ghost btn-danger-text"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate([s.id])}
                  aria-label={t("sharing.sendsDialog.revokeName", { name: s.name })}
                  title={t("sharing.sendsDialog.revokeHint")}
                >
                  {t("sharing.sendsDialog.revoke")}
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="row wrap">
        <h3>{t("sharing.sendsDialog.closedLinks", { length: closed.length })}</h3>
        {closed.length > 0 && (
          <button className="btn btn-ghost" disabled={remove.isPending} onClick={() => remove.mutate(closed.map((s) => s.id))}>
            {t("sharing.sendsDialog.clearAll")}
          </button>
        )}
      </div>
      {sends.isSuccess && closed.length === 0 && (
        <Empty>{t("sharing.sendsDialog.closedHint")}</Empty>
      )}
      {closed.length > 0 && (
        <ul className="send-links">
          {closed.map((s) =>
            "broken" in s ? (
              <li key={s.id}>
                <span className="muted">{t("sharing.sendsDialog.unreadable")}</span>
                <button className="btn btn-ghost" onClick={() => remove.mutate([s.id])}>
                  {t("sharing.sendsDialog.delete")}
                </button>
              </li>
            ) : (
              <li key={s.id}>
                <span>
                  <strong>{s.name}</strong>
                  {s.file && <span className="muted small"> 📎 {s.file.name}</span>}{" "}
                  {s.extra?.once && <Badge tone="info">{t("sharing.sendsDialog.once")}</Badge>} <Badge tone="neutral">{sendStatus(status(s))}</Badge>
                  <br />
                  <span className="muted small">
                    {s.extra?.lastAccessAt && <>{t("sharing.sendsDialog.lastOpenedBefore", { date: formatDate(s.extra.lastAccessAt) })}{" "}</>}
                    {t("sharing.sendsDialog.goneOn", { date: formatDate(s.deletionDate) })}
                  </span>
                </span>
                <button
                  className="btn btn-ghost"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate([s.id])}
                  aria-label={t("sharing.sendsDialog.deleteName", { name: s.name })}
                >
                  {t("sharing.sendsDialog.delete")}
                </button>
              </li>
            ),
          )}
        </ul>
      )}
    </Modal>
  );
}

function NewSendForm({ userKey, onCreated }: { userKey: UserKey; onCreated: (link: string) => void }) {
  const t = useT();
  const [kind, setKind] = useState<"text" | "file">("text");
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [hidden, setHidden] = useState(false);
  const [password, setPassword] = useState("");
  const [once, setOnce] = useState(false);
  const [max, setMax] = useState("");
  const [days, setDays] = useState(7);
  const create = useCreateSend(userKey);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name || (kind === "file" ? !file : !text)) return;
    const data = kind === "file" && file ? new Uint8Array(await file.arrayBuffer()) : null;
    create.mutate(
      {
        name,
        text,
        hidden,
        password,
        once,
        maxAccessCount: !once && max ? Number(max) : null,
        deleteInDays: days,
        hideEmail: false,
        file: data && file ? { name: file.name, data } : null,
      },
      {
        onSuccess: (link) => {
          setName("");
          setText("");
          setFile(null);
          setPassword("");
          setMax("");
          setHidden(false);
          setOnce(false);
          onCreated(link);
        },
      },
    );
  };
  return (
    <form className="stack send-form" onSubmit={(e) => void submit(e)}>
      <h3>{t("sharing.newSendForm.newSend")}</h3>
      <label>
        {t("sharing.newSendForm.name")}
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} required />
      </label>
      <div className="row" role="radiogroup" aria-label={t("sharing.newSendForm.kind")}>
        <label className="check">
          <input type="radio" name="send-kind" checked={kind === "text"} onChange={() => setKind("text")} />{" "}{t("sharing.newSendForm.shareText")}
        </label>
        <label className="check">
          <input type="radio" name="send-kind" checked={kind === "file"} onChange={() => setKind("file")} />{" "}{t("sharing.newSendForm.shareFile")}
        </label>
      </div>
      {kind === "text" ? (
        <label>
          {t("sharing.newSendForm.text")}
          <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} required />
        </label>
      ) : (
        <label>
          {t("sharing.newSendForm.file")}
          <input type="file" aria-label={t("sharing.newSendForm.fileLabel")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} required />
          <span className="muted small">{t("sharing.newSendForm.fileNote")}</span>
        </label>
      )}
      <label className="row">
        <input type="checkbox" checked={once} onChange={(e) => setOnce(e.target.checked)} />{" "}{t("sharing.newSendForm.once")}
      </label>
      <div className="row wrap">
        <ValidSelect days={days} onChange={setDays} />
        {!once && (
          <label>
            {t("sharing.newSendForm.maxOpen")}
            <input type="number" min={1} value={max} onChange={(e) => setMax(e.target.value)} placeholder={t("sharing.newSendForm.unlimited")} />
          </label>
        )}
        <label>
          {t("sharing.newSendForm.passwordOptional")}
          <input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
      </div>
      {kind === "text" && (
        <label className="row">
          <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />{" "}{t("sharing.newSendForm.hideText")}
        </label>
      )}
      <div>
        <button className="btn btn-primary" disabled={create.isPending || !name || (kind === "file" ? !file : !text)}>
          {create.isPending ? t("common.busy") : t("sharing.newSendForm.create")}
        </button>
      </div>
      <ErrorBox error={create.error} />
    </form>
  );
}

export function ValidSelect({ days, onChange }: { days: number; onChange: (days: number) => void }) {
  const t = useT();
  return (
    <label>
      {t("sharing.validSelect.valid")}
      <select aria-label={t("sharing.validSelect.valid")} value={String(days)} onChange={(e) => onChange(Number(e.target.value))}>
        {VALID_CHOICES.map((c) => (
          <option key={c.days} value={String(c.days)}>
            {c.label}
          </option>
        ))}
      </select>
    </label>
  );
}
