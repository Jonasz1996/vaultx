// Is er een nieuwere VaultX? (plugin updates, backlog 184, standaard uit): op Systeemstatus de
// commit op GitHub, de PR's die er bij komen met wat je bij de update moet doen, en de commit om in
// ClusterForge te zetten. GitHub niet bereikbaar = "niet nagekeken", nooit een fout.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading } from "../components/ui";
import { formatDate, relative } from "../format";
import { useCopy } from "../vault/clipboard";
import { countsText, type ReleaseItem, type ReleaseOverview } from "./releaseModel";
import { ReleaseItemRow } from "./systemReleases";

export interface UpdatesOverview {
  repo: string;
  branch: string;
  checked_at: string;
  running: { commit: string | null; commit_short: string | null; version: string };
  latest: { commit: string; commit_short: string; date: string | null; url: string } | null;
  status: "nieuwer" | "actueel" | "onbekend";
  message: string | null;
  items: ReleaseItem[];
  counts: ReleaseOverview["counts"];
  cached: boolean;
}

const UPDATES = ["systeem", "updates"];

export function UpdatesCard() {
  const qc = useQueryClient();
  const { copied, copy } = useCopy();
  const q = useQuery({
    queryKey: UPDATES,
    queryFn: () => api.get<UpdatesOverview>("/api/v1/system/updates"),
    staleTime: 5 * 60_000,
  });
  const again = useMutation({
    mutationFn: () => api.get<UpdatesOverview>("/api/v1/system/updates", { vernieuwen: "true" }),
    onSuccess: (d) => qc.setQueryData(UPDATES, d),
  });
  const o = q.data;
  const latest = o?.status === "nieuwer" ? o.latest : null;
  return (
    <Card
      title="Nieuwere versie"
      actions={
        <button className="btn" disabled={q.isFetching || again.isPending} onClick={() => again.mutate()}>
          {again.isPending ? "Bezig…" : "Opnieuw kijken"}
        </button>
      }
    >
      <ErrorBox error={q.error ?? again.error} />
      {q.isLoading && <Loading />}
      {o && latest && (
        <>
          <p>
            <Badge tone="info">nieuwer</Badge> Op GitHub staat een nieuwere VaultX: commit{" "}
            <a href={latest.url} target="_blank" rel="noopener noreferrer">
              {latest.commit_short}
            </a>
            {latest.date && <> van {formatDate(latest.date)}</>}. Erbij: {countsText(o.counts)}.
          </p>
          <p className="small">
            Bijwerken: ClusterForge &gt; cluster &gt; <em>Wijzigen</em> &gt; <em>Versie van VaultX</em>:{" "}
            <code>{latest.commit}</code>{" "}
            <button
              className="btn btn-ghost"
              onClick={() => void copy("commit", latest.commit)}
              aria-label={copied === "commit" ? "Gekopieerd" : "Commit kopiëren"}
            >
              {copied === "commit" ? "Gekopieerd" : "Kopiëren"}
            </button>
          </p>
          <ul className="release-list">
            {o.items.map((i) => (
              <ReleaseItemRow key={i.pr} item={i} />
            ))}
          </ul>
        </>
      )}
      {o && o.status === "actueel" && (
        <p>
          <Badge tone="good">actueel</Badge> Je draait de nieuwste VaultX van <code>{o.branch}</code>
          {o.running.commit_short && (
            <>
              {" "}
              (commit <code>{o.running.commit_short}</code>)
            </>
          )}
          .{o.message && <span className="muted"> {o.message}</span>}
        </p>
      )}
      {o && o.status === "onbekend" && (
        <p className="muted">
          Niet nagekeken: {o.message ?? "GitHub antwoordde niet."} Met VaultX zelf is niets mis.
        </p>
      )}
      {o && (
        <p className="small muted">
          Nagekeken {relative(o.checked_at)} op GitHub ({o.repo}, {o.branch}); een uur onthouden. Hier draait versie{" "}
          {o.running.version}
          {o.running.commit_short && <>, commit {o.running.commit_short}</>}.
        </p>
      )}
    </Card>
  );
}
