import { useEffect, useState } from "react";

export const CLIPBOARD_CLEAR_MS = 30_000;

/** Kopiëren met "Gekopieerd" bij de knop, en het klembord na 30 seconden weer leeg. */
export function useCopy() {
  const [copied, setCopied] = useState<string | null>(null);
  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(null), 1500);
    return () => window.clearTimeout(t);
  }, [copied]);
  const copy = async (label: string, value: string) => {
    await navigator.clipboard.writeText(value);
    setCopied(label);
    // Zoals Bitwarden: het klembord na 30 seconden leegmaken, zodat een gekopieerd wachtwoord
    // of TOTP-code er niet blijft staan na het vergrendelen. Faalt stil zonder focus.
    window.setTimeout(() => void navigator.clipboard.writeText("").catch(() => {}), CLIPBOARD_CLEAR_MS);
  };
  return { copied, copy };
}
