// Mijn kluis > Apps, apparaten en beveiliging: na hoeveel minuten zonder activiteit de kluis in deze browser
// vergrendelt (backlog 266). Geldt meteen, ook voor een kluis die al open is in een ander tabblad.
import { useState } from "react";
import { Card } from "../components/ui";
import { useT } from "../i18n";
import { DEFAULT_LOCK_MINUTES, LOCK_CHOICES, setLockMinutes, useLockMinutes } from "./lockTimeout";

export function lockLabel(t: ReturnType<typeof useT>, minutes: number): string {
  return minutes % 60 === 0
    ? t("vault.lock.hours", { count: minutes / 60 })
    : t("vault.lock.minutes", { count: minutes });
}

export function LockTimeoutCard() {
  const t = useT();
  const minutes = useLockMinutes();
  const [saved, setSaved] = useState(false);
  return (
    <Card title={t("vault.lock.title")}>
      <p className="muted">{t("vault.lock.intro")}</p>
      <div className="form" style={{ maxWidth: 320 }}>
        <label className="field">
          <span>{t("vault.lock.label")}</span>
          <select
            value={minutes}
            onChange={(e) => {
              setLockMinutes(Number(e.target.value));
              setSaved(true);
            }}
          >
            {LOCK_CHOICES.map((m) => (
              <option key={m} value={m}>
                {m === DEFAULT_LOCK_MINUTES
                  ? t("vault.lock.default", { time: lockLabel(t, m) })
                  : lockLabel(t, m)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {saved && (
        <p className="small" role="status">
          {t("vault.lock.saved")}
        </p>
      )}
      <p className="small muted">{t("vault.lock.note")}</p>
    </Card>
  );
}
