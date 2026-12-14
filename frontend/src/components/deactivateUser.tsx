// Een gebruiker deactiveren (backlog 269): wat er gebeurt, en wie via Authentik inlogt, kan je meteen ook
// overal afmelden in Authentik. Enkel als je het aanvinkt; de authentik Default Admin slaat VaultX altijd over.
import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { UserDetail } from "../api/types";
import { userLabel } from "../format";
import { t, useT } from "../i18n";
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

/** Wat de pagina na het deactiveren zegt, uit het antwoord van Authentik (of de fout). */
export function describeLogout(label: string, r: AuthentikLogout | { error: string }): DeactivateOutcome {
  if ("error" in r) {
    return {
      tone: "warn",
      text: t("users.deactivate.logoutFailed", { name: label, error: r.error }),
      retry: true,
    };
  }
  const parts = [
    r.accounts.length
      ? t("users.deactivate.loggedOut", { name: label, count: r.ended, accounts: r.accounts.join(", ") })
      : t("users.deactivate.nobody", { name: label }),
  ];
  if (r.skipped.length) {
    parts.push(t("users.deactivate.skipped", { accounts: r.skipped.join(", ") }));
  }
  if (r.not_found) {
    parts.push(t("users.deactivate.notFound", { count: r.not_found }));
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
  const tr = useT();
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
    <Modal title={tr("users.deactivate.title", { name: label })} open={open} onClose={close}>
      <p>
        {tr("users.deactivate.intro", { name: label })}
      </p>
      {viaAuthentik && (
        <>
          <label className="check">
            <input type="checkbox" checked={alsoAuthentik} onChange={(e) => setAlsoAuthentik(e.target.checked)} />
            {tr("users.deactivate.alsoAuthentik")}
          </label>
          <p className="muted small">
            {tr("users.deactivate.authentikHelp", { name: label })}
          </p>
        </>
      )}
      <ErrorBox error={error} />
      <div className="form-actions">
        <button className="btn" type="button" onClick={close} disabled={busy}>
          {tr("common.cancel")}
        </button>
        <button className="btn btn-danger" type="button" onClick={() => void run()} disabled={busy}>
          {busy ? tr("common.busy") : tr("users.deactivate.button")}
        </button>
      </div>
    </Modal>
  );
}
