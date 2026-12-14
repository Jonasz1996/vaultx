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
import { useT } from "../i18n";

export function GeneratorHistoryDialog({ onClose, onUse }: { onClose: () => void; onUse?: (password: string) => void }) {
  const t = useT();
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
    <Modal title={t("items.generatorHistoryDialog.title")} open onClose={onClose}>
      <div className="form">
        <p className="small muted">
          {t("items.generatorHistoryDialog.intro", { max: HISTORY_MAX })}
        </p>
        <ErrorBox error={error} />
        {!data && !error && <Loading />}
        {data && data.entries.length === 0 && data.unreadable === 0 && (
          <p className="muted">
            {t("items.generatorHistoryDialog.emptyBefore")}{" "}<em>{t("items.generatorHistoryDialog.generate")}</em>{" "}{t("items.generatorHistoryDialog.emptyAfter")}
          </p>
        )}
        {data && data.entries.length > 0 && (
          <ul className="wv-gen-history" aria-label={t("items.generatorHistoryDialog.list")}>
            {data.entries.map((h, n) => {
              const when = formatDate(new Date(h.date).toISOString());
              const label = t("items.generatorHistoryDialog.createdN", { when, n: n + 1 });
              return (
                <li key={n} className="wv-field">
                  <div className="wv-field-label muted small">{t("items.generatorHistoryDialog.created", { when })}</div>
                  <div className="wv-field-row">
                    <span className="wv-field-value mono">{shown.has(n) ? h.password : "••••••••••••"}</span>
                    <span className="wv-field-actions">
                      <button
                        type="button"
                        className="btn btn-ghost"
                        onClick={() => toggle(n)}
                        aria-label={`${shown.has(n) ? t("items.generatorHistoryDialog.hide") : t("items.generatorHistoryDialog.show")}: ${label}`}
                      >
                        {shown.has(n) ? t("items.generatorHistoryDialog.hide") : t("items.generatorHistoryDialog.show")}
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        onClick={() => void copy(label, h.password)}
                        aria-label={`${copied === label ? t("common.copied") : t("common.copy")}: ${label}`}
                      >
                        {copied === label ? t("common.copied") : t("common.copy")}
                      </button>
                      {onUse && (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          onClick={() => onUse(h.password)}
                          aria-label={t("items.generatorHistoryDialog.useLabel", { label })}
                        >
                          {t("items.generatorHistoryDialog.use")}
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
            {t("items.generatorHistoryDialog.unreadable", { count: data.unreadable })}
          </p>
        )}
        <div className="form-actions row">
          {total > 0 &&
            (confirming ? (
              <>
                <button type="button" className="btn" onClick={() => setConfirming(false)}>
                  {t("common.cancel")}
                </button>
                <button type="button" className="btn btn-danger" onClick={() => void wipe()}>
                  {t("items.generatorHistoryDialog.confirmClear")}
                </button>
              </>
            ) : (
              <button type="button" className="btn btn-ghost" onClick={() => setConfirming(true)}>
                {t("items.generatorHistoryDialog.clear")}
              </button>
            ))}
          <button type="button" className="btn btn-primary" onClick={onClose}>
            {t("common.close")}
          </button>
        </div>
      </div>
    </Modal>,
    document.body,
  );
}
