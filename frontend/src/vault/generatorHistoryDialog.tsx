// Generatorgeschiedenis (backlog 182): wat de generator in deze browser maakte, zoals Bitwarden.
// Vanuit de zijbalk om te kopiëren; vanuit de editor ook om een vorig wachtwoord terug te zetten
// (je zette het al op de site, maar het item werd niet bewaard).

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import { useCopy } from "./clipboard";
import { HISTORY_MAX, clearHistory, loadHistory, type HistoryEntry } from "./generatorHistory";
import { useWebVault } from "./webSession";

export function GeneratorHistoryDialog({ onClose, onUse }: { onClose: () => void; onUse?: (password: string) => void }) {
  const { key, email } = useWebVault();
  const [data, setData] = useState<{ entries: HistoryEntry[]; unreadable: number } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [shown, setShown] = useState<ReadonlySet<number>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const { copied, copy } = useCopy();

  useEffect(() => {
    if (!key || !email) return;
    let alive = true;
    loadHistory(email, key).then(
      (d) => alive && setData(d),
      (e: unknown) => alive && setError(e),
    );
    return () => {
      alive = false;
    };
  }, [key, email]);

  const wipe = async () => {
    if (email) await clearHistory(email);
    setData({ entries: [], unreadable: 0 });
    setConfirming(false);
  };
  const toggle = (n: number) => {
    const next = new Set(shown);
    if (!next.delete(n)) next.add(n);
    setShown(next);
  };

  const total = data ? data.entries.length + data.unreadable : 0;
  // In een portaal: de editor is een <form>, en een knop in de dialoog mag dat formulier niet versturen.
  return createPortal(
    <Modal title="Generatorgeschiedenis" open onClose={onClose}>
      <div className="form">
        <p className="small muted">
          De laatste {HISTORY_MAX} wachtwoorden en wachtzinnen die je hier met de generator maakte, nieuwste eerst.
          Ze staan versleuteld met de sleutel van je kluis, enkel in deze browser.
        </p>
        <ErrorBox error={error} />
        {!data && !error && <Loading />}
        {data && data.entries.length === 0 && data.unreadable === 0 && (
          <p className="muted">
            Nog niets: wat je met <em>Genereren</em> maakt, komt hier.
          </p>
        )}
        {data && data.entries.length > 0 && (
          <ul className="wv-gen-history" aria-label="Gemaakte wachtwoorden">
            {data.entries.map((h, n) => {
              const when = formatDate(new Date(h.date).toISOString());
              const label = `Gemaakt ${when} (${n + 1})`;
              return (
                <li key={n} className="wv-field">
                  <div className="wv-field-label muted small">Gemaakt {when}</div>
                  <div className="wv-field-row">
                    <span className="wv-field-value mono">{shown.has(n) ? h.password : "••••••••••••"}</span>
                    <span className="wv-field-actions">
                      <button
                        type="button"
                        className="btn btn-ghost"
                        onClick={() => toggle(n)}
                        aria-label={`${shown.has(n) ? "Verbergen" : "Tonen"}: ${label}`}
                      >
                        {shown.has(n) ? "Verbergen" : "Tonen"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        onClick={() => void copy(label, h.password)}
                        aria-label={`${copied === label ? "Gekopieerd" : "Kopiëren"}: ${label}`}
                      >
                        {copied === label ? "Gekopieerd" : "Kopiëren"}
                      </button>
                      {onUse && (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          onClick={() => onUse(h.password)}
                          aria-label={`Gebruiken: ${label}`}
                        >
                          Gebruiken
                        </button>
                      )}
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {data && data.unreadable > 0 && (
          <p className="small muted">
            {data.unreadable === 1 ? "1 ouder wachtwoord is" : `${data.unreadable} oudere wachtwoorden zijn`} versleuteld
            met een vorige sleutel van je kluis en gaat niet meer open.
          </p>
        )}
        <div className="form-actions row">
          {total > 0 &&
            (confirming ? (
              <>
                <button type="button" className="btn" onClick={() => setConfirming(false)}>
                  Annuleren
                </button>
                <button type="button" className="btn btn-danger" onClick={() => void wipe()}>
                  Zeker? Alles wissen
                </button>
              </>
            ) : (
              <button type="button" className="btn btn-ghost" onClick={() => setConfirming(true)}>
                Wissen
              </button>
            ))}
          <button type="button" className="btn btn-primary" onClick={onClose}>
            Sluiten
          </button>
        </div>
      </div>
    </Modal>,
    document.body,
  );
}
