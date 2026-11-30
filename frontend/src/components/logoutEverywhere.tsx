import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { Card, ErrorBox } from "./ui";

type Result = { redirect_url: string; sessions: number; devices: number; unlock_devices: number };

/** Overal afmelden: alle VaultX-sessies, Bitwarden-apparaten en ontgrendelapparaten in één keer. */
export function LogoutEverywhereCard() {
  const [confirm, setConfirm] = useState(false);
  const run = useMutation({
    mutationFn: () => api.post<Result>("/auth/logout-everywhere"),
    onSuccess: (r) => window.location.assign(r.redirect_url),
  });
  return (
    <Card title="Overal afmelden">
      <p className="small">
        Telefoon kwijt of een vreemd apparaat in de lijst? Dit meldt je in één keer af op elke browser (ook deze), in
        elke Bitwarden-app en -extensie (die vragen daarna opnieuw je master password; "2FA onthouden" vervalt) en op
        elk apparaat dat met Authentik ontgrendelt. Daarna ga je naar Authentik om ook daar af te melden.
      </p>
      <p className="small muted">
        Je API-sleutels voor dashboards blijven werken; trek die apart in op je gebruikerspagina. Je kluis en je master
        password veranderen niet.
      </p>
      <ErrorBox error={run.error} />
      <div className="row wrap">
        {confirm ? (
          <>
            <button className="btn" onClick={() => setConfirm(false)}>
              Annuleren
            </button>
            <button className="btn btn-danger" disabled={run.isPending} onClick={() => run.mutate()}>
              {run.isPending ? "Bezig…" : "Ja, overal afmelden"}
            </button>
          </>
        ) : (
          <button className="btn" onClick={() => setConfirm(true)}>
            Overal afmelden…
          </button>
        )}
      </div>
    </Card>
  );
}
