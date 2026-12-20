// Links > Leesbare kopieën (backlog 205, plugin links-archief): nieuwe links automatisch bewaren, en wat er
// nog wacht of mislukte. Apart geladen: enkel als je het venster opent (backlog 255).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LinkArchiveAuto, LinkArchiveSettings } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { ARCHIVE_BASE } from "./archive";
import { t } from "../i18n";

const CHOICES: { value: LinkArchiveAuto; label: string; hint: string }[] = [
  { value: "uit", get label() { return t("linksUi.archiveSettings.no"); }, get hint() { return t("linksUi.archiveSettings.onlyWhenYouClickSave"); } },
  {
    value: "zelf",
    get label() { return t("linksUi.archiveSettings.linksIAddMyself"); },
    get hint() { return t("linksUi.archiveSettings.inLinksOrThroughThe"); },
  },
  { value: "alles", get label() { return t("linksUi.archiveSettings.linksFromRssFeedsToo"); }, get hint() { return t("linksUi.archiveSettings.everyNewItemFromA"); } },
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
      setNotice(t("linksUi.archiveSettings.saved"));
    },
  });
  const retry = useMutation({
    mutationFn: () => api.post<{ aantal: number }>(`${ARCHIVE_BASE}/opnieuw`, {}),
    onSuccess: (r) => {
      setNotice(r.aantal === 1 ? t("linksUi.archiveSettings.k1LinkIsBackIn") : t("linksUi.archiveSettings.aantalLinksAreBackIn", { aantal: r.aantal }));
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
        {t("linksUi.archiveSettings.aReadableCopyIsThe")}
      </p>
      <fieldset className="form-group">
        <legend>{t("linksUi.archiveSettings.saveNewLinksAutomatically")}</legend>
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
          {data.wachtrij === 1 ? t("linksUi.archiveSettings.k1LinkIsWaiting") : t("linksUi.archiveSettings.wachtrijLinksAreWaiting", { wachtrij: data.wachtrij })} {t("linksUi.archiveSettings.toBeSavedAtMost")}
        </p>
      )}
      {data.mislukt > 0 && (
        <div className="row wrap">
          <span className="small grow">
            {t("linksUi.archiveSettings.forLinks", { count: data.mislukt })} {t("linksUi.archiveSettings.savingDidnTWorkThe")}
          </span>
          <button className="btn" disabled={retry.isPending} onClick={() => retry.mutate()}>
            {t("linksUi.archiveSettings.tryAgain")}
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
