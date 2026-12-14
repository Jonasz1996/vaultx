import { usePluginOn } from "../api/hooks";
/** Backlog 46: "Aan de slag", een checklist voor wie net een kluis heeft. Verdwijnt als alles klaar is. */
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { EMERGENCY_KEY } from "../vault/emergency";
import { isWebVaultDevice } from "../vault/webSession";
import { t, useT } from "../i18n";

const HIDE_KEY = "vaultx.aan-de-slag.verborgen";

function hidden(): boolean {
  try {
    return window.localStorage.getItem(HIDE_KEY) === "1";
  } catch {
    return false;
  }
}

export interface Step {
  id: string;
  title: string;
  done: boolean;
  how: ReactNode;
}

export function gettingStartedSteps(s: VaultStatus, emergencyGranted: number | null): Step[] {
  const apps = s.devices.filter((d) => !d.revoked_at && !isWebVaultDevice(d.name));
  return [
    { id: "vault", title: t("myvault.gettingStartedSteps.activate"), done: s.enrolled, how: t("myvault.gettingStartedSteps.activateHint") },
    {
      id: "app",
      title: t("myvault.gettingStartedSteps.connect"),
      done: apps.length > 0,
      how: (
        <>
          {t("myvault.gettingStartedSteps.serverUrl")}{" "}<code>{s.server_url}</code>: <Link to="/vault/settings">{t("myvault.gettingStartedSteps.connectHow")}</Link>.
        </>
      ),
    },
    {
      id: "2fa",
      title: t("myvault.gettingStartedSteps.twoStep"),
      done: s.two_factor_enabled,
      how: (
        <>
          {t("myvault.gettingStartedSteps.twoStepHint")}{" "}<Link to="/vault/settings">{t("myvault.gettingStartedSteps.twoStepLink")}</Link>.
        </>
      ),
    },
    {
      id: "emergency",
      title: t("myvault.gettingStartedSteps.emergency"),
      done: (emergencyGranted ?? 0) > 0,
      how: t("myvault.gettingStartedSteps.emergencyHint"),
    },
  ];
}

export function GettingStarted({ status }: { status: VaultStatus }) {
  const t = useT();
  const [isHidden, setHidden] = useState(hidden);
  const emergencyOn = usePluginOn("noodtoegang");
  const emergency = useQuery({
    queryKey: EMERGENCY_KEY,
    queryFn: () => api.get<{ granted: unknown[] }>("/api/v1/me/vault/emergency"),
    enabled: status.enrolled && !isHidden && emergencyOn,
  });
  if (isHidden || !status.enrolled) return null;
  const steps = gettingStartedSteps(status, emergency.data ? emergency.data.granted.length : null).filter(
    (x) => emergencyOn || x.id !== "emergency",
  );
  const done = steps.filter((x) => x.done).length;
  if (done === steps.length || (emergencyOn && emergency.isLoading)) return null;
  const hide = () => {
    try {
      window.localStorage.setItem(HIDE_KEY, "1");
    } catch {
      /* privévenster: enkel voor nu verbergen */
    }
    setHidden(true);
  };
  return (
    <section className="card getting-started" aria-labelledby="getting-started-title">
      <div className="card-head">
        <h2 id="getting-started-title">
          {t("myvault.gettingStarted.title", { done, length: steps.length })}
        </h2>
        <button className="btn btn-ghost" onClick={hide}>
          {t("myvault.gettingStarted.hide")}
        </button>
      </div>
      <ol className="getting-started-steps">
        {steps.map((x) => (
          <li key={x.id} className={x.done ? "done" : undefined}>
            <span aria-hidden="true">{x.done ? "✓" : "○"}</span>{" "}
            <strong>{x.title}</strong>
            <span className="sr-only">{t(x.done ? "myvault.gettingStarted.done" : "myvault.gettingStarted.todo")}</span>
            {!x.done && <div className="small muted">{x.how}</div>}
          </li>
        ))}
      </ol>
      <p className="small muted">
        {t("myvault.gettingStarted.more")}{" "}<code>docs/aan-de-slag.md</code>{" "}{t("myvault.gettingStarted.inRepo")}
      </p>
    </section>
  );
}
