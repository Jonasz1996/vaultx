import { useEffect, useState, type FormEvent } from "react";
import { openSend, parseSendHash, SendError, type OpenedSend } from "../vault/send";

/** Publieke pagina voor een Send-link (`/#/send/<id>/<sleutel>`): openen zonder account. */
export function SendReceivePage() {
  const [link] = useState(() => parseSendHash(window.location.hash));
  const [send, setSend] = useState<OpenedSend | null>(null);
  const [error, setError] = useState<SendError | null>(null);
  const [needsPassword, setNeedsPassword] = useState(false);
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(true);
  const [shown, setShown] = useState(false);
  const [copied, setCopied] = useState(false);

  const attempt = async (pw: string | null) => {
    if (!link) return;
    setPending(true);
    setError(null);
    try {
      const opened = await openSend(link, pw);
      setSend(opened);
      setShown(!opened.hidden);
      setNeedsPassword(false);
    } catch (err) {
      const e = err instanceof SendError ? err : new SendError("De Send kon niet geopend worden.", "other");
      if (e.kind === "password") setNeedsPassword(true);
      // Eerste poging zonder wachtwoord: enkel het veld tonen, geen foutmelding.
      if (!(e.kind === "password" && pw === null)) setError(e);
    } finally {
      setPending(false);
    }
  };

  useEffect(() => {
    void attempt(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password) void attempt(password);
  };

  const copy = async () => {
    if (!send) return;
    await navigator.clipboard.writeText(send.text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="login">
      <div className="login-card send-card">
        <img src="/favicon.svg" alt="" width={48} height={48} />
        <h1>{send ? send.name : "Gedeelde tekst"}</h1>
        {!link && <p className="error-box">Deze link is onvolledig. Kopieer de volledige link, met alles na het #-teken.</p>}
        {link && pending && !send && (
          <p className="muted" role="status">
            Openen…
          </p>
        )}
        {error && (
          <p className="error-box" role="alert">
            {error.message}
          </p>
        )}
        {needsPassword && !send && (
          <form className="login-form recovery" onSubmit={submit}>
            <label>
              Wachtwoord van de Send
              <input
                type="password"
                autoFocus
                autoComplete="off"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <button className="btn btn-primary btn-wide" disabled={pending || !password}>
              Openen
            </button>
          </form>
        )}
        {send && (
          <>
            {send.creator && <p className="muted small">Gedeeld door {send.creator}</p>}
            <textarea
              className="send-text"
              aria-label="Inhoud van de Send"
              readOnly
              rows={Math.min(12, Math.max(3, send.text.split("\n").length))}
              value={shown ? send.text : "•".repeat(Math.min(24, send.text.length))}
            />
            <div className="send-actions">
              {send.hidden && (
                <button className="btn btn-ghost" onClick={() => setShown((v) => !v)}>
                  {shown ? "Verbergen" : "Tonen"}
                </button>
              )}
              <button className="btn btn-primary" onClick={() => void copy()}>
                {copied ? "Gekopieerd" : "Kopiëren"}
              </button>
            </div>
            {send.expirationDate && (
              <p className="muted small">Verloopt op {new Date(send.expirationDate).toLocaleString("nl-BE")}</p>
            )}
          </>
        )}
        <p className="muted small">
          De tekst is versleuteld; de sleutel zit enkel in de link en komt nooit bij de server.
        </p>
      </div>
    </div>
  );
}
