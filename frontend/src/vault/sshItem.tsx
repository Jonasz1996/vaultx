// SSH-kluis in de webkluis (plugin ssh-kluis, backlog 118): bij een SSH-item een nieuwe sleutel
// maken, de publieke sleutel en vingerafdruk afleiden uit de geplakte private sleutel, en de
// sleutel koppelen aan logins (eigen velden vx:login). Bij een login staan de gekoppelde sleutels.

import { useEffect, useId, useRef, useState } from "react";
import type { ItemView } from "./items";
import {
  type NewKeyKind,
  SSH_LOGIN_FIELD,
  SshKeyError,
  describePrivateKey,
  generateSshKey,
  linkedLoginIds,
  parsePublicKeyLine,
  sshKeysForLogin,
  sshTargets,
  toB64,
  withLinkedLogins,
} from "./sshkeys";
import { useT } from "../i18n";

/** Velden die de SSH-kluis zelf toont (en dus niet bij Eigen velden). */
export function isSshLinkField(item: Pick<ItemView, "type">, name: string): boolean {
  return item.type === 5 && name.trim() === SSH_LOGIN_FIELD;
}

function targetsText(login: ItemView): string {
  return sshTargets(
    login.login.uris.map((u) => u.uri),
    login.login.username,
  )
    .map((target) => `${target.user ? `${target.user}@` : ""}${target.host}${target.port ? `:${target.port}` : ""}`)
    .join(", ");
}

/** In de weergave: bij een SSH-item de logins, bij een login de SSH-sleutels. */
export function SshLinks({ item, items, onOpen }: { item: ItemView; items: ItemView[]; onOpen: (id: string) => void }) {
  const t = useT();
  if (item.type === 5) {
    const ids = linkedLoginIds(item);
    if (!ids.length) return null;
    return (
      <div className="wv-group">
        <div className="wv-group-head">{t("items.sshLinks.belongsTo")}</div>
        <ul className="plain-links">
          {ids.map((id) => {
            const login = items.find((i) => i.id === id);
            return (
              <li key={id} className="small">
                {login ? (
                  <>
                    <button type="button" className="btn-link" onClick={() => onOpen(id)}>
                      {login.name}
                    </button>
                    {login.deletedDate && <span className="muted">{" "}{t("items.sshLinks.inTrash")}</span>}
                    {targetsText(login) && <span className="muted mono"> {targetsText(login)}</span>}
                  </>
                ) : (
                  <span className="muted">{t("items.sshLinks.goneLogin")}</span>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    );
  }
  if (item.type !== 1) return null;
  const keys = sshKeysForLogin(items, item.id);
  if (!keys.length) return null;
  return (
    <div className="wv-group">
      <div className="wv-group-head">{t("items.sshLinks.sshKeys")}</div>
      <ul className="plain-links">
        {keys.map((k) => (
          <li key={k.id} className="small">
            <button type="button" className="btn-link" onClick={() => onOpen(k.id)}>
              {k.name}
            </button>{" "}
            <span className="muted mono">{k.sshKey.keyFingerprint}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** De publieke regel houden als die al bij deze sleutel hoort (eigen commentaar blijft staan). */
function keepLine(current: string, derived: string): string {
  const a = parsePublicKeyLine(current);
  const b = parsePublicKeyLine(derived);
  return a && b && toB64(a.blob) === toB64(b.blob) ? current : derived;
}

type Derived = { ok: true } | { ok: false; message: string } | null;

/** Het deel van de editor voor een SSH-sleutel. */
export function SshKeyEditor({
  v,
  setV,
  items,
}: {
  v: ItemView;
  setV: (update: (cur: ItemView) => ItemView) => void;
  items: ItemView[];
}) {
  const t = useT();
  const [kind, setKind] = useState<NewKeyKind>("ed25519");
  const [busy, setBusy] = useState(false);
  const [derived, setDerived] = useState<Derived>(null);
  const [error, setError] = useState<string | null>(null);
  const name = useRef(v.name);
  name.current = v.name;
  const id = useId();
  const setSsh = (patch: Partial<ItemView["sshKey"]>) => setV((cur) => ({ ...cur, sshKey: { ...cur.sshKey, ...patch } }));

  // Na het plakken (of bij het openen): publieke sleutel en vingerafdruk uit de private sleutel.
  const privateKey = v.sshKey.privateKey;
  useEffect(() => {
    if (!privateKey.trim()) {
      setDerived(null);
      return;
    }
    let stale = false;
    const timer = setTimeout(() => {
      describePrivateKey(privateKey, name.current)
        .then((d) => {
          if (stale) return;
          setV((cur) =>
            cur.sshKey.privateKey !== privateKey
              ? cur
              : { ...cur, sshKey: { ...cur.sshKey, publicKey: keepLine(cur.sshKey.publicKey, d.publicKey), keyFingerprint: d.keyFingerprint } },
          );
          setDerived({ ok: true });
        })
        .catch((err: unknown) => {
          if (!stale) setDerived({ ok: false, message: err instanceof SshKeyError ? err.message : t("items.sshKeyEditor.unreadable") });
        });
    }, 250);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [privateKey, setV, t]);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const g = await generateSshKey(kind, name.current || "vaultx");
      setV((cur) => ({ ...cur, sshKey: { privateKey: g.privateKey, publicKey: g.publicKey, keyFingerprint: g.keyFingerprint } }));
    } catch {
      setError(
        kind === "ed25519"
          ? t("items.sshKeyEditor.noEd25519")
          : t("items.sshKeyEditor.createFailed"),
      );
    } finally {
      setBusy(false);
    }
  };

  const linked = linkedLoginIds(v);
  const logins = items
    .filter((i) => i.type === 1 && !i.deletedDate && !linked.includes(i.id))
    .sort((a, b) => a.name.localeCompare(b.name, "nl"));
  const setLinks = (ids: string[]) => setV((cur) => ({ ...cur, fields: withLinkedLogins(cur.fields, ids) }));
  const locked = derived?.ok === true;

  return (
    <>
      {!privateKey.trim() && (
        <div className="field">
          <span>{t("items.sshKeyEditor.newKey")}</span>
          <div className="row">
            <select aria-label={t("items.sshKeyEditor.keyType")} value={kind} onChange={(e) => setKind(e.target.value as NewKeyKind)}>
              <option value="ed25519">{t("items.sshKeyEditor.ed25519")}</option>
              <option value="rsa4096">{t("items.sshKeyEditor.rsa")}</option>
            </select>
            <button type="button" className="btn" disabled={busy} onClick={() => void generate()}>
              {busy ? t("items.sshKeyEditor.creating") : t("items.sshKeyEditor.create")}
            </button>
          </div>
          <small className="muted">
            {t("items.sshKeyEditor.createdHint")}
          </small>
          {error && <small className="error-text">{error}</small>}
        </div>
      )}
      {/* Uitleg en fouten staan buiten het label (aria-describedby), zodat ze niet in de naam van het veld zitten. */}
      <div className="field">
        <label htmlFor={`${id}-priv`}>{t("items.sshKeyEditor.privateKey")}</label>
        <textarea
          id={`${id}-priv`}
          rows={5}
          className="mono"
          value={privateKey}
          aria-describedby={derived?.ok === false ? `${id}-priv-fout` : undefined}
          onChange={(e) => setSsh({ privateKey: e.target.value })}
        />
        {derived?.ok === false && (
          <small id={`${id}-priv-fout`} className="error-text" role="alert">
            {derived.message}
          </small>
        )}
      </div>
      <div className="field">
        <label htmlFor={`${id}-pub`}>{t("items.sshKeyEditor.publicKey")}</label>
        <textarea
          id={`${id}-pub`}
          rows={2}
          className="mono"
          readOnly={locked}
          aria-describedby={locked ? `${id}-pub-uitleg` : undefined}
          value={v.sshKey.publicKey}
          onChange={(e) => setSsh({ publicKey: e.target.value })}
        />
        {locked && (
          <small id={`${id}-pub-uitleg`} className="muted">
            {t("items.sshKeyEditor.publicHint")}
          </small>
        )}
      </div>
      <label className="field">
        <span>{t("items.sshKeyEditor.fingerprint")}</span>
        <input className="mono" readOnly={locked} value={v.sshKey.keyFingerprint} onChange={(e) => setSsh({ keyFingerprint: e.target.value })} />
      </label>
      <div className="field">
        <span>{t("items.sshKeyEditor.belongsTo")}</span>
        {linked.length > 0 && (
          <ul className="plain-links">
            {linked.map((id) => {
              const login = items.find((i) => i.id === id);
              return (
                <li key={id} className="row small">
                  <span>{login ? login.name : t("items.sshKeyEditor.goneLogin")}</span>
                  {login && targetsText(login) && <span className="muted mono">{targetsText(login)}</span>}
                  <button
                    type="button"
                    className="btn btn-ghost"
                    aria-label={t("items.sshKeyEditor.unlink", { name: login?.name ?? t("items.sshKeyEditor.thisLogin") })}
                    onClick={() => setLinks(linked.filter((x) => x !== id))}
                  >
                    ×
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <select
          aria-label={t("items.sshKeyEditor.link")}
          value=""
          onChange={(e) => e.target.value && setLinks([...linked, e.target.value])}
          disabled={!logins.length}
        >
          <option value="">{logins.length ? t("items.sshKeyEditor.linkMenu") : t("items.sshKeyEditor.noLogins")}</option>
          {logins.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
              {l.login.username ? ` (${l.login.username})` : ""}
            </option>
          ))}
        </select>
        <small className="muted">
          {t("items.sshKeyEditor.linkHintBefore")}{" "}<code>{t("items.sshKeyEditor.sshExample")}</code>{" "}{t("items.sshKeyEditor.linkHintAfter")}
        </small>
      </div>
    </>
  );
}
