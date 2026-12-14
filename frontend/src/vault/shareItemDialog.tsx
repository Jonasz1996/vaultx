/** Een kluisitem delen via een (eenmalige) link (backlog 119): de gekozen velden als Send. */
import { useMemo, useState, type FormEvent } from "react";
import { ErrorBox, Modal } from "../components/ui";
import { formatDate } from "../format";
import type { UserKey } from "./crypto";
import type { ItemView } from "./items";
import { SHARE_MAX_CHARS, shareParts, sharePreview, shareText } from "./shareItem";
import { LinkBox, useCreateSend, ValidSelect } from "./sendsDialog";
import { useT } from "../i18n";

export function ShareItemDialog({ item, userKey, onClose }: { item: ItemView; userKey: UserKey; onClose: () => void }) {
  const t = useT();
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
    <Modal title={t("sharing.shareItemDialog.title")} open onClose={onClose}>
      {made ? (
        <div className="stack">
          <LinkBox
            link={made.link}
            note={
              made.once
                ? t("sharing.shareItemDialog.madeOnce", { date: formatDate(made.until) })
                : t("sharing.shareItemDialog.made", { date: formatDate(made.until) })
            }
          />
          <p className="small muted">
            {t("sharing.shareItemDialog.passwordBefore")}{" "}<em>Sends…</em>{" "}{t("sharing.shareItemDialog.under")}{" "}
            <em>{t("sharing.shareItemDialog.openLinks")}</em>{t("sharing.shareItemDialog.passwordAfter")}
          </p>
          <div className="row">
            <button className="btn" onClick={() => setMade(null)}>
              {t("sharing.shareItemDialog.another")}
            </button>
            <button className="btn btn-primary" onClick={onClose}>
              {t("sharing.shareItemDialog.done")}
            </button>
          </div>
        </div>
      ) : (
        <form className="stack send-form" onSubmit={submit}>
          <p className="small muted">
            {t("sharing.shareItemDialog.intro")}
          </p>
          {parts.length === 0 ? (
            <p className="muted">{t("sharing.shareItemDialog.noFields")}</p>
          ) : (
            <fieldset className="send-share-parts">
              <legend>{t("sharing.shareItemDialog.what")}</legend>
              {parts.map((p) => (
                <label key={p.id} className="row">
                  <input type="checkbox" checked={picked.has(p.id)} onChange={(e) => toggle(p.id, e.target.checked)} />{" "}
                  {p.label} <span className="muted small mono">{sharePreview(p)}</span>
                </label>
              ))}
            </fieldset>
          )}
          <label>
            {t("sharing.shareItemDialog.nameForRecipient")}
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} required />
          </label>
          <label className="row">
            <input type="checkbox" checked={once} onChange={(e) => setOnce(e.target.checked)} />{" "}{t("sharing.shareItemDialog.once")}
          </label>
          <div className="row wrap">
            <ValidSelect days={days} onChange={setDays} />
            <label>
              {t("sharing.shareItemDialog.passwordOptional")}
              <input
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
          </div>
          <label className="row">
            <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />{" "}{t("sharing.shareItemDialog.hideContent")}
          </label>
          {tooLong && (
            <p className="error-box" role="alert">
              {t("sharing.shareItemDialog.tooMuch", { length: text.length, SHARE_MAX_CHARS })}
            </p>
          )}
          <div>
            <button className="btn btn-primary" disabled={create.isPending || !text || tooLong || !name.trim()}>
              {create.isPending ? t("common.busy") : t("sharing.shareItemDialog.create")}
            </button>
          </div>
          <ErrorBox error={create.error} />
        </form>
      )}
    </Modal>
  );
}
