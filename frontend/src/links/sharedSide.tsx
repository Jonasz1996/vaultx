// Backlog 260 (plugin links-samenwerken): collecties delen met gebruikers en teams. Dit deel laadt met Links
// mee (de zijbalk); het venster om te delen en de weergave van een gedeelde collectie staan in members.tsx en
// laden pas als je ze opent.

import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { CollabCollection } from "../api/types";
import { useT } from "../i18n";

/** ?c=gedeeld:<id> in Links: een collectie die met jou gedeeld is. */
export const SHARED_PREFIX = "gedeeld:";

export function sharedIdOf(view: string): string | null {
  return view.startsWith(SHARED_PREFIX) ? view.slice(SHARED_PREFIX.length) : null;
}

export interface Sharing {
  /** Per eigen collectie: met hoeveel gebruikers en teams ze gedeeld is. */
  members: Record<string, number>;
  shared_with_me: number;
}

export function useSharing(on: boolean) {
  return useQuery({
    queryKey: ["links", "sharing"],
    queryFn: () => api.get<Sharing>("/api/v1/links/sharing"),
    enabled: on,
    staleTime: 30_000,
  }).data;
}

export function useCollabCollections(on: boolean) {
  return useQuery({
    queryKey: ["links", "shared"],
    queryFn: () => api.get<CollabCollection[]>("/api/v1/links/shared"),
    enabled: on,
  });
}

/** De gedeelde collecties als boom: een collectie onder haar bovenliggende, als die ook gedeeld is. */
export function sharedTree(items: CollabCollection[]): { col: CollabCollection; depth: number }[] {
  const byParent = new Map<string | null, CollabCollection[]>();
  const ids = new Set(items.map((c) => c.id));
  for (const c of items) {
    const parent = c.parent_id && ids.has(c.parent_id) ? c.parent_id : null;
    byParent.set(parent, [...(byParent.get(parent) ?? []), c]);
  }
  const out: { col: CollabCollection; depth: number }[] = [];
  const seen = new Set<string>();
  const walk = (parent: string | null, depth: number) => {
    for (const c of (byParent.get(parent) ?? []).sort((a, b) => a.name.localeCompare(b.name))) {
      if (seen.has(c.id)) continue;
      seen.add(c.id);
      out.push({ col: c, depth });
      walk(c.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

export function SharedSide({
  items,
  active,
  onPick,
}: {
  items: CollabCollection[];
  active: string | null;
  onPick: (id: string) => void;
}) {
  const t = useT();
  if (!items.length) return null;
  return (
    <>
      <div className="side-label" title={t("links.members.sideHint")}>
        {t("links.members.side")}
      </div>
      <ul className="tree">
        {sharedTree(items).map(({ col, depth }) => (
          <li key={col.id}>
            <button
              className={`tree-item link-col depth-${Math.min(depth, 6)}${active === col.id ? " active" : ""}`}
              onClick={() => onPick(col.id)}
              title={t("links.members.from", { owner: col.owner })}
            >
              <span className="truncate">
                <svg className="link-dot" viewBox="0 0 10 10" aria-hidden="true">
                  <circle cx="5" cy="5" r="5" fill={col.color} />
                </svg>
                {col.name}
              </span>
              <span className="count">{col.link_count || ""}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
