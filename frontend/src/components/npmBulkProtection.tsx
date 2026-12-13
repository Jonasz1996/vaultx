// Meerdere hosts tegelijk beschermen met Authentik (backlog 251): één toegang voor alle gekozen hosts,
// per host een voorbeeld en daarna per host de uitkomst. De wijziging zelf is die van één host (met
// controle en terugzetten); zie npmBulkModel.ts.
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { DiscoveredHost, NpmChange, ProtectionPlan } from "../api/types";
import { moveFocus } from "../focus";
import { useT } from "../i18n";
import { applyEach, type HostRun, isReady, previewEach, type Tally, tally } from "./npmBulkModel";
import { AccessPicker, ChangeResult, ChangeStatusBadge, ConfigDiff } from "./npmProtection";
import { Badge, Modal } from "./ui";

type Phase = "preview" | "running" | "done";
type Runs = Record<string, HostRun>;

const putIn =
  (set: (f: (all: Runs) => Runs) => void) =>
  (id: string, run: HostRun): void =>
    set((all) => ({ ...all, [id]: run }));

const SUMMARY: (keyof Tally)[] = ["applied", "rolledBack", "manual", "refused", "failed", "skipped"];

export function BulkProtectionDialog({
  base,
  orgId,
  authentik,
  hosts,
  onClose,
  onDone,
}: {
  base: string;
  orgId: string;
  authentik: boolean;
  /** De gekozen hosts, zoals bij het openen (een momentopname). */
  hosts: DiscoveredHost[];
  onClose: () => void;
  onDone: () => void;
}) {
  const t = useT();
  const [access, setAccess] = useState("organization");
  const [verify, setVerify] = useState(true);
  const [runs, setRuns] = useState<Runs>({});
  const [phase, setPhase] = useState<Phase>("preview");
  const [queue, setQueue] = useState<string[]>([]);
  const [stopping, setStopping] = useState(false);
  // Sluiten stopt de rij: geen nieuwe voorbeelden meer, en na de host waarmee ze bezig is geen wijziging meer.
  const stop = useRef(false);
  const actions = useRef<HTMLDivElement>(null);
  const stopButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);

  // Een voorbeeld per host; een andere toegang begint een nieuwe ronde en maakt de lopende ongeldig.
  useEffect(() => {
    let current = true;
    setRuns({});
    void previewEach(
      hosts.map((h) => h.id),
      (id) => api.get<ProtectionPlan>(`${base}/hosts/${id}/protection`, { action: "protect", access }),
      putIn(setRuns),
      () => current && !stop.current,
    );
    return () => {
      current = false;
    };
  }, [access, base, hosts]);

  // De knop waarop je klikte, verdwijnt: de focus naar de knop die er nu staat (backlog 230).
  useEffect(() => {
    if (phase === "running") moveFocus(stopButton.current, actions.current);
    if (phase === "done") moveFocus(closeButton.current, actions.current);
  }, [phase]);

  const runOf = (h: DiscoveredHost) => runs[h.id];
  const previewing = hosts.some((h) => !runOf(h) || (runOf(h)?.busy && !runOf(h)?.plan));
  const ready = hosts.filter((h) => isReady(runOf(h)));
  const previewed = hosts.filter((h) => runOf(h) && !runOf(h)?.busy).length;

  async function protectAll() {
    const items = ready.map((h) => ({ id: h.id, plan: runOf(h)?.plan as ProtectionPlan }));
    stop.current = false;
    setQueue(items.map((i) => i.id));
    setPhase("running");
    await applyEach(
      items,
      (id, plan) =>
        api.post<NpmChange>(`${base}/hosts/${id}/protection`, {
          action: "protect",
          expected_modified_on: plan.modified_on,
          verify: verify && plan.probe_url !== null,
          access,
        }),
      putIn(setRuns),
      () => stop.current,
    );
    setPhase("done");
    onDone();
  }

  function close() {
    // Een lopende rij maakt de host waarmee ze bezig is af en slaat de rest over.
    stop.current = true;
    onClose();
  }

  let status: string;
  if (phase === "preview") {
    status = previewing
      ? t("npm.bulk.previewing", { done: previewed, count: hosts.length })
      : t("npm.bulk.previewed", { ready: ready.length, count: hosts.length });
  } else if (phase === "running") {
    const busy = hosts.find((h) => runOf(h)?.busy);
    status = busy
      ? t("npm.bulk.running", {
          domain: busy.domain_names[0] ?? "",
          done: queue.indexOf(busy.id) + 1,
          count: queue.length,
        })
      : "";
  } else {
    const counts = tally(queue.map((id) => runs[id]));
    const parts = SUMMARY.filter((k) => counts[k] > 0).map((k) => t(`npm.bulk.sum.${k}`, { count: counts[k] }));
    status = parts.length ? `${parts.join(", ")}.` : t("npm.bulk.sum.none");
  }

  return (
    <Modal title={t("npm.bulk.title", { count: hosts.length })} open onClose={close} wide>
      <div className="form">
        {authentik ? (
          // Eén toegang voor alle hosts; vast zodra de rij loopt.
          <fieldset className="fieldset-plain" disabled={phase !== "preview"}>
            <AccessPicker orgId={orgId} value={access} onChange={setAccess} label={t("npm.bulk.access")} />
          </fieldset>
        ) : (
          <p className="info-box small">{t("npm.bulk.manual")}</p>
        )}
        <p className="small">{t("npm.bulk.intro")}</p>
        <div className="table-wrap">
          <table className="npm-bulk-table">
            <thead>
              <tr>
                <th>{t("npm.bulk.host")}</th>
                <th>{phase === "preview" ? t("npm.bulk.preview") : t("npm.bulk.result")}</th>
              </tr>
            </thead>
            <tbody>
              {hosts.map((h) => (
                <tr key={h.id} data-host={h.domain_names[0]}>
                  <td className="mono small">{h.domain_names[0]}</td>
                  <td>
                    <Outcome run={runOf(h)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {phase === "preview" && (
          <label className="check">
            <input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} />
            <span>{t("npm.bulk.verify")}</span>
          </label>
        )}
        {phase === "preview" && !verify && <div className="warn-box small">{t("npm.bulk.noVerify")}</div>}
        {phase === "running" && <p className="muted small">{t("npm.bulk.closeNote")}</p>}
        <p role="status" className="small">
          {phase === "done" ? <strong>{status}</strong> : status}
        </p>
        <div ref={actions} className="form-actions row">
          {phase === "preview" && (
            <>
              <button className="btn" onClick={close}>
                {t("common.cancel")}
              </button>
              <button
                className="btn btn-primary"
                disabled={previewing || ready.length === 0}
                onClick={() => void protectAll()}
              >
                {t("npm.bulk.apply", { count: ready.length })}
              </button>
            </>
          )}
          {phase === "running" && (
            <button
              ref={stopButton}
              className="btn"
              disabled={stopping}
              onClick={() => {
                stop.current = true;
                setStopping(true);
              }}
            >
              {stopping ? t("npm.bulk.stopping") : t("npm.bulk.stop")}
            </button>
          )}
          {phase === "done" && (
            <button ref={closeButton} className="btn" onClick={close}>
              {t("common.close")}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}

function Outcome({ run }: { run: HostRun | undefined }) {
  const t = useT();
  if (!run) return <span className="muted small">{t("npm.bulk.waiting")}</span>;
  if (run.skipped) return <Badge>{t("npm.bulk.skipped")}</Badge>;
  if (run.result)
    return (
      <div className="small">
        <ChangeStatusBadge status={run.result.status} />
        {run.result.message && <div>{run.result.message}</div>}
        {run.result.status !== "applied" && (
          <details>
            <summary>{t("npm.bulk.details")}</summary>
            <ChangeResult change={run.result} />
          </details>
        )}
      </div>
    );
  if (run.busy) return <span className="muted small">{run.plan ? t("npm.bulk.applying") : t("npm.bulk.planning")}</span>;
  if (run.error)
    return (
      <div className="small">
        <Badge tone="bad">{run.plan ? t("npm.bulk.failed") : t("npm.bulk.noPreview")}</Badge>
        <div className="error-text">{run.error}</div>
      </div>
    );
  const plan = run.plan;
  if (!plan) return null;
  const shown = plan.checks.filter((c) => c.level === "block" || c.level === "warn");
  return (
    <div className="small">
      {plan.can_apply ? <Badge tone="good">{t("npm.bulk.ready")}</Badge> : <Badge tone="bad">{t("npm.bulk.blocked")}</Badge>}
      {plan.can_apply && plan.probe_url === null && <div className="muted">{t("npm.bulk.noProbe")}</div>}
      {shown.map((c) => (
        <div key={c.code} className={c.level === "block" ? "error-text" : "muted"} title={c.code}>
          {c.message}
        </div>
      ))}
      {plan.can_apply && (
        <details>
          <summary>{t("npm.bulk.steps")}</summary>
          <ol className="steps">
            {plan.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          <ConfigDiff before={plan.before} after={plan.after} />
        </details>
      )}
    </div>
  );
}
