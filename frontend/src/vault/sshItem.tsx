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

/** Velden die de SSH-kluis zelf toont (en dus niet bij Eigen velden). */
export function isSshLinkField(item: Pick<ItemView, "type">, name: string): boolean {
  return item.type === 5 && name.trim() === SSH_LOGIN_FIELD;
}

function targetsText(login: ItemView): string {
  return sshTargets(
    login.login.uris.map((u) => u.uri),
    login.login.username,
  )
    .map((t) => `${t.user ? `${t.user}@` : ""}${t.host}${t.port ? `:${t.port}` : ""}`)
    .join(", ");
}

/** In de weergave: bij een SSH-item de logins, bij een login de SSH-sleutels. */
export function SshLinks({ item, items, onOpen }: { item: ItemView; items: ItemView[]; onOpen: (id: string) => void }) {
  if (item.type === 5) {
    const ids = linkedLoginIds(item);
    if (!ids.length) return null;
    return (
      <div className="wv-group">
        <div className="wv-group-head">Hoort bij</div>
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
                    {login.deletedDate && <span className="muted"> (in prullenbak)</span>}
                    {targetsText(login) && <span className="muted mono"> {targetsText(login)}</span>}
                  </>
                ) : (
                  <span className="muted">Een login die verwijderd is of die je niet (meer) ziet</span>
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
      <div className="wv-group-head">SSH-sleutels</div>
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
          if (!stale) setDerived({ ok: false, message: err instanceof SshKeyError ? err.message : "Deze sleutel kon niet gelezen worden" });
        });
    }, 250);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [privateKey, setV]);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const g = await generateSshKey(kind, name.current || "vaultx");
      setV((cur) => ({ ...cur, sshKey: { privateKey: g.privateKey, publicKey: g.publicKey, keyFingerprint: g.keyFingerprint } }));
    } catch {
      setError(
        kind === "ed25519"
          ? "Deze browser kan geen Ed25519-sleutel maken. Kies RSA 4096 of gebruik een recentere browser."
          : "De sleutel kon niet gemaakt worden",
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
          <span>Nieuwe sleutel</span>
          <div className="row">
            <select aria-label="Soort sleutel" value={kind} onChange={(e) => setKind(e.target.value as NewKeyKind)}>
              <option value="ed25519">Ed25519 (aanbevolen)</option>
              <option value="rsa4096">RSA 4096 (voor oudere toestellen)</option>
            </select>
            <button type="button" className="btn" disabled={busy} onClick={() => void generate()}>
              {busy ? "Sleutel maken…" : "Sleutel maken"}
            </button>
          </div>
          <small className="muted">
            In je browser gemaakt; enkel versleuteld gaat hij naar VaultX. Of plak hieronder een bestaande private sleutel.
          </small>
          {error && <small className="error-text">{error}</small>}
        </div>
      )}
      {/* Uitleg en fouten staan buiten het label (aria-describedby), zodat ze niet in de naam van het veld zitten. */}
      <div className="field">
        <label htmlFor={`${id}-priv`}>Private sleutel</label>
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
        <label htmlFor={`${id}-pub`}>Publieke sleutel</label>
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
            Uit de private sleutel; dit zet je op de server in ~/.ssh/authorized_keys.
          </small>
        )}
      </div>
      <label className="field">
        <span>Vingerafdruk</span>
        <input className="mono" readOnly={locked} value={v.sshKey.keyFingerprint} onChange={(e) => setSsh({ keyFingerprint: e.target.value })} />
      </label>
      <div className="field">
        <span>Hoort bij</span>
        {linked.length > 0 && (
          <ul className="plain-links">
            {linked.map((id) => {
              const login = items.find((i) => i.id === id);
              return (
                <li key={id} className="row small">
                  <span>{login ? login.name : "Een login die verwijderd is of die je niet (meer) ziet"}</span>
                  {login && targetsText(login) && <span className="muted mono">{targetsText(login)}</span>}
                  <button
                    type="button"
                    className="btn btn-ghost"
                    aria-label={`Koppeling met ${login?.name ?? "deze login"} weghalen`}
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
          aria-label="Login koppelen"
          value=""
          onChange={(e) => e.target.value && setLinks([...linked, e.target.value])}
          disabled={!logins.length}
        >
          <option value="">{logins.length ? "Login koppelen…" : "Geen (andere) logins"}</option>
          {logins.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
              {l.login.username ? ` (${l.login.username})` : ""}
            </option>
          ))}
        </select>
        <small className="muted">
          Bv. de login van de server waar deze sleutel op staat. Een website <code>ssh://gebruiker@host</code> bij die login
          zegt waar de sleutel gebruikt wordt.
        </small>
      </div>
    </>
  );
}
