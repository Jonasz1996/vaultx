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
import { t } from "../i18n";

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
          ? t("linksUi.shareManager.expiredLinkToCollectionName", { collection_name: s.collection_name })
          : t("linksUi.shareManager.linkToCollectionNameRevoked", { collection_name: s.collection_name }),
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
        {t("linksUi.shareManager.whoeverHasTheLinkSees")}
      </p>
      {collections.length === 0 ? (
        <p className="small">{t("linksUi.shareManager.createACollectionFirstYou")}</p>
      ) : (
        <form ref={form} className="share-form" onSubmit={submit}>
          <label className="field">
            {t("linksUi.shareManager.collection")}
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
              <input type="checkbox" checked={withSub} onChange={(e) => setWithSub(e.target.checked)} /> {t("linksUi.shareManager.theSubcollectionsTooAlsoThose")}
            </label>
          )}
          <label className="field">
            {t("linksUi.shareManager.forWhomOnlyForYou")}
            <input value={label} maxLength={200} placeholder={t("linksUi.shareManager.eGForAn")} onChange={(e) => setLabel(e.target.value)} />
          </label>
          <label className="field">
            {t("linksUi.shareManager.valid")}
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
              {create.isPending ? t("linksUi.shareManager.creating") : t("linksUi.shareManager.createSecretLink")}
            </button>
          </div>
        </form>
      )}
      {created && (
        <div className="info-box stack">
          <strong>{t("linksUi.shareManager.secretLinkTo")} {created.share.collection_name}</strong>
          <div className="share-url">
            <input
              ref={urlField}
              readOnly
              aria-label={t("linksUi.shareManager.secretLink")}
              value={created.url}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button className="btn" type="button" onClick={() => void copy()}>
              {copied === "ja" ? t("linksUi.shareManager.copied") : t("linksUi.shareManager.copy")}
            </button>
          </div>
          <span className="small" role="status">
            {copied === "zelf"
              ? t("linksUi.shareManager.copyingDidnTWorkBy")
              : t("linksUi.shareManager.youOnlySeeThisLink")}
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
        <p className="muted small">{t("linksUi.shareManager.youArenTSharingAny")}</p>
      ) : (
        <ul className="share-list" aria-label={t("linksUi.shareManager.shareLinks")}>
          {shares.data.map((s) => (
            <li key={s.id} className={s.expired ? "share-expired" : undefined}>
              <div className="feed-main">
                <strong>
                  {s.collection_name}
                  {s.include_subcollections && t("linksUi.shareManager.withSubcollections")}
                </strong>
                <span className="small muted">
                  {s.label || t("linksUi.shareManager.withoutAName")} {t("linksUi.shareManager.createdOn")} {formatDate(s.created_at)}
                </span>
                <span className="small">{shareState(s, formatDate)}</span>
              </div>
              <button
                className="btn btn-ghost btn-danger-text"
                disabled={revoke.isPending}
                aria-label={`${s.expired ? t("linksUi.shareManager.delete") : t("linksUi.shareManager.revoke")}: ${s.collection_name}${s.label ? ` (${s.label})` : ""}`}
                onClick={(e) => {
                  revoking.current = e.currentTarget;
                  const ask = s.expired
                    ? t("linksUi.shareManager.deleteExpiredLinkToCollection", { collection_name: s.collection_name })
                    : t("linksUi.shareManager.revokeLinkToCollectionName", { collection_name: s.collection_name });
                  if (!confirm(ask)) return;
                  setNotice("");
                  create.reset();
                  revoke.mutate(s);
                }}
              >
                {s.expired ? t("linksUi.shareManager.delete") : t("linksUi.shareManager.revoke")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
