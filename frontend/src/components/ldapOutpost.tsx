// SSO stap 2: de LDAP-outpost van Authentik opzetten vanuit VaultX, voor apps zonder OIDC
// (OPNsense, TrueNAS). Authentik blijft de enige gebruikersdirectory.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type {
  LdapConfig,
  LdapDeployment,
  LdapInput,
  LdapMfa,
  LdapPlan,
  LdapSetup,
  LdapState,
  LdapTestResult,
} from "../api/types";
import { formatDate } from "../format";
import { emptyItem, encryptCipher, type RawCipher } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { AccessPicker } from "./npmProtection";
import { Badge, Card, ErrorBox, Loading, Modal } from "./ui";

function Checks({ plan }: { plan: LdapPlan }) {
  return (
    <>
      {plan.checks.length > 0 && (
        <ul className="checks">
          {plan.checks.map((c, i) => (
            <li
              key={`${c.code}-${i}`}
              className={`check-${c.level}`}
              title={c.code}
            >
              {c.message}
            </li>
          ))}
        </ul>
      )}
      <strong>Dry-run: wat VaultX in Authentik doet</strong>
      <ol className="steps">
        {plan.steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
    </>
  );
}

function SetupForm({
  orgId,
  base,
  state,
  onDone,
}: {
  orgId: string;
  base: string;
  state: LdapState;
  onDone: () => void;
}) {
  const [baseDn, setBaseDn] = useState(state.suggested_base_dn);
  const [url, setUrl] = useState("");
  const [verify, setVerify] = useState(true);
  const [access, setAccess] = useState("organization");
  const [conn, setConn] = useState("");
  const input = (): LdapInput => ({
    base_dn: baseDn.trim(),
    access,
    ldap_url: url.trim() || null,
    verify_tls: verify,
    service_connection: conn || null,
  });
  const preview = useMutation({
    mutationFn: () => api.post<LdapPlan>(`${base}/preview`, input()),
  });
  const apply = useMutation({
    mutationFn: () => api.post<LdapSetup>(base, input()),
    onSuccess: onDone,
  });
  const reset = () => {
    preview.reset();
    apply.reset();
  };
  const on =
    <T,>(fn: (v: T) => void) =>
    (v: T) => {
      fn(v);
      reset();
    };
  const plan = preview.data;
  return (
    <div className="form">
      <p className="small muted">
        Voor apps zonder OIDC (OPNsense, TrueNAS). Ze binden op de LDAP-outpost
        van Authentik, dus je LDAP-account is je Authentik-account. VaultX maakt
        een LDAP-provider, een applicatie, een bind-account met enkel
        zoekrechten en de outpost aan.
      </p>
      <div className="grid-form">
        <label className="field">
          <span>Base DN</span>
          <input
            value={baseDn}
            onChange={(e) => on(setBaseDn)(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Adres van de outpost (voor de apps en de testknop)</span>
          <input
            value={url}
            placeholder="ldaps://192.168.115.162:636"
            onChange={(e) => on(setUrl)(e.target.value)}
          />
          <small className="muted">
            Mag je later invullen, zodra de outpost draait.
          </small>
        </label>
        <label className="field">
          <span>Uitrollen</span>
          <select value={conn} onChange={(e) => on(setConn)(e.target.value)}>
            <option value="">Zelf (docker compose-fragment met token)</option>
            {state.service_connections.map((c) => (
              <option key={c.pk} value={c.pk}>
                Door Authentik via {c.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field checkbox">
          <input
            type="checkbox"
            checked={verify}
            onChange={(e) => on(setVerify)(e.target.checked)}
          />
          <span>TLS-certificaat controleren (ldaps)</span>
        </label>
      </div>
      <AccessPicker
        orgId={orgId}
        value={access}
        onChange={on(setAccess)}
        label="Wie mag via LDAP binden?"
      />
      {plan && <Checks plan={plan} />}
      <ErrorBox error={preview.error ?? apply.error} />
      <div className="row">
        {!plan ? (
          <button
            className="btn btn-primary"
            disabled={preview.isPending}
            onClick={() => preview.mutate()}
          >
            {preview.isPending ? "Bezig…" : "Dry-run"}
          </button>
        ) : (
          <>
            <button className="btn" onClick={reset}>
              Opnieuw
            </button>
            <button
              className="btn btn-primary"
              disabled={!plan.can_apply || apply.isPending}
              onClick={() => apply.mutate()}
            >
              {apply.isPending
                ? "Bezig, even geduld…"
                : "LDAP-outpost opzetten"}
            </button>
          </>
        )}
      </div>
    </div>
  );
}

function DeploymentDialog({
  base,
  onClose,
}: {
  base: string;
  onClose: () => void;
}) {
  const dep = useQuery({
    queryKey: ["ldap-deployment", base],
    queryFn: () => api.get<LdapDeployment>(`${base}/deployment`),
    staleTime: 0,
    gcTime: 0,
  });
  return (
    <Modal title="LDAP-outpost uitrollen" open onClose={onClose} wide>
      {dep.isLoading ? (
        <Loading />
      ) : !dep.data ? (
        <ErrorBox error={dep.error} />
      ) : (
        <div className="form">
          <div>
            <strong>Status</strong>{" "}
            {dep.data.health.length ? (
              dep.data.health.map((h) => (
                <Badge key={h.hostname ?? "?"} tone="good">
                  {h.hostname} · {h.version} ·{" "}
                  {h.last_seen ? formatDate(h.last_seen) : "?"}
                </Badge>
              ))
            ) : (
              <Badge tone="warn">nog niet verbonden</Badge>
            )}
          </div>
          {dep.data.compose ? (
            <>
              <div className="warn-box small">
                Bevat het token van de outpost. Het opvragen staat in de
                auditlog.
              </div>
              <p className="small">
                Start dit op een host op het LAN (bv. naast Authentik). Daarna
                vul je het adres in (ldaps://host:636) en test je de bind.
              </p>
              <div className="row">
                <strong>docker-compose.yml</strong>
                <button
                  className="btn btn-ghost small"
                  onClick={() =>
                    void navigator.clipboard?.writeText(dep.data.compose ?? "")
                  }
                >
                  Kopiëren
                </button>
              </div>
              <pre className="snippet">{dep.data.compose}</pre>
            </>
          ) : (
            <p className="small">
              Authentik rolt de outpost zelf uit via de gekozen service
              connection.
            </p>
          )}
        </div>
      )}
    </Modal>
  );
}

function ConfigDialog({
  base,
  onClose,
}: {
  base: string;
  onClose: () => void;
}) {
  const { key, request } = useWebVault();
  const qc = useQueryClient();
  const cfg = useQuery({
    queryKey: ["ldap-config", base],
    queryFn: () => api.get<LdapConfig>(`${base}/config`),
    staleTime: 0,
    gcTime: 0,
  });
  const save = useMutation({
    mutationFn: async () => {
      if (!key || !cfg.data) throw new Error("Ontgrendel eerst je kluis.");
      const item = emptyItem(1);
      item.name = "LDAP-bindaccount (Authentik)";
      item.login.username = cfg.data.bind_dn ?? "";
      item.login.password = cfg.data.bind_password;
      item.login.uris = cfg.data.ldap_url
        ? [{ uri: cfg.data.ldap_url, match: null }]
        : [];
      item.notes = cfg.data.text;
      item.fields = [
        { name: "vx:invullen", value: "nee", type: 0, linkedId: null },
      ];
      await request<RawCipher>(
        "POST",
        "/api/ciphers",
        await encryptCipher(item, key),
      );
      void qc.invalidateQueries({ queryKey: ["webvault", "sync"] });
    },
  });
  return (
    <Modal title="LDAP-instellingen voor apps" open onClose={onClose} wide>
      {cfg.isLoading ? (
        <Loading />
      ) : !cfg.data ? (
        <ErrorBox error={cfg.error} />
      ) : (
        <div className="form">
          <div className="warn-box small">
            Bevat het bindwachtwoord. Het opvragen staat in de auditlog.
          </div>
          <div className="row wrap">
            <strong>Instellingen</strong>
            <button
              className="btn btn-ghost small"
              onClick={() => void navigator.clipboard?.writeText(cfg.data.text)}
            >
              Kopiëren
            </button>
            <button
              className="btn btn-ghost small"
              disabled={!key || save.isPending || save.isSuccess}
              onClick={() => save.mutate()}
            >
              {save.isSuccess
                ? "In je kluis bewaard"
                : key
                  ? "In mijn kluis bewaren"
                  : "Kluis vergrendeld"}
            </button>
          </div>
          <ErrorBox error={save.error} />
          <pre className="snippet">{cfg.data.text}</pre>
        </div>
      )}
    </Modal>
  );
}

function TestBox({ base, onDone }: { base: string; onDone: () => void }) {
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const test = useMutation({
    mutationFn: () =>
      api.post<LdapTestResult>(`${base}/test`, {
        username: user.trim() || null,
        password: password || null,
      }),
    onSuccess: () => {
      setPassword("");
      onDone();
    },
  });
  const r = test.data;
  return (
    <div className="form">
      <div className="grid-form">
        <label className="field">
          <span>Ook een gebruiker testen (optioneel)</span>
          <input
            value={user}
            autoComplete="off"
            placeholder="je Authentik-gebruikersnaam"
            onChange={(e) => setUser(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Wachtwoord van die gebruiker</span>
          <input
            type="password"
            autoComplete="off"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <small className="muted">
            Met TOTP: wachtwoord;123456. Wordt niet bewaard.
          </small>
        </label>
      </div>
      <div className="row">
        <button
          className="btn btn-primary"
          disabled={test.isPending}
          onClick={() => test.mutate()}
        >
          {test.isPending ? "Bezig…" : "Bind testen"}
        </button>
      </div>
      <ErrorBox error={test.error} />
      {r && (
        <div className={r.ok ? "info-box small" : "error-box"}>
          <div>{r.message}</div>
          {r.sample_users.length > 0 && (
            <div className="muted">Gebruikers: {r.sample_users.join(", ")}</div>
          )}
          {r.sample_groups.length > 0 && (
            <div className="muted">Groepen: {r.sample_groups.join(", ")}</div>
          )}
          {r.user_message && (
            <div>
              {r.user_ok ? "✓" : "✗"} {r.user_message}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function AddressForm({
  base,
  setup,
  onDone,
}: {
  base: string;
  setup: LdapSetup;
  onDone: () => void;
}) {
  const [url, setUrl] = useState(setup.ldap_url ?? "");
  const [verify, setVerify] = useState(setup.verify_tls);
  const save = useMutation({
    mutationFn: () =>
      api.patch<LdapSetup>(base, {
        ldap_url: url.trim() || null,
        verify_tls: verify,
      }),
    onSuccess: onDone,
  });
  return (
    <div className="form">
      <div className="row wrap">
        <input
          value={url}
          placeholder="ldaps://192.168.115.162:636"
          onChange={(e) => setUrl(e.target.value)}
          aria-label="Adres van de outpost"
        />
        <label className="row small">
          <input
            type="checkbox"
            checked={verify}
            onChange={(e) => setVerify(e.target.checked)}
          />{" "}
          TLS controleren
        </label>
        <button
          className="btn"
          disabled={save.isPending}
          onClick={() => save.mutate()}
        >
          Adres bewaren
        </button>
      </div>
      <ErrorBox error={save.error} />
    </div>
  );
}

const MFA_MODE: Record<LdapMfa["mode"], [string, "good" | "warn" | "bad"]> = {
  required: ["verplicht", "good"],
  optional: ["optioneel", "warn"],
  none: ["geen", "bad"],
};

// MFA op de LDAP-outpost: code achter het wachtwoord (wachtwoord;123456) of een Duo-push.
function MfaBox({ base, onDone }: { base: string; onDone: () => void }) {
  const qc = useQueryClient();
  const key = ["ldap-mfa", base];
  const [confirm, setConfirm] = useState(false);
  const mfa = useQuery({ queryKey: key, queryFn: () => api.get<LdapMfa>(`${base}/mfa`) });
  const done = (data: LdapMfa) => {
    qc.setQueryData(key, data);
    setConfirm(false);
    onDone();
  };
  const enforce = useMutation({ mutationFn: () => api.post<LdapMfa>(`${base}/mfa`), onSuccess: done });
  const relax = useMutation({ mutationFn: () => api.post<LdapMfa>(`${base}/mfa/relax`), onSuccess: done });
  if (mfa.isLoading) return <Loading />;
  if (!mfa.data) return <ErrorBox error={mfa.error} />;
  const m = mfa.data;
  const [label, tone] = MFA_MODE[m.mode];
  const ways = [m.code && "code achter het wachtwoord", m.push && "Duo-push"].filter(Boolean).join(" of ");
  return (
    <div className="form">
      <div>
        <strong>Tweede factor bij LDAP-login</strong> <Badge tone={tone}>{label}</Badge>{" "}
        {m.mode !== "none" && ways && <span className="small muted">({ways})</span>}{" "}
        {m.managed && <Badge tone="good">flow van VaultX</Badge>}
      </div>
      {m.messages.length > 0 && (
        <ul className="checks">
          {m.messages.map((t) => (
            <li key={t} className="check-warn">
              {t}
            </li>
          ))}
        </ul>
      )}
      <p className="small muted">
        Met een code: wachtwoord, puntkomma en de 6 cijfers uit je app (<code>wachtwoord;123456</code>). Met Duo: enkel
        het wachtwoord en dan de push goedkeuren.
      </p>
      {confirm && !m.managed && (
        <>
          <strong>Dry-run: wat VaultX in Authentik doet</strong>
          <ol className="steps">
            {m.plan.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
        </>
      )}
      <ErrorBox error={enforce.error ?? relax.error} />
      <div className="row wrap">
        {m.managed ? (
          <button className="btn" disabled={relax.isPending} onClick={() => relax.mutate()}>
            {relax.isPending ? "Bezig…" : "Vorige flow terugzetten"}
          </button>
        ) : m.leftover ? (
          <button className="btn" disabled={relax.isPending} onClick={() => relax.mutate()}>
            {relax.isPending ? "Bezig…" : "Flow van VaultX opruimen"}
          </button>
        ) : confirm ? (
          <>
            <button className="btn" onClick={() => setConfirm(false)}>
              Annuleren
            </button>
            <button className="btn btn-primary" disabled={enforce.isPending} onClick={() => enforce.mutate()}>
              {enforce.isPending ? "Bezig…" : "Ja, MFA verplicht maken"}
            </button>
          </>
        ) : (
          m.mode !== "required" && (
            <button className="btn" onClick={() => setConfirm(true)}>
              MFA verplicht maken…
            </button>
          )
        )}
      </div>
    </div>
  );
}

export function LdapOutpostCard({
  orgId,
  orgName,
}: {
  orgId: string;
  orgName?: string;
}) {
  const base = `/api/v1/organizations/${orgId}/ldap`;
  const qc = useQueryClient();
  const state = useQuery({
    queryKey: ["ldap", orgId],
    queryFn: () => api.get<LdapState>(base),
  });
  const [dialog, setDialog] = useState<"deploy" | "config" | "remove" | null>(
    null,
  );
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["ldap", orgId] });
    void qc.invalidateQueries({ queryKey: ["sso-migration"] });
  };
  const remove = useMutation({
    mutationFn: () => api.post<LdapSetup | null>(`${base}/remove`),
    onSuccess: () => {
      setDialog(null);
      refresh();
    },
  });

  let body;
  if (state.isLoading) body = <Loading />;
  else if (!state.data) body = <ErrorBox error={state.error} />;
  else if (!state.data.setup) {
    body = !state.data.configured ? (
      <p className="muted">
        De Authentik-API is niet ingesteld. Zet de URL en het token bij <a href="/instellingen/integraties">Integraties &gt; Authentik-API</a>.
      </p>
    ) : (
      <>
        {state.data.error && (
          <div className="error-box">Authentik: {state.data.error}</div>
        )}
        <SetupForm
          orgId={orgId}
          base={base}
          state={state.data}
          onDone={refresh}
        />
      </>
    );
  } else {
    const s = state.data.setup;
    body = (
      <div className="form">
        {s.cleanup_error && (
          <div className="error-box">
            Opruimen in Authentik mislukte: {s.cleanup_error}
          </div>
        )}
        <dl className="kv">
          <dt>Authentik</dt>
          <dd>
            provider '{s.provider_name}', outpost '{s.outpost_name}'{" "}
            {s.groups.length > 0 && (
              <span className="muted small">binden: {s.groups.join(", ")}</span>
            )}
          </dd>
          <dt>Bind DN</dt>
          <dd className="mono small">{s.bind_dn}</dd>
          <dt>Base DN</dt>
          <dd className="mono small">{s.base_dn}</dd>
          <dt>Adres</dt>
          <dd>
            <AddressForm
              key={s.ldap_url ?? ""}
              base={base}
              setup={s}
              onDone={refresh}
            />
          </dd>
          <dt>Laatste test</dt>
          <dd>
            {s.last_test_at == null ? (
              <Badge tone="warn">nog niet getest</Badge>
            ) : (
              <>
                <Badge tone={s.last_test_ok ? "good" : "bad"}>
                  {s.last_test_ok ? "gelukt" : "mislukt"}
                </Badge>{" "}
                <span className="small muted">
                  {formatDate(s.last_test_at)} · {s.last_test_message}
                </span>
              </>
            )}
          </dd>
          <dt>Bewaking</dt>
          <dd>
            {s.last_check_at == null ? (
              <span className="small muted">
                {s.ldap_url
                  ? "VaultX bindt elke 10 minuten zelf; nog geen controle gedaan."
                  : "Start zodra het adres ingevuld is."}
              </span>
            ) : (
              <>
                <Badge tone={s.last_check_ok ? "good" : "bad"}>
                  {s.last_check_ok ? "antwoordt" : "antwoordt niet"}
                </Badge>{" "}
                <span className="small muted">
                  {s.failing_since && !s.last_check_ok
                    ? `sinds ${formatDate(s.failing_since)} · `
                    : ""}
                  laatst {formatDate(s.last_check_at)}
                  {s.last_check_ok ? "" : ` · ${s.last_check_message ?? ""}`}
                </span>
              </>
            )}
          </dd>
        </dl>
        <TestBox base={base} onDone={refresh} />
        <MfaBox base={base} onDone={refresh} />
        <div className="row wrap">
          <button className="btn" onClick={() => setDialog("deploy")}>
            Uitrollen en status
          </button>
          <button className="btn" onClick={() => setDialog("config")}>
            LDAP-instellingen tonen
          </button>
          <button
            className="btn btn-danger"
            onClick={() => setDialog("remove")}
          >
            Weghalen
          </button>
        </div>
      </div>
    );
  }

  return (
    <Card title={`LDAP-outpost van Authentik${orgName ? ` (${orgName})` : ""}`}>
      {body}
      {dialog === "deploy" && (
        <DeploymentDialog base={base} onClose={() => setDialog(null)} />
      )}
      {dialog === "config" && (
        <ConfigDialog base={base} onClose={() => setDialog(null)} />
      )}
      {dialog === "remove" && (
        <Modal
          title="LDAP-outpost weghalen"
          open
          onClose={() => setDialog(null)}
        >
          <div className="form">
            <p>
              VaultX verwijdert in Authentik de outpost, de LDAP-provider, de
              applicatie en het bind-account. Apps die op LDAP binden, kunnen
              dan niet meer aanmelden: zet ze eerst terug op hun break-glass
              account.
            </p>
            <ErrorBox error={remove.error} />
            <div className="form-actions row">
              <button className="btn" onClick={() => setDialog(null)}>
                Annuleren
              </button>
              <button
                className="btn btn-danger"
                disabled={remove.isPending}
                onClick={() => remove.mutate()}
              >
                {remove.isPending ? "Bezig…" : "Weghalen"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </Card>
  );
}
