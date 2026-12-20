// Toegang > Tweede factor per app (backlog 228): vraagt de aanmeldflow van elke app in Authentik een tweede
// factor? Apps waar een wachtwoord volstaat bovenaan. Enkel voor instantiebeheerders, enkel lezen.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikAppMfa, AuthentikAppMfaApp, MfaVerdict } from "../api/types";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";
import { t } from "../i18n";

const VERDICT: Record<MfaVerdict, { label: string; tone: "good" | "warn" | "bad" | "neutral"; hint: string }> = {
  none: { get label() { return t("authentikUi.authentikAppMfa.none"); }, tone: "bad", get hint() { return t("authentikUi.authentikAppMfa.aPasswordIsEnough"); } },
  optional: {
    get label() { return t("authentikUi.authentikAppMfa.optional"); },
    tone: "warn",
    get hint() { return t("authentikUi.authentikAppMfa.onlyWhoeverHasADevice"); },
  },
  conditional: { get label() { return t("authentikUi.authentikAppMfa.aPolicyDecides"); }, tone: "warn", get hint() { return t("authentikUi.authentikAppMfa.aPolicyOnTheMfa"); } },
  required: { get label() { return t("authentikUi.authentikAppMfa.required"); }, tone: "good", get hint() { return t("authentikUi.authentikAppMfa.noAccessWithoutASecond"); } },
  unknown: { get label() { return t("authentikUi.authentikAppMfa.unknown"); }, tone: "neutral", get hint() { return t("authentikUi.authentikAppMfa.theFlowCanTBe"); } },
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
      title={t("authentikUi.authentikAppMfa.secondFactorPerApp")}
      actions={
        <button
          className="btn small"
          onClick={() => void q.refetch()}
          disabled={q.isFetching}
          aria-label={t("authentikUi.authentikAppMfa.checkAgainSecondFactorPer")}
        >
          {q.isFetching ? t("authentikUi.authentikAppMfa.working") : t("authentikUi.authentikAppMfa.checkAgain")}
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
        <p>{t("authentikUi.authentikAppMfa.giveTheVaultxServiceAccount")}</p>
        <ul>
          {d.missing_rights.map((r) => (
            <li key={r}>
              <code>{r}</code>
            </li>
          ))}
        </ul>
      </div>
    );
  if (!d.authentik) return <p className="small muted">{d.error ?? t("authentikUi.authentikAppMfa.authentikIsNotReachable")}</p>;
  const df = d.default_flow;
  const always = d.counts.required ?? 0;
  return (
    <>
      {df && (
        <p className="small">
          {t("authentikUi.authentikAppMfa.signingInToAuthentikItself")}<code>{df.slug}</code>
          {df.fallback ? t("authentikUi.authentikAppMfa.theBrandHasNoAuthentication") : ""}):{" "}
          <Badge tone={VERDICT[df.verdict].tone}>{VERDICT[df.verdict].label}</Badge> {VERDICT[df.verdict].hint}
        </p>
      )}
      {d.weakest_flow && (
        <div className="warn-box small">
          <p>
            {t("authentikUi.authentikAppMfa.theAuthenticationFlow")} <code>{d.weakest_flow.slug}</code>
            {d.weakest_flow.apps.length > 0 && <> ({t("authentikUi.authentikAppMfa.ofApps", { apps: d.weakest_flow.apps.join(", ") })})</>} {t("authentikUi.authentikAppMfa.asksForLessThanThe")}
          </p>
        </div>
      )}
      {d.apps.length === 0 ? (
        <Empty>{t("authentikUi.authentikAppMfa.noAppsWithAProvider")}</Empty>
      ) : (
        <>
          <p className="small">
            <strong>
              {t("authentikUi.authentikAppMfa.xOfY", { x: always, y: d.apps.length })}
            </strong>{" "}
            {t("authentikUi.authentikAppMfa.appsAlwaysAskForA")}
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>App</th>
                  <th>{t("authentikUi.authentikAppMfa.kind")}</th>
                  <th>Flow</th>
                  <th>{t("authentikUi.authentikAppMfa.secondFactor")}</th>
                  <th>{t("authentikUi.authentikAppMfa.note")}</th>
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
        {t("authentikUi.authentikAppMfa.readOnlyAnAuthentikSession")} <em>Not configured action</em>{" "}
        {t("authentikUi.authentikAppMfa.on")} <em>Force the user to configure an authenticator</em>{t("authentikUi.authentikAppMfa.forOneAppYouPut")}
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
          a.own_flow && <div className="muted">{t("authentikUi.authentikAppMfa.ownAuthenticationFlow")}</div>
        )}
      </td>
      <td>
        <Badge tone={v.tone}>{a.every_visit ? t("authentikUi.authentikAppMfa.requiredOnEveryAccess") : v.label}</Badge>
        {a.verdict !== "none" && classes && <div className="small muted">{classes}</div>}
      </td>
      <td className="small">
        {a.notes.length > 0 ? a.notes.map((n) => <div key={n}>{n}</div>) : v.hint}
      </td>
      <td>
        {a.link && (
          <a href={a.link} target="_blank" rel="noreferrer">
            {t("authentikUi.authentikAppMfa.openInAuthentik")}<span className="sr-only">: {a.name}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
