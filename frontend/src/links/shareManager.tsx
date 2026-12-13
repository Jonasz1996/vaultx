// Links > Delen (backlog 226, plugin links-delen): een collectie delen via een geheime link, zoals de
// publieke collecties van Linkwarden. De link zie je één keer: VaultX bewaart enkel een hash van het token.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { LinkCollection, LinkShare, LinkShareCreated } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { focusHeading, moveFocus } from "../focus";
import { formatDate } from "../format";
import { SHARE_DAYS, shareState } from "./share";

const SHARES = "/api/v1/links/shares";

export function ShareManager({
  collections,
  defaultCollection,
}: {
  collections: { col: LinkCollection; depth: number }[];
  defaultCollection: string | null;
}) {
  const qc = useQueryClient();
  // Telkens vers bij het openen: hoe vaak een link geopend werd, verandert buiten deze pagina.
  const shares = useQuery({
    queryKey: ["links", "shares"],
    queryFn: () => api.get<LinkShare[]>(SHARES),
    staleTime: 0,
  });
  const [collection, setCollection] = useState(defaultCollection ?? collections[0]?.col.id ?? "");
  const [label, setLabel] = useState("");
  const [days, setDays] = useState(30);
  const [withSub, setWithSub] = useState(false);
  const [created, setCreated] = useState<LinkShareCreated | null>(null);
  const [copied, setCopied] = useState<"ja" | "zelf" | null>(null);
  const [notice, setNotice] = useState("");
  const urlField = useRef<HTMLInputElement>(null);
  const form = useRef<HTMLFormElement>(null);
  // De knop Intrekken waarop je drukte: zijn rij verdwijnt straks (backlog 230).
  const revoking = useRef<HTMLElement | null>(null);
  const hasChildren = collections.some(({ col }) => col.parent_id === collection);
  const refresh = () => void qc.invalidateQueries({ queryKey: ["links", "shares"] });

  const create = useMutation({
    mutationFn: () =>
      api.post<LinkShareCreated>(SHARES, {
        collection_id: collection,
        label,
        days,
        include_subcollections: withSub && hasChildren,
      }),
    onSuccess: (r) => {
      setCreated(r);
      setCopied(null);
      setLabel("");
      refresh();
    },
  });
  const revoke = useMutation({
    mutationFn: (s: LinkShare) => api.delete(`${SHARES}/${s.id}`),
    onSuccess: (_, s) => {
      setNotice(
        s.expired
          ? `Verlopen link naar ${s.collection_name} verwijderd.`
          : `Link naar ${s.collection_name} ingetrokken: wie hem heeft, ziet niets meer.`,
      );
      if (created?.share.id === s.id) setCreated(null);
      // De rij verdwijnt: de focus naar de kop van de dialoog, de melding hierboven leest een
      // schermlezer voor (backlog 230).
      focusHeading(revoking.current);
      refresh();
    },
  });

  // Een nieuwe link: meteen in het veld en geselecteerd, klaar om te kopiëren (backlog 230).
  useEffect(() => {
    if (created) moveFocus(urlField.current, form.current);
  }, [created]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setNotice("");
    revoke.reset();
    create.mutate();
  };

  const copy = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.url);
      setCopied("ja");
    } catch {
      // Geen klembord (bv. http op het LAN): de link selecteren, dan kopieert Ctrl+C hem.
      urlField.current?.select();
      setCopied("zelf");
    }
  };

  return (
    <div className="stack">
      <p className="small muted">
        Wie de link heeft, ziet zonder in te loggen de titels, adressen, beschrijvingen en tags van de links in
        de collectie. Geen leesbare kopieën, geen tekst van de pagina's en niet wie deelde. Zoekmachines nemen
        de pagina niet op. Elke link verloopt; intrekken kan altijd.
      </p>
      {collections.length === 0 ? (
        <p className="small">Maak eerst een collectie: je deelt altijd een collectie.</p>
      ) : (
        <form ref={form} className="share-form" onSubmit={submit}>
          <label className="field">
            Collectie
            <select
              value={collection}
              required
              onChange={(e) => {
                setCollection(e.target.value);
                setWithSub(false);
              }}
            >
              {collections.map(({ col, depth }) => (
                <option key={col.id} value={col.id}>
                  {"  ".repeat(depth) + col.name}
                </option>
              ))}
            </select>
          </label>
          {hasChildren && (
            <label className="check">
              <input type="checkbox" checked={withSub} onChange={(e) => setWithSub(e.target.checked)} /> Ook de
              subcollecties (ook die er later bijkomen)
            </label>
          )}
          <label className="field">
            Voor wie? (enkel voor jou, om de link later te herkennen)
            <input value={label} maxLength={200} placeholder="bv. Voor An" onChange={(e) => setLabel(e.target.value)} />
          </label>
          <label className="field">
            Geldig
            <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {SHARE_DAYS.map((d) => (
                <option key={d.days} value={d.days}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>
          <div className="form-actions">
            <button className="btn btn-primary" disabled={create.isPending || !collection}>
              {create.isPending ? "Maken…" : "Geheime link maken"}
            </button>
          </div>
        </form>
      )}
      {created && (
        <div className="info-box stack">
          <strong>Geheime link naar {created.share.collection_name}</strong>
          <div className="share-url">
            <input
              ref={urlField}
              readOnly
              aria-label="Geheime link"
              value={created.url}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button className="btn" type="button" onClick={() => void copy()}>
              {copied === "ja" ? "Gekopieerd" : "Kopiëren"}
            </button>
          </div>
          <span className="small" role="status">
            {copied === "zelf"
              ? "Kopiëren lukte niet vanzelf: de link is geselecteerd, kopieer hem met Ctrl+C (⌘C)."
              : "Deze link zie je maar één keer: VaultX bewaart enkel een hash. Kwijt? Maak een nieuwe en trek deze in."}
          </span>
        </div>
      )}
      <ErrorBox error={create.error ?? revoke.error} />
      <p className="small" role="status">
        {notice}
      </p>
      {shares.isLoading ? (
        <Loading />
      ) : !shares.data?.length ? (
        <p className="muted small">Je deelt nog geen collecties.</p>
      ) : (
        <ul className="share-list" aria-label="Deellinks">
          {shares.data.map((s) => (
            <li key={s.id} className={s.expired ? "share-expired" : undefined}>
              <div className="feed-main">
                <strong>
                  {s.collection_name}
                  {s.include_subcollections && " (met subcollecties)"}
                </strong>
                <span className="small muted">
                  {s.label || "Zonder naam"} · gemaakt op {formatDate(s.created_at)}
                </span>
                <span className="small">{shareState(s, formatDate)}</span>
              </div>
              <button
                className="btn btn-ghost btn-danger-text"
                disabled={revoke.isPending}
                aria-label={`${s.expired ? "Verwijderen" : "Intrekken"}: ${s.collection_name}${s.label ? ` (${s.label})` : ""}`}
                onClick={(e) => {
                  revoking.current = e.currentTarget;
                  const ask = s.expired
                    ? `Verlopen link naar "${s.collection_name}" verwijderen?`
                    : `Link naar "${s.collection_name}" intrekken? Wie hem heeft, ziet de collectie dan niet meer.`;
                  if (!confirm(ask)) return;
                  setNotice("");
                  create.reset();
                  revoke.mutate(s);
                }}
              >
                {s.expired ? "Verwijderen" : "Intrekken"}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
