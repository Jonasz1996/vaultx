import { useEffect, useState, type FormEvent } from "react";
import { downloadSendFile, openSend, parseSendHash, SendError, type OpenedSend } from "../vault/send";

function saveFile(name: string, data: Uint8Array<ArrayBuffer>) {
  const url = URL.createObjectURL(new Blob([data], { type: "application/octet-stream" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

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
  const [downloaded, setDownloaded] = useState(false);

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

  const download = async () => {
    if (!send || !link) return;
    setPending(true);
    setError(null);
    try {
      const file = await downloadSendFile(link, send);
      saveFile(file.name, file.data);
      setDownloaded(true);
    } catch (err) {
      setError(err instanceof SendError ? err : new SendError("Het bestand kon niet opgehaald worden.", "other"));
    } finally {
      setPending(false);
    }
  };

  const copy = async () => {
    if (!send) return;
    await navigator.clipboard.writeText(send.text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  return (
    <main className="login">
      <div className="login-card send-card">
        <img src="/favicon.svg" alt="" width={48} height={48} />
        <h1>{send ? send.name : "Gedeelde Send"}</h1>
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
        {send?.file && (
          <>
            {send.creator && <p className="muted small">Gedeeld door {send.creator}</p>}
            <p className="send-file">
              <strong>{send.file.name}</strong> <span className="muted">({send.file.sizeName})</span>
            </p>
            <div className="send-actions">
              <button className="btn btn-primary" disabled={pending} onClick={() => void download()}>
                {downloaded ? "Opnieuw downloaden" : "Downloaden"}
              </button>
            </div>
            {downloaded && <p className="muted small" role="status">Gedownload en ontsleuteld in je browser.</p>}
            {send.expirationDate && (
              <p className="muted small">Verloopt op {new Date(send.expirationDate).toLocaleString("nl-BE")}</p>
            )}
          </>
        )}
        {send && !send.file && (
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
          {send?.file ? "Het bestand" : "De tekst"} is versleuteld; de sleutel zit enkel in de link en komt nooit bij
          de server.
        </p>
      </div>
    </main>
  );
}
