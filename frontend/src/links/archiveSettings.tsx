// Links > Leesbare kopieën (backlog 205, plugin links-archief): nieuwe links automatisch bewaren, en wat er
// nog wacht of mislukte. Apart geladen: enkel als je het venster opent (backlog 255).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LinkArchiveAuto, LinkArchiveSettings } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { ARCHIVE_BASE } from "./archive";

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
