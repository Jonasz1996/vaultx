// NPM beheren > Beveiliging (backlog 199): per proxy host de beveiligingsinstellingen van NPM die uit
// staan, en ze in één keer aanzetten. Elke host gaat door hetzelfde voorbeeld en dezelfde controle met
// terugzetten als een gewone wijziging (services/npm_manage.py); VaultX stuurt enkel de gekozen vlaggen.
import { useState } from "react";
import { api } from "../api/client";
import { ChangeStatusBadge } from "../components/npmProtection";
import { Badge, Card, Empty } from "../components/ui";
import type { ManageChange, Plan } from "./NpmManage";
import {
  type Candidate,
  type HostRow,
  type Setting,
  SETTINGS,
  candidates,
  initialChoice,
  settingLabel,
  toggle,
  updateBody,
} from "./npmHardeningModel";
import { t } from "../i18n";

type HostState = { plan?: Plan; result?: ManageChange; error?: string };
type Phase = "choose" | "preview" | "done";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const initialChoices = (open: Candidate[]): Record<number, Setting[]> =>
  Object.fromEntries(open.map((c) => [c.id, initialChoice(c)]));

export function HardeningCard({
  rows,
  mbase,
  write,
  onDone,
}: {
  rows: HostRow[];
  mbase: string;
  write: boolean;
  onDone: () => void;
}) {
  // Een momentopname: na het toepassen ververst de pagina het overzicht, maar de resultaten blijven staan
  // tot je op "Opnieuw bekijken" klikt.
  const [snap, setSnap] = useState(() => candidates(rows));
  const { open, skipped, disabled } = snap;
  const [choice, setChoice] = useState<Record<number, Setting[]>>(() => initialChoices(snap.open));
  const [phase, setPhase] = useState<Phase>("choose");
  const [states, setStates] = useState<Record<number, HostState>>({});
  const [busy, setBusy] = useState(false);
  const chosen = open.filter((c) => (choice[c.id] ?? []).length > 0);
  const ready = chosen.filter((c) => states[c.id]?.plan?.can_apply);
  const put = (id: number, st: HostState) => setStates((all) => ({ ...all, [id]: st }));

  function restart() {
    const next = candidates(rows);
    setSnap(next);
    setChoice(initialChoices(next.open));
    setStates({});
    setPhase("choose");
  }

  async function previewAll() {
    setBusy(true);
    setStates({});
    for (const c of chosen) {
      try {
        put(c.id, { plan: await api.post<Plan>(`${mbase}/proxy_host/preview`, updateBody(c.id, choice[c.id])) });
      } catch (e) {
        put(c.id, { error: errorText(e) });
      }
    }
    setPhase("preview");
    setBusy(false);
  }

  async function applyAll() {
    setBusy(true);
    for (const c of ready) {
      const plan = states[c.id]?.plan as Plan;
      try {
        const result = await api.post<ManageChange>(`${mbase}/proxy_host/apply`, {
          ...updateBody(c.id, choice[c.id]),
          expected_modified_on: plan.modified_on,
          verify: plan.probe_url !== null,
        });
        put(c.id, { plan, result });
      } catch (e) {
        put(c.id, { plan, error: errorText(e) });
      }
    }
    setPhase("done");
    setBusy(false);
    onDone();
  }

  return (
    <Card title={t("npmUi.npmHardening.securityOfProxyHosts")}>
      <p className="small">
        {t("npmUi.npmHardening.npmHasFourSecuritySettings")}
      </p>
      {!write && (
        <p className="warn-box small">{t("npmUi.npmHardening.readOnlyFirstTurnOn")} <strong>{t("npmUi.npmHardening.vaultxMayChange")}</strong> {t("npmUi.npmHardening.onTheConnection")}</p>
      )}
      {open.length === 0 ? (
        <Empty>{t("npmUi.npmHardening.allActiveProxyHostsHave")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Host</th>
                {SETTINGS.map((s) => (
                  <th key={s.key}>{s.label}</th>
                ))}
                <th>{t("npmUi.npmHardening.result")}</th>
              </tr>
            </thead>
            <tbody>
              {open.map((c) => (
                <tr key={c.id}>
                  <td>
                    {c.label}
                    {c.noCert && (
                      <>
                        {" "}
                        <Badge title={t("npmUi.npmHardening.withoutACertificateForcingTls")}>{t("npmUi.npmHardening.noCertificate")}</Badge>
                      </>
                    )}
                    {c.loginRisk && (
                      <div className="small muted">
                        {t("npmUi.npmHardening.authentikForwardAuthOverHttp")}
                      </div>
                    )}
                  </td>
                  {SETTINGS.map((s) => (
                    <td key={s.key}>
                      <SettingCell
                        c={c}
                        setting={s.key}
                        checked={(choice[c.id] ?? []).includes(s.key)}
                        disabled={!write || phase !== "choose" || busy}
                        onToggle={() => setChoice((all) => ({ ...all, [c.id]: toggle(all[c.id] ?? [], s.key) }))}
                      />
                    </td>
                  ))}
                  <td>
                    <HostOutcome st={states[c.id]} chosen={(choice[c.id] ?? []).length > 0} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {write && open.length > 0 && (
        <div className="form-actions row">
          {phase === "choose" && (
            <button className="btn btn-primary" disabled={busy || chosen.length === 0} onClick={() => void previewAll()}>
              {busy ? t("npmUi.npmHardening.creatingPreview") : t("npmUi.npmHardening.previewForChosencountHostS", { chosenCount: chosen.length })}
            </button>
          )}
          {phase === "preview" && (
            <>
              <button className="btn" disabled={busy} onClick={() => setPhase("choose")}>
                {t("npmUi.npmHardening.back")}
              </button>
              <button className="btn btn-primary" disabled={busy || ready.length === 0} onClick={() => void applyAll()}>
                {busy ? t("npmUi.npmHardening.working") : t("npmUi.npmHardening.applyToReadycountHostS", { readyCount: ready.length })}
              </button>
            </>
          )}
          {phase === "done" && (
            <button className="btn" onClick={restart}>
              {t("npmUi.npmHardening.reviewAgain")}
            </button>
          )}
        </div>
      )}
      <dl className="small hardening-legend">
        {SETTINGS.map((s) => (
          <div key={s.key}>
            <dt>{s.label}</dt>
            <dd>{s.why}</dd>
          </div>
        ))}
      </dl>
      {skipped.length > 0 && (
        <p className="small muted">
          {t("npmUi.npmHardening.deliberatelyLikeThis")}<code># vaultx.hardening = nee</code> in Advanced): {skipped.join(", ")}.
        </p>
      )}
      {disabled > 0 && <p className="small muted">{disabled} {t("npmUi.npmHardening.disabledHostSNotCounted")}</p>}
    </Card>
  );
}

function SettingCell({
  c,
  setting,
  checked,
  disabled,
  onToggle,
}: {
  c: Candidate;
  setting: Setting;
  checked: boolean;
  disabled: boolean;
  onToggle: () => void;
}) {
  if (!c.missing.includes(setting)) {
    return c.noCert && setting !== "block_exploits" ? (
      <span className="muted" title={t("npmUi.npmHardening.doesNothingWithoutACertificate")}>
        –
      </span>
    ) : (
      <span className="muted">{t("npmUi.npmHardening.on")}</span>
    );
  }
  return (
    <input
      type="checkbox"
      checked={checked}
      disabled={disabled}
      onChange={onToggle}
      aria-label={t("npmUi.npmHardening.labelTurnOnV", { label: c.label, v: settingLabel(setting) })}
    />
  );
}

function HostOutcome({ st, chosen }: { st?: HostState; chosen: boolean }) {
  if (!st) return <span className="muted small">{chosen ? "" : t("npmUi.npmHardening.nothingChosen")}</span>;
  if (st.result)
    return (
      <>
        <ChangeStatusBadge status={st.result.status} />
        {st.result.message && <div className="small muted">{st.result.message}</div>}
      </>
    );
  if (st.error) return <span className="small error-text">{st.error}</span>;
  const plan = st.plan;
  if (!plan) return null;
  const blocks = plan.checks.filter((k) => k.level === "block");
  const warns = plan.checks.filter((k) => k.level === "warn");
  return (
    <div className="small">
      {blocks.length > 0 ? (
        <Badge tone="bad">{t("npmUi.npmHardening.canT")}</Badge>
      ) : (
        <Badge tone="good">{t("npmUi.npmHardening.readyToApply")}</Badge>
      )}
      {[...blocks, ...warns].map((k) => (
        <div key={k.code} className={k.level === "block" ? "error-text" : "muted"}>
          {k.message}
        </div>
      ))}
    </div>
  );
}
