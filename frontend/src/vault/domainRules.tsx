import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { Card, ErrorBox, Loading } from "../components/ui";
import { useT } from "../i18n";

type Groups = { groups: string[][] };

const DOMAINS_URL = "/api/v1/me/vault/domains";

/** "a.example, b.example" naar een lijst; lege stukken weg. */
export function splitGroup(text: string): string[] {
  return text
    .split(/[,\s;]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/**
 * Equivalente domeinen (backlog 192, plugin domeinen): groepen die bij het invullen als één site
 * gelden, zoals de domeinregels van Bitwarden. Elke groep is één tekstveld met komma's ertussen.
 */
export function DomainRulesCard() {
  const t = useT();
  const qc = useQueryClient();
  const data = useQuery({ queryKey: ["vault-domains"], queryFn: () => api.get<Groups>(DOMAINS_URL) });
  // null = zoals op de server; een wijziging maakt er een eigen lijst van tot je bewaart.
  const [edited, setEdited] = useState<string[] | null>(null);
  const [saved, setSaved] = useState(false);
  const server = data.data?.groups ?? [];

  const save = useMutation({
    mutationFn: (groups: string[][]) => api.put<Groups>(DOMAINS_URL, { groups }),
    onSuccess: (r) => {
      // De server schoont op (kleine letters, zonder https:// of poort): toon wat hij bewaarde.
      qc.setQueryData(["vault-domains"], r);
      setEdited(null);
      setSaved(true);
    },
  });

  if (!data.data) return <Card title={t("myvault.domainRulesCard.title")}>{data.error ? <ErrorBox error={data.error} /> : <Loading />}</Card>;

  const rows = edited ?? server.map((g) => g.join(", "));

  // Lege rijen gaan mee naar de server: zo klopt "Groep 3" in een fout met de rij op het scherm.
  const groups = rows.map(splitGroup);
  const changed = JSON.stringify(groups.filter((g) => g.length)) !== JSON.stringify(server);
  const edit = (next: string[]) => {
    setEdited(next);
    setSaved(false);
    // Een oude fout verdwijnt zodra je iets aanpast.
    if (save.error) save.reset();
  };

  return (
    <Card title={t("myvault.domainRulesCard.title")}>
      <p className="small">
        {t("myvault.domainRulesCard.introBefore")}{" "}<code>example.com, 192.168.1.10</code>{t("myvault.domainRulesCard.introMiddle")}{" "}<code>https://vault.example.com</code>{" "}{t("myvault.domainRulesCard.introAfter")}{" "}<code>https://192.168.1.10</code>.
      </p>
      <p className="small muted">
        {t("myvault.domainRulesCard.howBefore")}<code>example.com</code>{t("myvault.domainRulesCard.howMiddle")}<code>vault.example.com</code>{t("myvault.domainRulesCard.howAfter")}
      </p>
      <ErrorBox error={save.error} />
      {rows.length === 0 && <p className="muted small">{t("myvault.domainRulesCard.empty")}</p>}
      <ul className="domain-rules">
        {rows.map((text, i) => (
          <li key={i} className="row">
            <label className="field domain-rule">
              <span className="small muted">{t("myvault.domainRulesCard.group", { i: i + 1 })}</span>
              <input
                value={text}
                placeholder="example.com, 192.168.1.10"
                spellCheck={false}
                autoCapitalize="off"
                onChange={(e) => edit(rows.map((r, j) => (j === i ? e.target.value : r)))}
              />
            </label>
            <button className="btn btn-ghost btn-danger-text" onClick={() => edit(rows.filter((_, j) => j !== i))}>
              {t("myvault.domainRulesCard.delete")}<span className="sr-only">{" "}{t("myvault.domainRulesCard.groupN", { i: i + 1 })}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="row wrap">
        <button className="btn" onClick={() => edit([...rows, ""])}>
          {t("myvault.domainRulesCard.addGroup")}
        </button>
        <button className="btn btn-primary" disabled={!changed || save.isPending} onClick={() => save.mutate(groups)}>
          {save.isPending ? t("myvault.domainRulesCard.saving") : t("myvault.domainRulesCard.save")}
        </button>
        {saved && !changed && (
          <span className="small muted" role="status">
            {t("myvault.domainRulesCard.saved")}
          </span>
        )}
      </div>
    </Card>
  );
}
