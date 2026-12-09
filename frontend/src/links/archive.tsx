// Links > leesbare kopie (backlog 205, plugin links-archief): per link de pagina bewaren als leesbare
// tekst (VaultX haalt ze op en houdt enkel het artikel over), en de keuze om nieuwe links automatisch
// te bewaren. De kopie zelf toont Links met de bestaande leesweergave (Readable).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { LinkArchiveAuto, LinkArchiveSettings, LinkItem } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { formatDate } from "../format";

export const ARCHIVE_BASE = "/api/v1/links/archief";

/** Waarom een link (nog) geen kopie heeft, in één zin; leeg als er niets te melden is. */
export function archiveNote(link: Pick<LinkItem, "archive_status" | "archive_error">): string {
  if (link.archive_status === "mislukt") {
    return `Bewaren mislukt${link.archive_error ? `: ${link.archive_error}` : ""}.`;
  }
  if (link.archive_status === "wachtrij" && link.archive_error) {
    return `Vorige poging mislukt (${link.archive_error}); VaultX probeert het later opnieuw.`;
  }
  return "";
}

function message(err: unknown): string {
  if (err instanceof ApiError || err instanceof Error) return err.message;
  return "Bewaren lukte niet";
}

/** Bewaren (of vernieuwen) van één link; geeft de bijgewerkte link terug. */
export function useSaveCopy(onSaved: (link: LinkItem) => void) {
  return useMutation({
    mutationFn: (link: LinkItem) => api.post<LinkItem>(`${ARCHIVE_BASE}/${link.id}`, {}),
    onSuccess: onSaved,
  });
}

/**
 * In een rij van Links: "Kopie bewaren" voor een link zonder leesbare kopie, of de stand als ze nog
 * wacht of mislukte (met de reden eronder).
 */
export function SaveCopyChip({ link, onSaved }: { link: LinkItem; onSaved: (link: LinkItem) => void }) {
  const save = useSaveCopy(onSaved);
  const note = archiveNote(link);
  const waiting = link.archive_status === "wachtrij";
  return (
    <>
      {waiting && !save.isPending ? (
        <span className="chip chip-archive" title={note || "VaultX bewaart deze pagina zo dadelijk"}>
          Wordt bewaard…
        </span>
      ) : (
        <button
          className={`chip ${link.archive_status === "mislukt" ? "chip-warn" : "chip-archive"}`}
          title="Een leesbare kopie van deze pagina bewaren (VaultX haalt ze nu op)"
          disabled={save.isPending}
          onClick={() => save.mutate(link)}
        >
          {save.isPending ? "Bewaren…" : link.archive_status === "mislukt" ? "Opnieuw bewaren" : "Kopie bewaren"}
        </button>
      )}
      {save.error ? (
        <span className="small error-text link-note" role="alert">
          {message(save.error)}
        </span>
      ) : (
        note && <span className="small muted link-note">{note}</span>
      )}
    </>
  );
}

/** Onder de leesbare versie: wanneer bewaard, opnieuw bewaren of de kopie verwijderen. */
export function CopyActions({
  link,
  savedAt,
  truncated,
  onChanged,
}: {
  link: LinkItem;
  savedAt?: string;
  truncated?: boolean;
  onChanged: (link: LinkItem | null) => void;
}) {
  const save = useSaveCopy((l) => onChanged(l));
  const remove = useMutation({
    mutationFn: () => api.delete(`${ARCHIVE_BASE}/${link.id}`),
    onSuccess: () => onChanged(null),
  });
  const copy = link.archives.find((a) => a.kind === "readable");
  return (
    <div className="stack">
      {truncated && (
        <p className="small muted">De pagina was groter dan 2 MB; enkel het begin is bewaard.</p>
      )}
      <div className="row wrap">
        <span className="small muted grow">
          {savedAt || copy ? `Bewaard op ${formatDate(savedAt ?? copy?.created_at)}.` : ""}
        </span>
        <button className="btn" disabled={save.isPending} onClick={() => save.mutate(link)}>
          {save.isPending ? "Bewaren…" : "Opnieuw bewaren"}
        </button>
        <button
          className="btn btn-ghost btn-danger-text"
          disabled={remove.isPending}
          onClick={() => {
            if (confirm("De leesbare kopie verwijderen? De tekst om in te zoeken gaat ook weg.")) remove.mutate();
          }}
        >
          Kopie verwijderen
        </button>
      </div>
      <ErrorBox error={save.error ?? remove.error} />
    </div>
  );
}

const CHOICES: { value: LinkArchiveAuto; label: string; hint: string }[] = [
  { value: "uit", label: "Nee", hint: "Enkel als je bij een link op Kopie bewaren klikt." },
  {
    value: "zelf",
    label: "Links die ik zelf toevoeg",
    hint: "In Links of via de API. Een import (Linkwarden, bladwijzers) niet.",
  },
  { value: "alles", label: "Ook links uit RSS-feeds", hint: "Elk nieuw item uit een feed die je volgt." },
];

/** Links > Leesbare kopieën: nieuwe links automatisch bewaren, en wat er nog wacht of mislukte. */
export function ArchiveSettings({ feedsOn, onChanged }: { feedsOn: boolean; onChanged: () => void }) {
  const qc = useQueryClient();
  const key = ["links", "archive-settings"];
  const settings = useQuery({ queryKey: key, queryFn: () => api.get<LinkArchiveSettings>(`${ARCHIVE_BASE}/instellingen`) });
  const [notice, setNotice] = useState("");
  const set = useMutation({
    mutationFn: (auto: LinkArchiveAuto) => api.put<LinkArchiveSettings>(`${ARCHIVE_BASE}/instellingen`, { auto }),
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      setNotice("Bewaard.");
    },
  });
  const retry = useMutation({
    mutationFn: () => api.post<{ aantal: number }>(`${ARCHIVE_BASE}/opnieuw`, {}),
    onSuccess: (r) => {
      setNotice(r.aantal === 1 ? "1 link staat weer in de wachtrij." : `${r.aantal} links staan weer in de wachtrij.`);
      void qc.invalidateQueries({ queryKey: key });
      onChanged();
    },
  });
  if (settings.isLoading) return <Loading />;
  if (settings.error) return <ErrorBox error={settings.error} />;
  const data = settings.data;
  if (!data) return null;
  // Meteen de nieuwe keuze tonen terwijl ze bewaard wordt (anders springt de radioknop even terug).
  const current = set.isPending && set.variables ? set.variables : data.auto;
  const choices = CHOICES.filter((c) => c.value !== "alles" || feedsOn || current === "alles");
  return (
    <div className="stack">
      <p className="small muted">
        Een leesbare kopie is de tekst van de pagina zonder menu&apos;s, reclame, scripts of afbeeldingen. Je leest ze in
        VaultX, ook als de site weg is, en het zoekveld vindt ook woorden uit die tekst. VaultX haalt de pagina zelf op
        (de site ziet je server, niet je browser), hoogstens 2 MB, enkel publieke adressen of je eigen apps uit NPM.
      </p>
      <fieldset className="form-group">
        <legend>Nieuwe links automatisch bewaren</legend>
        {choices.map((c) => (
          <label key={c.value} className="check">
            <input
              type="radio"
              name="links-archief-auto"
              value={c.value}
              checked={current === c.value}
              disabled={set.isPending}
              onChange={() => {
                setNotice("");
                set.mutate(c.value);
              }}
            />
            <span>
              {c.label}
              <br />
              <span className="small muted">{c.hint}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {data.wachtrij > 0 && (
        <p className="small">
          {data.wachtrij === 1 ? "1 link wacht" : `${data.wachtrij} links wachten`} om bewaard te worden (hoogstens 20
          per minuut).
        </p>
      )}
      {data.mislukt > 0 && (
        <div className="row wrap">
          <span className="small grow">
            Bij {data.mislukt === 1 ? "1 link" : `${data.mislukt} links`} lukte bewaren niet; de reden staat bij de link.
          </span>
          <button className="btn" disabled={retry.isPending} onClick={() => retry.mutate()}>
            Opnieuw proberen
          </button>
        </div>
      )}
      {notice && (
        <p className="small muted" role="status">
          {notice}
        </p>
      )}
      <ErrorBox error={set.error ?? retry.error} />
    </div>
  );
}
