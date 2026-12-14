import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { Card, ErrorBox } from "./ui";
import { useT } from "../i18n";

type Result = { redirect_url: string; sessions: number; devices: number; unlock_devices: number };

/** Overal afmelden: alle VaultX-sessies, Bitwarden-apparaten en ontgrendelapparaten in één keer. */
export function LogoutEverywhereCard() {
  const t = useT();
  const [confirm, setConfirm] = useState(false);
  const run = useMutation({
    mutationFn: () => api.post<Result>("/auth/logout-everywhere"),
    onSuccess: (r) => window.location.assign(r.redirect_url),
  });
  return (
    <Card title={t("myvault.logoutEverywhereCard.title")}>
      <p className="small">
        {t("myvault.logoutEverywhereCard.intro")}
      </p>
      <p className="small muted">
        {t("myvault.logoutEverywhereCard.apiKeys")}
      </p>
      <ErrorBox error={run.error} />
      <div className="row wrap">
        {confirm ? (
          <>
            <button className="btn" onClick={() => setConfirm(false)}>
              {t("common.cancel")}
            </button>
            <button className="btn btn-danger" disabled={run.isPending} onClick={() => run.mutate()}>
              {run.isPending ? t("common.busy") : t("myvault.logoutEverywhereCard.confirm")}
            </button>
          </>
        ) : (
          <button className="btn" onClick={() => setConfirm(true)}>
            {t("myvault.logoutEverywhereCard.button")}
          </button>
        )}
      </div>
    </Card>
  );
}
