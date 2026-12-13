// Een gebruiker deactiveren (backlog 269): wat er gebeurt, en wie via Authentik inlogt, kan je meteen ook
// overal afmelden in Authentik. Enkel als je het aanvinkt; de authentik Default Admin slaat VaultX altijd over.
import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { UserDetail } from "../api/types";
import { userLabel } from "../format";
import { ErrorBox, Modal } from "./ui";

export interface AuthentikLogout {
  ended: number;
  accounts: string[];
  skipped: string[];
  not_found: number;
}

export interface DeactivateOutcome {
  tone: "info" | "warn";
  text: string;
  retry: boolean;
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** Wat de pagina na het deactiveren zegt, uit het antwoord van Authentik (of de fout). */
export function describeLogout(label: string, r: AuthentikLogout | { error: string }): DeactivateOutcome {
  if ("error" in r) {
    return {
      tone: "warn",
      text: `${label} is gedeactiveerd, maar afmelden in Authentik lukte niet: ${r.error}`,
      retry: true,
    };
  }
  const parts = [
    r.accounts.length
      ? `${label} is gedeactiveerd en afgemeld in Authentik: ${plural(r.ended, "sessie", "sessies")} beëindigd (${r.accounts.join(", ")}).`
      : `${label} is gedeactiveerd. In Authentik was er niemand om af te melden.`,
  ];
  if (r.skipped.length) {
    parts.push(`De authentik Default Admin (${r.skipped.join(", ")}) is overgeslagen: die meldt VaultX nooit af.`);
  }
  if (r.not_found) {
    parts.push(
      `${plural(r.not_found, "identiteit bestaat", "identiteiten bestaan")} niet (meer) in Authentik.`,
    );
  }
  return { tone: "info", text: parts.join(" "), retry: false };
}

export async function logoutInAuthentik(userId: string, label: string): Promise<DeactivateOutcome> {
  try {
    return describeLogout(label, await api.post<AuthentikLogout>(`/api/v1/users/${userId}/authentik-logout`, {}));
  } catch (e) {
    return describeLogout(label, { error: e instanceof ApiError || e instanceof Error ? e.message : String(e) });
  }
}

export function DeactivateDialog({
  user,
  open,
  onClose,
  onDone,
}: {
  user: UserDetail;
  open: boolean;
  onClose: () => void;
  onDone: (outcome: DeactivateOutcome | null) => void;
}) {
  const [alsoAuthentik, setAlsoAuthentik] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const label = userLabel(user);
  const viaAuthentik = user.has_authentik || (user.linked_identities ?? 0) > 0;

  const close = () => {
    setAlsoAuthentik(false);
    setError(null);
    onClose();
  };
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.patch(`/api/v1/users/${user.id}`, { is_active: false });
    } catch (e) {
      setError(e);
      setBusy(false);
      return;
    }
    // Gedeactiveerd: wat Authentik ook antwoordt, dat blijft zo.
    const outcome = viaAuthentik && alsoAuthentik ? await logoutInAuthentik(user.id, label) : null;
    setBusy(false);
    setAlsoAuthentik(false);
    onDone(outcome);
  };

  return (
    <Modal title={`${label} deactiveren`} open={open} onClose={close}>
      <p>
        {label} kan dan niet meer inloggen bij VaultX. Alle sessies in VaultX stoppen meteen en de Bitwarden-apps
        melden zich af. De kluis, de notities en de links blijven bewaard; activeren kan later weer.
      </p>
      {viaAuthentik && (
        <>
          <label className="check">
            <input type="checkbox" checked={alsoAuthentik} onChange={(e) => setAlsoAuthentik(e.target.checked)} />
            Ook overal afmelden in Authentik
          </label>
          <p className="muted small">
            Beëindigt de sessies van {label} in Authentik, ook van gekoppelde Authentik-accounts: apps achter Authentik
            vragen dan opnieuw om aan te melden. De authentik Default Admin (akadmin) slaat VaultX altijd over. Het
            Authentik-account zelf blijft actief; nieuwe aanmeldingen tegenhouden doe je in Authentik.
          </p>
        </>
      )}
      <ErrorBox error={error} />
      <div className="form-actions">
        <button className="btn" type="button" onClick={close} disabled={busy}>
          Annuleren
        </button>
        <button className="btn btn-danger" type="button" onClick={() => void run()} disabled={busy}>
          {busy ? "Bezig…" : "Deactiveren"}
        </button>
      </div>
    </Modal>
  );
}
