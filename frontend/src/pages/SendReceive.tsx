import { useEffect, useState, type FormEvent } from "react";
import {
  checkSend,
  downloadSendFile,
  openSend,
  parseSendHash,
  parseSharedText,
  SendError,
  type OpenedSend,
  type SendTicket,
} from "../vault/send";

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

const dots = (s: string) => "•".repeat(Math.min(24, Math.max(6, s.length)));

/** Vooraf, bij een link die beperkt opent: eerst een klik, zodat een linkvoorbeeld hem niet opgebruikt. */
function confirmText(t: SendTicket): string {
  if (t.once) return "Deze link werkt maar één keer. Na het openen wist VaultX de inhoud van de server.";
  if (t.remaining === 1) return "Deze link werkt nog maar één keer.";
  return `Deze link werkt nog ${t.remaining} keer.`;
}

/** Publieke pagina voor een Send-link (`/#/send/<id>/<sleutel>`): openen zonder account. */
export function SendReceivePage() {
  const [link] = useState(() => parseSendHash(window.location.hash));
  const [send, setSend] = useState<OpenedSend | null>(null);
  const [error, setError] = useState<SendError | null>(null);
  const [needsPassword, setNeedsPassword] = useState(false);
  const [confirm, setConfirm] = useState<SendTicket | null>(null);
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(true);
  const [shown, setShown] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);
  const [downloaded, setDownloaded] = useState(false);

  const fail = (err: unknown, pw: string | null) => {
    const e = err instanceof SendError ? err : new SendError("De Send kon niet geopend worden.", "other");
    if (e.kind === "password") setNeedsPassword(true);
    // Eerste poging zonder wachtwoord: enkel het veld tonen, geen foutmelding.
    if (!(e.kind === "password" && pw === null)) setError(e);
  };

  const attempt = async (pw: string | null) => {
    if (!link) return;
    setPending(true);
    setError(null);
    try {
      const opened = await openSend(link, pw);
      setSend(opened);
      setShown(!opened.hidden);
      setNeedsPassword(false);
      setConfirm(null);
    } catch (err) {
      fail(err, pw);
    } finally {
      setPending(false);
    }
  };

  useEffect(() => {
    if (!link) return;
    // Eerst kijken (telt niet): een beperkte link opent pas na een klik.
    checkSend(link, null)
      .then((ticket) => {
        if (ticket.remaining === null) return attempt(null);
        setConfirm(ticket);
        setPending(false);
      })
      .catch((err) => {
        fail(err, null);
        setPending(false);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- eenmalig bij het openen van de link; attempt en fail horen bij de eerste weergave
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

  const copy = async (what: string, value: string) => {
    await navigator.clipboard.writeText(value);
    setCopied(what);
    window.setTimeout(() => setCopied(null), 2000);
  };

  const shared = send && !send.file ? parseSharedText(send.text) : null;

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
        {confirm && !send && !error && (
          <>
            <p className="info-box">{confirmText(confirm)} Open hem pas als je de inhoud nu nodig hebt.</p>
            <div className="send-actions">
              <button className="btn btn-primary" disabled={pending} onClick={() => void attempt(null)}>
                Openen
              </button>
            </div>
          </>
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
              <button className="btn btn-primary" disabled={pending || (send.once && downloaded)} onClick={() => void download()}>
                {downloaded ? "Opnieuw downloaden" : "Downloaden"}
              </button>
            </div>
            {downloaded && <p className="muted small" role="status">Gedownload en ontsleuteld in je browser.</p>}
            {send.once && (
              <p className="info-box small">
                Deze link is eenmalig: na het downloaden wist VaultX het bestand van de server en werkt de link niet meer.
              </p>
            )}
            {send.expirationDate && (
              <p className="muted small">Verloopt op {new Date(send.expirationDate).toLocaleString("nl-BE")}</p>
            )}
          </>
        )}
        {send && shared && (
          <>
            {send.creator && <p className="muted small">Gedeeld door {send.creator}</p>}
            {shared.fields.length > 0 && (
              <dl className="send-fields">
                {shared.fields.map((f, n) => (
                  <div key={n} className="send-field">
                    <dt>{f.label}</dt>
                    <dd>
                      <input className="mono" readOnly aria-label={f.label} value={shown ? f.value : dots(f.value)} />
                      <button
                        className="btn"
                        onClick={() => void copy(`f${n}`, f.value)}
                        aria-label={`${copied === `f${n}` ? "Gekopieerd" : "Kopiëren"}: ${f.label}`}
                      >
                        {copied === `f${n}` ? "Gekopieerd" : "Kopiëren"}
                      </button>
                    </dd>
                  </div>
                ))}
              </dl>
            )}
            {(shared.rest || shared.fields.length === 0) && (
              <textarea
                className="send-text"
                aria-label="Inhoud van de Send"
                readOnly
                rows={Math.min(12, Math.max(3, shared.rest.split("\n").length))}
                value={shown ? shared.rest : dots(shared.rest)}
              />
            )}
            <div className="send-actions">
              {send.hidden && (
                <button className="btn btn-ghost" onClick={() => setShown((v) => !v)}>
                  {shown ? "Verbergen" : "Tonen"}
                </button>
              )}
              <button className="btn btn-primary" onClick={() => void copy("all", send.text)}>
                {copied === "all" ? "Gekopieerd" : shared.fields.length > 0 ? "Alles kopiëren" : "Kopiëren"}
              </button>
            </div>
            {send.once && (
              <p className="info-box small" role="status">
                Deze link was eenmalig: de inhoud is nu van de server gewist en de link werkt niet meer. Kopieer wat je
                nodig hebt voor je deze pagina sluit.
              </p>
            )}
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
