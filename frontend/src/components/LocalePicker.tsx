// Taalkeuze per gebruiker (onder de naam in het menu). "Standaard" = de standaardtaal van de
// installatie (Instellingen > Integraties > Taal). Een taal toevoegen = een bestand in src/i18n/locales.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";
import { api } from "../api/client";
import type { Me } from "../api/types";
import { available, setLocale, supported, translate, useT } from "../i18n";

export function LocalePicker({ me }: { me: Me }) {
  const t = useT();
  const id = useId();
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: (locale: string | null) => api.put("/api/v1/me/locale", { locale }),
    onMutate: (locale) => setLocale(locale, me.default_locale),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["me"] }),
  });
  const def = supported(me.default_locale) ?? "en";
  const defName = translate(def, "_name");
  return (
    <div className="small">
      <label htmlFor={id} className="muted">
        {t("shell.language")}
      </label>{" "}
      <select
        id={id}
        className="locale-select"
        value={me.locale ?? ""}
        disabled={save.isPending}
        onChange={(e) => save.mutate(e.target.value || null)}
      >
        <option value="">{t("shell.languageDefault", { name: defName })}</option>
        {available().map((l) => (
          <option key={l.code} value={l.code} lang={l.code}>
            {l.name}
          </option>
        ))}
      </select>
    </div>
  );
}
