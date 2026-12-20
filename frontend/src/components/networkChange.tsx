// Netwerkwissel-assistent (N2): forward-adressen in NPM van het oude naar het nieuwe subnet.
// Eerst een voorbeeld; daarna voert VaultX de gekozen wijzigingen één voor één uit via NPM
// beheren (journaal, controle, terugzetten) en stopt bij de eerste die niet lukt.

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { Badge, ErrorBox } from "./ui";
import { t } from "../i18n";

interface Move {
  kind: "proxy_host" | "stream" | "redirection_host";
  npm_id: number;
  label: string;
  modified_on: string | null;
  changes: { where: string; from: string; to: string }[];
}

interface Scan {
  old: string;
  new: string;
  moves: Move[];
  hints: { where: string; message: string }[];
}

interface Result {
  kind: string;
  npm_id: number;
  label: string;
  status: string;
  message: string | null;
}

const KIND: Record<string, string> = { proxy_host: "proxy host", stream: "stream", redirection_host: "redirect" };
const key = (m: { kind: string; npm_id: number }) => `${m.kind}:${m.npm_id}`;

export function NetworkChangeCard({ base, onDone }: { base: string; onDone: () => void }) {
  const [oldNet, setOldNet] = useState("");
  const [newNet, setNewNet] = useState("");
  const [verify, setVerify] = useState(true);
  const [scan, setScan] = useState<Scan | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [results, setResults] = useState<Result[] | null>(null);
  const url = `${base}/network-change`;

  const preview = useMutation({
    mutationFn: () => api.post<Scan>(`${url}/preview`, { old: oldNet, new: newNet }),
    onSuccess: (s) => {
      setScan(s);
      setResults(null);
      setPicked(new Set(s.moves.map(key)));
    },
  });
  const apply = useMutation({
    mutationFn: () =>
      api.post<Result[]>(`${url}/apply`, {
        old: oldNet,
        new: newNet,
        verify,
        items: (scan?.moves ?? [])
          .filter((m) => picked.has(key(m)))
          .map((m) => ({ kind: m.kind, npm_id: m.npm_id, modified_on: m.modified_on })),
      }),
    onSuccess: (r) => {
      setResults(r);
      setScan(null);
      onDone();
    },
  });

  return (
    <div className="form">
      <p className="small muted">
        {t("npmUi.networkChange.didYourAppsMoveTo")}
      </p>
      <div className="row wrap">
        <label className="field">
          <span>{t("npmUi.networkChange.oldSubnet")}</span>
          <input value={oldNet} onChange={(e) => setOldNet(e.target.value)} placeholder="192.168.0.0/24" />
        </label>
        <label className="field">
          <span>{t("npmUi.networkChange.newSubnet")}</span>
          <input value={newNet} onChange={(e) => setNewNet(e.target.value)} placeholder="192.168.1.0/24" />
        </label>
        <button className="btn" disabled={!oldNet || !newNet || preview.isPending} onClick={() => preview.mutate()}>
          {preview.isPending ? t("npmUi.networkChange.working") : t("npmUi.networkChange.preview")}
        </button>
      </div>
      <ErrorBox error={preview.error ?? apply.error} />
      {scan && (
        <>
          {scan.moves.length === 0 ? (
            <p className="small">{t("npmUi.networkChange.noForwardAddressesFoundIn")} {scan.old} {t("npmUi.networkChange.text")}</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th><span className="sr-only">{t("npmUi.networkChange.actions")}</span></th>
                  <th>Object</th>
                  <th>{t("npmUi.networkChange.change")}</th>
                </tr>
              </thead>
              <tbody>
                {scan.moves.map((m) => (
                  <tr key={key(m)}>
                    <td>
                      <input
                        type="checkbox"
                        checked={picked.has(key(m))}
                        onChange={(e) => {
                          const next = new Set(picked);
                          if (e.target.checked) next.add(key(m));
                          else next.delete(key(m));
                          setPicked(next);
                        }}
                      />
                    </td>
                    <td>
                      {m.label} <span className="small muted">({KIND[m.kind]})</span>
                    </td>
                    <td className="small">
                      {m.changes.map((c) => (
                        <div key={c.where}>
                          {c.where}: <span className="mono">{c.from}</span> → <span className="mono">{c.to}</span>
                        </div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {scan.hints.length > 0 && (
            <div className="warn-box small">
              <strong>{t("npmUi.networkChange.notAutomaticDoThisYourself")}</strong>
              <ul>
                {scan.hints.map((h, i) => (
                  <li key={i}>
                    {h.where}: {h.message}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {scan.moves.length > 0 && (
            <div className="row wrap">
              <label className="row">
                <input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} />
                <span className="small">
                  {t("npmUi.networkChange.checkAfterEveryChangeTurn")}
                </span>
              </label>
              <button
                className="btn btn-primary"
                disabled={picked.size === 0 || apply.isPending}
                onClick={() => apply.mutate()}
              >
                {apply.isPending ? t("npmUi.networkChange.workingPleaseWait") : t("npmUi.networkChange.runSize", { size: picked.size })}
              </button>
            </div>
          )}
        </>
      )}
      {results && (
        <ul className="plain-list">
          {results.map((r) => (
            <li key={key(r)}>
              <Badge tone={r.status === "applied" ? "good" : r.status === "skipped" ? "neutral" : "bad"}>
                {r.status === "applied" ? t("npmUi.networkChange.succeeded") : r.status === "skipped" ? t("npmUi.networkChange.skipped") : r.status}
              </Badge>{" "}
              {r.label}
              {r.message && <span className="small muted"> · {r.message}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
