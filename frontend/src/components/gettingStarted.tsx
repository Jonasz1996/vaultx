import { usePluginOn } from "../api/hooks";
/** Backlog 46: "Aan de slag", een checklist voor wie net een kluis heeft. Verdwijnt als alles klaar is. */
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { EMERGENCY_KEY } from "../vault/emergency";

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
  const apps = s.devices.filter((d) => !d.revoked_at && !d.name.startsWith("VaultX-webkluis"));
  return [
    { id: "vault", title: "Kluis activeren", done: s.enrolled, how: "Kies een master password hierboven." },
    {
      id: "app",
      title: "Een Bitwarden-app of -extensie koppelen",
      done: apps.length > 0,
      how: (
        <>
          Server-URL <code>{s.server_url}</code>: <Link to="/vault/settings">uitleg om een app te koppelen</Link>.
        </>
      ),
    },
    {
      id: "2fa",
      title: "Tweestapsverificatie aanzetten",
      done: s.two_factor_enabled,
      how: (
        <>
          Authenticator-app of beveiligingssleutel: <Link to="/vault/settings">tweede stap instellen</Link>.
        </>
      ),
    },
    {
      id: "emergency",
      title: "Noodtoegang instellen",
      done: (emergencyGranted ?? 0) > 0,
      how: "Een vertrouwd persoon die bij je kluis kan als jou iets overkomt: Items > Noodtoegang…",
    },
  ];
}

export function GettingStarted({ status }: { status: VaultStatus }) {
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
          Aan de slag ({done} van {steps.length})
        </h2>
        <button className="btn btn-ghost" onClick={hide}>
          Verbergen
        </button>
      </div>
      <ol className="getting-started-steps">
        {steps.map((x) => (
          <li key={x.id} className={x.done ? "done" : undefined}>
            <span aria-hidden="true">{x.done ? "✓" : "○"}</span>{" "}
            <strong>{x.title}</strong>
            <span className="sr-only">{x.done ? " (klaar)" : " (nog te doen)"}</span>
            {!x.done && <div className="small muted">{x.how}</div>}
          </li>
        ))}
      </ol>
      <p className="small muted">
        Meer uitleg: <code>docs/aan-de-slag.md</code> in de repo van VaultX.
      </p>
    </section>
  );
}
