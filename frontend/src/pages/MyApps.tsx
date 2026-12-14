// F3: "Mijn apps": enkel de apps waar Authentik je binnenlaat, plus apps met een eigen login. Teksten in
// de namespace apps (ook voor components/accessRequests).
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { RequestAccess, type Requestable } from "../components/accessRequests";
import { Badge, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { described, useT } from "../i18n";

interface MyApp {
  application_id: string;
  organization_id: string;
  organization_name: string;
  name: string;
  url: string | null;
  domain: string | null;
  login: "authentik" | "ldap" | "own" | "unknown";
  /** Uitleg van de server (Nederlands); de webinterface toont die van ``LOGIN`` in de taal van de gebruiker. */
  note: string;
}

interface MyApps {
  authentik: boolean;
  error: string | null;
  linked: boolean;
  apps: MyApp[];
  requestable: Requestable[];
}

const LOGIN = described<"good" | "neutral" | "warn">("apps.myApps.login", {
  authentik: "good",
  ldap: "good",
  own: "neutral",
  unknown: "warn",
});

/** Het pictogram van de website; lukt dat niet (bv. de app staat achter forward-auth), dan de eerste letter. */
function AppIcon({ app }: { app: MyApp }) {
  const [failed, setFailed] = useState(false);
  if (app.domain && !failed)
    return (
      <img
        className="app-icon"
        src={`/icons/${encodeURIComponent(app.domain)}/icon.png`}
        alt=""
        width={32}
        height={32}
        onError={() => setFailed(true)}
      />
    );
  return (
    <span className="app-icon app-icon-letter" aria-hidden>
      {Array.from(app.name.trim())[0]?.toUpperCase() ?? "?"}
    </span>
  );
}

function Tile({ app }: { app: MyApp }) {
  const t = useT();
  const login = LOGIN[app.login];
  const body = (
    <>
      <div className="row">
        <AppIcon app={app} />
        <strong>{app.name}</strong>
      </div>
      <div className="small muted">{app.domain ?? app.organization_name}</div>
      <Badge tone={login.tone} title={login.hint}>
        {login.label}
      </Badge>
    </>
  );
  return (
    <div className="card app-tile">
      {app.url ? (
        <a href={app.url} target="_blank" rel="noreferrer">
          {body}
        </a>
      ) : (
        body
      )}
      {app.login === "own" && (
        <div className="small">
          <Link to="/vault">{t("apps.myApps.passwordInVault")}</Link>
        </div>
      )}
    </div>
  );
}

export function MyAppsPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["my-apps"], queryFn: () => api.get<MyApps>("/api/v1/me/apps") });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const d = q.data;
  if (!d) return null;
  return (
    <>
      <PageHeader title={t("apps.myApps.title")} subtitle={t("apps.myApps.subtitle")} />
      {d.error && <div className="warn-box">{t("apps.myApps.authentikError", { error: d.error })}</div>}
      {d.authentik && !d.linked && <div className="warn-box">{t("apps.myApps.notLinked")}</div>}
      {d.apps.length === 0 ? (
        <Empty>{t("apps.myApps.empty")}</Empty>
      ) : (
        <div className="app-tiles">
          {d.apps.map((a) => (
            <Tile key={a.application_id} app={a} />
          ))}
        </div>
      )}
      <RequestAccess apps={d.requestable} />
    </>
  );
}
