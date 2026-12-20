// Het verschil tussen twee teksten, enkel de gewijzigde stukken met wat context (Configs-kluis en
// de versies van notities). `wrap` breekt lange regels af (lopende tekst) in plaats van opzij te
// scrollen (code).

import { useMemo } from "react";
import { diffHunks, lineDiff } from "../diff";
import { t } from "../i18n";

/** Verschil van `before` naar `after`, enkel de gewijzigde stukken met wat context. */
export function DiffView({
  before,
  after,
  label,
  wrap = false,
}: {
  before: string;
  after: string;
  label: string;
  wrap?: boolean;
}) {
  const lines = useMemo(() => lineDiff(before, after), [before, after]);
  if (!lines) return <p className="muted">{t("ui.diffView.tooBigToCompareIn")}</p>;
  const added = lines.filter((l) => l.kind === "add").length;
  const removed = lines.filter((l) => l.kind === "del").length;
  if (!added && !removed) return <p className="muted">{t("ui.diffView.noDifferenceInTheText")}</p>;
  return (
    <div className="code-diff-wrap">
      <p className="small diff-stats">
        <span className="diff-count-add">+{added}</span> <span className="diff-count-del">−{removed}</span> {t("ui.diffView.lines")}
      </p>
      <div className={wrap ? "code-diff wrap" : "code-diff"} role="region" aria-label={label} tabIndex={0}>
        {diffHunks(lines, 3).map((h, i) =>
          h.kind === "gap" ? (
            <div key={i} className="diff-gap">
              ⋯ {h.count} {h.count === 1 ? t("ui.diffView.unchangedLine") : t("ui.diffView.unchangedLines")}
            </div>
          ) : (
            <div key={i} className={`diff-line diff-${h.kind}`}>
              <span className="diff-no">{h.old ?? ""}</span>
              <span className="diff-no">{h.new ?? ""}</span>
              <span className="diff-sign">{h.kind === "add" ? "+" : h.kind === "del" ? "−" : " "}</span>
              <span className="diff-text">{h.text}</span>
            </div>
          ),
        )}
      </div>
    </div>
  );
}
