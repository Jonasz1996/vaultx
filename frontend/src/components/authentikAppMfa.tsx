// Toegang > Tweede factor per app (backlog 228): vraagt de aanmeldflow van elke app in Authentik een tweede
// factor? Apps waar een wachtwoord volstaat bovenaan. Enkel voor instantiebeheerders, enkel lezen.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikAppMfa, AuthentikAppMfaApp, MfaVerdict } from "../api/types";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

const VERDICT: Record<MfaVerdict, { label: string; tone: "good" | "warn" | "bad" | "neutral"; hint: string }> = {
  none: { label: "geen", tone: "bad", hint: "Een wachtwoord volstaat." },
  optional: {
    label: "optioneel",
    tone: "warn",
    hint: "Enkel wie in Authentik een toestel heeft, moet het gebruiken; de rest komt binnen met een wachtwoord.",
  },
  conditional: { label: "een beleid beslist", tone: "warn", hint: "Een beleid op de MFA-stap beslist of ze loopt." },
  required: { label: "verplicht", tone: "good", hint: "Zonder tweede factor geen toegang." },
  unknown: { label: "onbekend", tone: "neutral", hint: "De flow is niet te lezen." },
};

const CLASSES: Record<string, string> = {
  totp: "TOTP",
  webauthn: "WebAuthn",
  static: "herstelcodes",
  duo: "Duo",
  sms: "sms",
  email: "e-mail",
};

const BIND = new Set(["ldap", "radius"]);

export function AuthentikAppMfaCard() {
  const q = useQuery({
    queryKey: ["authentik-app-mfa"],
    queryFn: () => api.get<AuthentikAppMfa>("/api/v1/authentik-mfa/apps"),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  return (
    <Card
      id="tweede-factor-per-app"
      title="Tweede factor per app"
      actions={
        <button
          className="btn small"
          onClick={() => void q.refetch()}
          disabled={q.isFetching}
          aria-label="Opnieuw nakijken: tweede factor per app"
        >
          {q.isFetching ? "Bezig…" : "Opnieuw nakijken"}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && <AppMfaBody d={q.data} />}
    </Card>
  );
}

function AppMfaBody({ d }: { d: AuthentikAppMfa }) {
  if (d.missing_rights.length > 0)
    return (
      <div className="warn-box small">
        <p>{d.error}</p>
        <p>Geef het VaultX-serviceaccount in Authentik deze leesrechten (via zijn rol), of gebruik een token van een beheerder:</p>
        <ul>
          {d.missing_rights.map((r) => (
            <li key={r}>
              <code>{r}</code>
            </li>
          ))}
        </ul>
      </div>
    );
  if (!d.authentik) return <p className="small muted">{d.error ?? "Authentik is niet bereikbaar."}</p>;
  const df = d.default_flow;
  const always = d.counts.required ?? 0;
  return (
    <>
      {df && (
        <p className="small">
          Aanmelden bij Authentik zelf (<code>{df.slug}</code>
          {df.fallback ? ": de brand heeft geen aanmeldflow, Authentik neemt de eerste" : ""}):{" "}
          <Badge tone={VERDICT[df.verdict].tone}>{VERDICT[df.verdict].label}</Badge> {VERDICT[df.verdict].hint}
        </p>
      )}
      {d.weakest_flow && (
        <div className="warn-box small">
          <p>
            De aanmeldflow <code>{d.weakest_flow.slug}</code>
            {d.weakest_flow.apps.length > 0 && <> (van {d.weakest_flow.apps.join(", ")})</>} vraagt minder dan die
            van de brand. Wie zich daar aanmeldt, heeft een sessie die ook voor de andere apps geldt.
          </p>
        </div>
      )}
      {d.apps.length === 0 ? (
        <Empty>Geen apps met een provider in Authentik.</Empty>
      ) : (
        <>
          <p className="small">
            <strong>
              {always} van {d.apps.length}
            </strong>{" "}
            apps vragen altijd een tweede factor. Apps waar een wachtwoord volstaat, staan bovenaan.
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>App</th>
                  <th>Soort</th>
                  <th>Flow</th>
                  <th>Tweede factor</th>
                  <th>Opmerking</th>
                  <th>
                    <span className="sr-only">In Authentik</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {d.apps.map((a) => (
                  <AppRow key={a.slug} a={a} />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="small muted">
        Alleen lezen. Een Authentik-sessie geldt voor alle apps; LDAP en RADIUS binden elke keer apart. Een tweede
        factor verplichten doe je in Authentik: in de MFA-stap van de aanmeldflow zet je <em>Not configured action</em>{" "}
        op <em>Force the user to configure an authenticator</em>. Voor één app zet je een MFA-stap in zijn
        autorisatieflow: die loopt bij elke toegang.
      </p>
    </>
  );
}

function AppRow({ a }: { a: AuthentikAppMfaApp }) {
  const v = VERDICT[a.verdict];
  const classes = a.classes.map((c) => CLASSES[c] ?? c).join(", ");
  return (
    <tr>
      <td>
        {a.name}
        {a.name !== a.slug && <div className="small muted">{a.slug}</div>}
      </td>
      <td>{a.kind_label}</td>
      <td className="small">
        {a.flow ? <code>{a.flow}</code> : "—"}
        {BIND.has(a.kind) ? (
          <div className="muted">bindflow</div>
        ) : (
          a.own_flow && <div className="muted">eigen aanmeldflow</div>
        )}
      </td>
      <td>
        <Badge tone={v.tone}>{a.every_visit ? "verplicht, bij elke toegang" : v.label}</Badge>
        {a.verdict !== "none" && classes && <div className="small muted">{classes}</div>}
      </td>
      <td className="small">
        {a.notes.length > 0 ? a.notes.map((n) => <div key={n}>{n}</div>) : v.hint}
      </td>
      <td>
        {a.link && (
          <a href={a.link} target="_blank" rel="noreferrer">
            Openen in Authentik<span className="sr-only">: {a.name}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
