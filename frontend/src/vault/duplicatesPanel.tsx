/**
 * Gezondheid > Dubbele items (grote update 18/12, punt 5): per groep de items en *Samenvoegen*.
 * Het item dat blijft krijgt alles van de andere (zie duplicates.ts); de andere gaan naar de
 * prullenbak. Alles in de browser, zoals bewerken.
 */
import { useState } from "react";
import { ErrorBox } from "../components/ui";
import { useT } from "../i18n";
import { planMerge, type DuplicateGroup } from "./duplicates";
import { encryptCipher, type RawCipher } from "./items";
import type { UserKey } from "./crypto";
import { useWebVault } from "./webSession";

export function DuplicatesPanel({
  groups,
  userKey,
  onSelect,
  onDone,
}: {
  groups: DuplicateGroup[];
  userKey: UserKey;
  onSelect: (id: string) => void;
  onDone: () => Promise<unknown>;
}) {
  const t = useT();
  const { request } = useWebVault();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);

  const mergeOne = async (g: DuplicateGroup) => {
    const plan = planMerge(g.items);
    const body = await encryptCipher(plan.merged, userKey);
    await request<RawCipher>("PUT", `/api/ciphers/${plan.merged.id}`, body);
    // Pas na het bewaren: de andere naar de prullenbak (terug te zetten).
    for (const id of plan.trash) await request("PUT", `/api/ciphers/${id}/delete`);
    return plan;
  };

  const run = async (list: DuplicateGroup[], key: string) => {
    setBusy(key);
    setError(null);
    setDone(null);
    let merged = 0;
    let kept = 0;
    try {
      for (const g of list) {
        const plan = await mergeOne(g);
        merged += plan.trash.length;
        kept += plan.kept.length;
      }
      setDone(
        kept
          ? t("items.duplicates.doneKept", { count: merged, kept })
          : t("items.duplicates.done", { count: merged }),
      );
    } catch (e) {
      setError(e);
    } finally {
      await onDone();
      setBusy(null);
    }
  };

  return (
    <div className="wv-duplicates">
      <p className="muted">{t("items.duplicates.hint")}</p>
      {groups.length > 1 && (
        <button
          className="btn"
          disabled={busy !== null}
          onClick={() => confirm(t("items.duplicates.confirmAll", { count: groups.length })) && void run(groups, "*")}
        >
          {busy === "*" ? t("common.busy") : t("items.duplicates.mergeAll", { count: groups.length })}
        </button>
      )}
      {done && <p role="status">{done}</p>}
      <ErrorBox error={error} />
      <ul className="wv-dup-groups">
        {groups.map((g) => {
          const plan = planMerge(g.items);
          return (
            <li key={g.key}>
              <div>
                <strong>{g.site}</strong>
                {g.username && <span className="muted"> · {g.username}</span>}
                <span className="muted"> · {t("items.duplicates.count", { count: g.items.length })}</span>
              </div>
              <div className="small">
                {g.items.map((i, n) => (
                  <span key={i.id}>
                    {n > 0 && ", "}
                    <button className="btn btn-link" onClick={() => onSelect(i.id)}>
                      {i.name}
                    </button>
                    {i.id === plan.merged.id && <span className="muted"> ({t("items.duplicates.stays")})</span>}
                  </span>
                ))}
              </div>
              <button
                className="btn btn-ghost"
                disabled={busy !== null}
                onClick={() => confirm(t("items.duplicates.confirmOne", { name: plan.merged.name, count: plan.trash.length })) && void run([g], g.key)}
              >
                {busy === g.key ? t("common.busy") : t("items.duplicates.merge")}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
