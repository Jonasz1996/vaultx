// Nieuw in deze versie (backlog 183): na een update via ClusterForge welke PR's er bij kwamen, met
// wat je bij de update moet doen of weten. Op Systeemstatus volledig, op het dashboard als melding
// tot je *Gezien* kiest (per beheerder).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { Badge, Card, ErrorBox } from "../components/ui";
import { formatDate } from "../format";
import { KIND_LABEL, inlineMarkdown, releaseHeadline, type ReleaseItem, type ReleaseOverview } from "./releaseModel";

export const RELEASES = ["systeem", "releases"];

export function useReleases(enabled: boolean) {
  return useQuery({
    queryKey: RELEASES,
    queryFn: () => api.get<ReleaseOverview>("/api/v1/system/releases"),
    enabled,
    staleTime: 60_000,
  });
}

function useSeen() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.post<void>("/api/v1/system/releases/seen", { release_id: id }),
    onSuccess: () => qc.invalidateQueries({ queryKey: RELEASES }),
  });
}

function Markdown({ text }: { text: string }) {
  return (
    <>
      {inlineMarkdown(text).map((p, i) =>
        p.kind === "code" ? (
          <code key={i}>{p.text}</code>
        ) : p.kind === "strong" ? (
          <strong key={i}>{p.text}</strong>
        ) : p.kind === "em" ? (
          <em key={i}>{p.text}</em>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </>
  );
}

export function ReleaseItemRow({ item }: { item: ReleaseItem }) {
  const migration = item.migration && item.migration.toLowerCase() !== "geen" ? item.migration : null;
  return (
    <li className="release-item">
      <div className="row wrap">
        {item.url ? (
          <a href={item.url} target="_blank" rel="noopener noreferrer">
            #{item.pr}
          </a>
        ) : (
          <span>#{item.pr}</span>
        )}
        <strong>{item.title ?? "(niet meer in CHANGELOG.md)"}</strong>
        {migration && <Badge tone="neutral">migratie {migration}</Badge>}
        {item.kind !== "niets" && <Badge tone={item.kind === "doen" ? "warn" : "neutral"}>{KIND_LABEL[item.kind]}</Badge>}
      </div>
      {item.kind !== "niets" && (
        <p className="small muted">
          Bij de update: <Markdown text={item.on_update} />
        </p>
      )}
    </li>
  );
}

/** Kaart op Systeemstatus. */
export function ReleaseCard({ overview }: { overview: ReleaseOverview }) {
  const seen = useSeen();
  const { releases, unseen, latest_id, since } = overview;
  return (
    <Card
      title="Nieuw in deze versie"
      actions={
        unseen && latest_id ? (
          <button className="btn" disabled={seen.isPending} onClick={() => seen.mutate(latest_id)}>
            Gezien
          </button>
        ) : undefined
      }
    >
      <ErrorBox error={seen.error} />
      {releases.length === 0 ? (
        <p className="muted">
          {since
            ? `VaultX houdt dit bij sinds ${formatDate(since)}. Na de volgende update zie je hier welke PR's er bij kwamen en wat je bij de update moet doen.`
            : "VaultX begint dit bij te houden bij de volgende start (binnen 5 minuten na het aanzetten van de plugin)."}
        </p>
      ) : (
        <>
          <p>{unseen ? releaseHeadline(overview) : "De laatste update, al gezien:"}</p>
          {releases.map((r) => (
            <section key={r.id} aria-label={`Update van ${formatDate(r.created_at)}`}>
              <h3 className="small muted">
                {formatDate(r.created_at)}: commit <code>{r.commit_short ?? "onbekend"}</code>, versie {r.version}
              </h3>
              <ul className="release-list">
                {r.items.map((i) => (
                  <ReleaseItemRow key={i.pr} item={i} />
                ))}
              </ul>
            </section>
          ))}
        </>
      )}
    </Card>
  );
}

/** Melding op het dashboard voor beheerders, tot ze *Gezien* kiezen. */
export function ReleaseNotice() {
  const releases = useReleases(true);
  const seen = useSeen();
  const o = releases.data;
  if (!o?.unseen || !o.latest_id) return null;
  const latest = o.latest_id;
  return (
    <div className="info-box row wrap" role="status">
      <span>{releaseHeadline(o)}</span>
      <Link to="/systeem">Wat is er nieuw?</Link>
      <button className="btn btn-ghost" disabled={seen.isPending} onClick={() => seen.mutate(latest)}>
        Gezien
      </button>
    </div>
  );
}
