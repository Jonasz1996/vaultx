// F3: "Mijn apps": enkel de apps waar Authentik je binnenlaat, plus apps met een eigen login.
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { RequestAccess, type Requestable } from "../components/accessRequests";
import { Badge, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";

interface MyApp {
  application_id: string;
  organization_id: string;
  organization_name: string;
  name: string;
  url: string | null;
  domain: string | null;
  login: "authentik" | "ldap" | "own" | "unknown";
  note: string;
}

interface MyApps {
  authentik: boolean;
  error: string | null;
  linked: boolean;
  apps: MyApp[];
  requestable: Requestable[];
}

const LOGIN: Record<MyApp["login"], { label: string; tone: "good" | "neutral" | "warn" }> = {
  authentik: { label: "via Authentik", tone: "good" },
  ldap: { label: "Authentik-wachtwoord", tone: "good" },
  own: { label: "eigen login", tone: "neutral" },
  unknown: { label: "misschien", tone: "warn" },
};

function Tile({ app }: { app: MyApp }) {
  const login = LOGIN[app.login];
  const body = (
    <>
      <div className="row">
        {app.domain && <img src={`/icons/${encodeURIComponent(app.domain)}/icon.png`} alt="" width={32} height={32} />}
        <strong>{app.name}</strong>
      </div>
      <div className="small muted">{app.domain ?? app.organization_name}</div>
      <Badge tone={login.tone} title={app.note}>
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
          <Link to="/vault">Wachtwoord in je kluis</Link>
        </div>
      )}
    </div>
  );
}

export function MyAppsPage() {
  const q = useQuery({ queryKey: ["my-apps"], queryFn: () => api.get<MyApps>("/api/v1/me/apps") });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const d = q.data;
  if (!d) return null;
  return (
    <>
      <PageHeader
        title="Mijn apps"
        subtitle="De apps waar Authentik je binnenlaat, en apps met een eigen login. Eén klik om te openen."
      />
      {d.error && <div className="warn-box">Authentik niet gelezen ({d.error}): VaultX toont alles wat kan.</div>}
      {d.authentik && !d.linked && (
        <div className="warn-box">
          Je VaultX-account hangt niet aan een Authentik-gebruiker (je logde niet in via Authentik). Je ziet enkel apps
          die iedereen mag openen en apps met een eigen login.
        </div>
      )}
      {d.apps.length === 0 ? (
        <Empty>Geen apps gevonden. Vraag een beheerder om je aan een organisatie of team toe te voegen.</Empty>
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
