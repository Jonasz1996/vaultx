// Inloggen via een header (N4): de Authentik-gebruiker als header aan de app doorgeven, en dezelfde
// header van buitenaf weigeren. Enkel op hosts die VaultX met Authentik beschermde.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { Badge, ErrorBox } from "./ui";

interface HeaderState {
  protected: boolean;
  enabled: boolean;
  header: string | null;
  field: string | null;
  guarded: boolean;
  fields: Record<string, string>;
}

interface Plan {
  can_apply: boolean;
  checks: { code: string; level: string; message: string }[];
  steps: string[];
}

interface Change {
  status: string;
  message: string | null;
}

// Gangbare namen; de app bepaalt welke het verwacht.
const PRESETS = ["Remote-User", "X-WEBAUTH-USER", "X-Forwarded-User", "X-Remote-User", "X-Forwarded-Email"];

export function HeaderLoginCard({ base, npmId }: { base: string; npmId: number }) {
  const url = `${base}/hosts/${String(npmId)}/header-login`;
  const qc = useQueryClient();
  const state = useQuery({ queryKey: ["header-login", url], queryFn: () => api.get<HeaderState>(url) });
  const [header, setHeader] = useState<string | null>(null);
  const [field, setField] = useState<string | null>(null);
  const s = state.data;
  const h = header ?? s?.header ?? "Remote-User";
  const f = field ?? s?.field ?? "username";

  const preview = useMutation({
    mutationFn: (enabled: boolean) => api.post<Plan>(`${url}/preview`, { header: h, field: f, enabled }),
  });
  const apply = useMutation({
    mutationFn: (enabled: boolean) => api.post<Change>(`${url}/apply`, { header: h, field: f, enabled }),
    onSuccess: () => {
      preview.reset();
      void qc.invalidateQueries({ queryKey: ["header-login", url] });
    },
  });

  if (state.isLoading) return <p className="small muted">Inloggen via header: NPM lezen…</p>;
  if (state.error) return <ErrorBox error={state.error} />;
  if (!s?.protected) return null;
  const pending = preview.variables;

  return (
    <div className="form small">
      <div className="row wrap">
        <strong>Inloggen via header</strong>
        {s.enabled ? (
          <Badge tone="good">
            {s.header} = {s.fields[s.field ?? ""] ?? s.field}
          </Badge>
        ) : (
          <Badge>uit</Badge>
        )}
        {s.guarded && <span className="muted">{s.header} van buitenaf wordt geweigerd</span>}
      </div>
      <p className="muted">
        Voor apps die een header als login aanvaarden achter een vertrouwde proxy. NPM zet de header op de gebruiker uit
        Authentik en weigert een verzoek dat dezelfde header zelf meestuurt.
      </p>
      <div className="row wrap">
        <label className="field">
          <span>Header</span>
          <input list="header-presets" value={h} onChange={(e) => setHeader(e.target.value)} />
          <datalist id="header-presets">
            {PRESETS.map((p) => (
              <option key={p} value={p} />
            ))}
          </datalist>
        </label>
        <label className="field">
          <span>Waarde</span>
          <select value={f} onChange={(e) => setField(e.target.value)}>
            {Object.entries(s.fields).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <button className="btn" disabled={preview.isPending} onClick={() => preview.mutate(true)}>
          Voorbeeld
        </button>
        {s.enabled && (
          <button className="btn btn-ghost" disabled={preview.isPending} onClick={() => preview.mutate(false)}>
            Uitzetten…
          </button>
        )}
      </div>
      <ErrorBox error={preview.error ?? apply.error} />
      {preview.data && pending !== undefined && (
        <div>
          <ul>
            {preview.data.steps.map((st) => (
              <li key={st}>{st}</li>
            ))}
          </ul>
          {preview.data.checks
            .filter((c) => c.level !== "info")
            .map((c) => (
              <p key={c.code} className={c.level === "block" ? "error-box" : "warn-box"}>
                {c.message}
              </p>
            ))}
          <button
            className={pending ? "btn" : "btn btn-danger"}
            disabled={!preview.data.can_apply || apply.isPending}
            onClick={() => apply.mutate(pending)}
          >
            {apply.isPending ? "Bezig…" : pending ? "Toepassen" : "Uitzetten"}
          </button>
        </div>
      )}
      {apply.data && (
        <p className={apply.data.status === "applied" ? "" : "error-box"}>{apply.data.message ?? apply.data.status}</p>
      )}
    </div>
  );
}
