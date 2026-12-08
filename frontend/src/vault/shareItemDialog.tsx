/** Een kluisitem delen via een (eenmalige) link (backlog 119): de gekozen velden als Send. */
import { useMemo, useState, type FormEvent } from "react";
import { ErrorBox, Modal } from "../components/ui";
import { formatDate } from "../format";
import type { UserKey } from "./crypto";
import type { ItemView } from "./items";
import { SHARE_MAX_CHARS, shareParts, sharePreview, shareText } from "./shareItem";
import { LinkBox, useCreateSend, ValidSelect } from "./sendsDialog";

export function ShareItemDialog({ item, userKey, onClose }: { item: ItemView; userKey: UserKey; onClose: () => void }) {
  const parts = useMemo(() => shareParts(item), [item]);
  const [picked, setPicked] = useState<Set<string>>(() => new Set(parts.filter((p) => p.preselect).map((p) => p.id)));
  const [name, setName] = useState(item.name);
  const [once, setOnce] = useState(true);
  const [days, setDays] = useState(1);
  const [password, setPassword] = useState("");
  const [hidden, setHidden] = useState(true);
  const [made, setMade] = useState<{ link: string; until: string; once: boolean } | null>(null);
  const create = useCreateSend(userKey);
  const text = shareText(parts, picked);
  const tooLong = text.length > SHARE_MAX_CHARS;

  const toggle = (id: string, on: boolean) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!text || tooLong || !name.trim()) return;
    const until = new Date(Date.now() + days * 86_400_000).toISOString();
    create.mutate(
      { name: name.trim(), text, hidden, password, once, maxAccessCount: null, deleteInDays: days, hideEmail: false },
      { onSuccess: (link) => setMade({ link, until, once }) },
    );
  };

  return (
    <Modal title="Delen via link" open onClose={onClose}>
      {made ? (
        <div className="stack">
          <LinkBox
            link={made.link}
            note={
              made.once
                ? `Link gemaakt. Hij werkt één keer, uiterlijk tot ${formatDate(made.until)}; daarna is de inhoud weg.`
                : `Link gemaakt. Hij werkt tot ${formatDate(made.until)}.`
            }
          />
          <p className="small muted">
            Geef een wachtwoord via een ander kanaal door dan de link. Je ziet de link bij <em>Sends…</em> onder{" "}
            <em>Open links</em>, en kan hem daar intrekken.
          </p>
          <div className="row">
            <button className="btn" onClick={() => setMade(null)}>
              Nog een link maken
            </button>
            <button className="btn btn-primary" onClick={onClose}>
              Klaar
            </button>
          </div>
        </div>
      ) : (
        <form className="stack send-form" onSubmit={submit}>
          <p className="small muted">
            Voor iemand zonder VaultX: die ziet de gekozen velden in de browser, elk met een kopieerknop. De sleutel zit
            enkel in de link; de server kan de inhoud niet lezen.
          </p>
          {parts.length === 0 ? (
            <p className="muted">Dit item heeft geen velden om te delen.</p>
          ) : (
            <fieldset className="send-share-parts">
              <legend>Wat deel je?</legend>
              {parts.map((p) => (
                <label key={p.id} className="row">
                  <input type="checkbox" checked={picked.has(p.id)} onChange={(e) => toggle(p.id, e.target.checked)} />{" "}
                  {p.label} <span className="muted small mono">{sharePreview(p)}</span>
                </label>
              ))}
            </fieldset>
          )}
          <label>
            Naam die de ontvanger ziet
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} required />
          </label>
          <label className="row">
            <input type="checkbox" checked={once} onChange={(e) => setOnce(e.target.checked)} /> Eenmalig: de link werkt
            één keer, daarna wist VaultX de inhoud
          </label>
          <div className="row wrap">
            <ValidSelect days={days} onChange={setDays} />
            <label>
              Wachtwoord (optioneel)
              <input
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
          </div>
          <label className="row">
            <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> Inhoud pas tonen na
            een klik
          </label>
          {tooLong && (
            <p className="error-box" role="alert">
              Te veel om in één link te delen ({text.length} tekens, hoogstens {SHARE_MAX_CHARS}). Kies minder velden.
            </p>
          )}
          <div>
            <button className="btn btn-primary" disabled={create.isPending || !text || tooLong || !name.trim()}>
              {create.isPending ? "Bezig…" : "Link maken"}
            </button>
          </div>
          <ErrorBox error={create.error} />
        </form>
      )}
    </Modal>
  );
}
