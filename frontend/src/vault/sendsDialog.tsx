/** Sends in de webkluis (backlog 29): tekst delen via een link, zonder Bitwarden-app. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import type { UserKey } from "./crypto";
import { decryptSend, encryptNewSend, type RawSend, type SendView } from "./send";
import { useWebVault } from "./webSession";

const SENDS_KEY = ["webvault", "sends"];
export const DELETE_CHOICES = [1, 2, 7, 14, 30];

export function sendStatus(s: Pick<SendView, "accessCount" | "maxAccessCount" | "disabled" | "expirationDate">, now = new Date()): string {
  if (s.disabled) return "uitgezet";
  if (s.expirationDate && new Date(s.expirationDate) <= now) return "verlopen";
  if (s.maxAccessCount !== null && s.accessCount >= s.maxAccessCount) return "op";
  return s.maxAccessCount !== null ? `${s.accessCount} van ${s.maxAccessCount} keer geopend` : `${s.accessCount} keer geopend`;
}

export function SendsDialog({ userKey, onClose }: { userKey: UserKey; onClose: () => void }) {
  const { request } = useWebVault();
  const qc = useQueryClient();
  const [created, setCreated] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const sends = useQuery({
    queryKey: SENDS_KEY,
    refetchOnMount: "always",
    queryFn: async () => {
      const list = await request<{ data: RawSend[] }>("GET", "/api/sends");
      const out: (SendView | { id: string; broken: true; raw: RawSend })[] = [];
      for (const raw of list.data) {
        try {
          out.push(await decryptSend(raw, userKey, window.location.origin));
        } catch {
          // Eén beschadigde Send mag de lijst niet breken: tonen, zodat je hem kan verwijderen.
          out.push({ id: raw.id, broken: true, raw });
        }
      }
      return out;
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => request("DELETE", `/api/sends/${id}`),
    onSettled: () => qc.invalidateQueries({ queryKey: SENDS_KEY }),
  });
  const copy = async (link: string) => {
    await navigator.clipboard.writeText(link);
    setCopied(link);
    window.setTimeout(() => setCopied(null), 2000);
  };

  return (
    <Modal title="Sends" open onClose={onClose} wide>
      <p className="small muted">
        Deel een wachtwoord of tekst met iemand zonder VaultX: die opent de link in de browser. De sleutel zit enkel in de
        link, de server ziet de tekst nooit. Sends verdwijnen vanzelf na de gekozen tijd.
      </p>
      <NewSendForm
        userKey={userKey}
        onCreated={(link) => {
          setCreated(link);
          void qc.invalidateQueries({ queryKey: SENDS_KEY });
        }}
      />
      {created && (
        <div className="info-box row wrap" role="status">
          <span>Send gemaakt. Kopieer de link nu en geef hem door.</span>
          <input className="mono" readOnly aria-label="Link van de nieuwe Send" value={created} onFocus={(e) => e.target.select()} />
          <button className="btn btn-primary" onClick={() => void copy(created)}>
            {copied === created ? "Gekopieerd" : "Link kopiëren"}
          </button>
        </div>
      )}
      <h3>Mijn Sends</h3>
      {sends.isLoading && <Loading />}
      <ErrorBox error={sends.error ?? remove.error} />
      {sends.data?.length === 0 && <Empty>Nog geen Sends.</Empty>}
      {!!sends.data?.length && (
        <ul className="plain-list">
          {sends.data.map((s) =>
            "broken" in s ? (
              <li key={s.id} className="row wrap">
                <span className="muted">(Send niet te ontsleutelen)</span>
                <button className="btn btn-ghost" onClick={() => remove.mutate(s.id)}>
                  Verwijderen
                </button>
              </li>
            ) : (
            <li key={s.id} className="row wrap">
              <span>
                <strong>{s.name}</strong> <Badge>{sendStatus(s)}</Badge>
                {s.hasPassword && <Badge tone="info">wachtwoord</Badge>}{" "}
                <span className="muted small">weg op {formatDate(s.deletionDate)}</span>
              </span>
              <span className="row">
                <button className="btn" onClick={() => void copy(s.link)} aria-label={`Link van ${s.name} kopiëren`}>
                  {copied === s.link ? "Gekopieerd" : "Link kopiëren"}
                </button>
                <button
                  className="btn btn-ghost"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(s.id)}
                  aria-label={`${s.name} verwijderen`}
                >
                  Verwijderen
                </button>
              </span>
            </li>
            ),
          )}
        </ul>
      )}
    </Modal>
  );
}

function NewSendForm({ userKey, onCreated }: { userKey: UserKey; onCreated: (link: string) => void }) {
  const { request } = useWebVault();
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [hidden, setHidden] = useState(false);
  const [password, setPassword] = useState("");
  const [max, setMax] = useState("");
  const [days, setDays] = useState(7);
  const create = useMutation({
    mutationFn: async () => {
      const body = await encryptNewSend(
        { name, text, hidden, password, maxAccessCount: max ? Number(max) : null, deleteInDays: days, hideEmail: false },
        userKey,
      );
      const raw = await request<RawSend>("POST", "/api/sends", body);
      return (await decryptSend(raw, userKey, window.location.origin)).link;
    },
    onSuccess: (link) => {
      setName("");
      setText("");
      setPassword("");
      setMax("");
      setHidden(false);
      onCreated(link);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name && text) create.mutate();
  };
  return (
    <form className="stack send-form" onSubmit={submit}>
      <h3>Nieuwe Send</h3>
      <label>
        Naam
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} required />
      </label>
      <label>
        Tekst
        <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} required />
      </label>
      <div className="row wrap">
        <label>
          Verwijderen na
          <select aria-label="Verwijderen na" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {DELETE_CHOICES.map((d) => (
              <option key={d} value={d}>
                {d === 1 ? "1 dag" : `${d} dagen`}
              </option>
            ))}
          </select>
        </label>
        <label>
          Hoogstens zo vaak openen
          <input type="number" min={1} value={max} onChange={(e) => setMax(e.target.value)} placeholder="onbeperkt" />
        </label>
        <label>
          Wachtwoord (optioneel)
          <input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
      </div>
      <label className="row">
        <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> Tekst pas tonen na een klik
      </label>
      <div>
        <button className="btn btn-primary" disabled={create.isPending || !name || !text}>
          {create.isPending ? "Bezig…" : "Send maken"}
        </button>
      </div>
      <ErrorBox error={create.error} />
    </form>
  );
}
