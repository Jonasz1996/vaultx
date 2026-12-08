import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { Card, ErrorBox, Loading } from "../components/ui";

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

  if (!data.data) return <Card title="Equivalente domeinen">{data.error ? <ErrorBox error={data.error} /> : <Loading />}</Card>;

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
    <Card title="Equivalente domeinen">
      <p className="small">
        Domeinen of IP-adressen in één groep gelden bij het invullen als één site, zoals de domeinregels van Bitwarden.
        Bijvoorbeeld <code>example.com, 192.168.1.10</code>: een login van <code>https://vault.example.com</code> staat
        dan ook klaar op <code>https://192.168.1.10</code>.
      </p>
      <p className="small muted">
        De Bitwarden-apps vergelijken het hoofddomein (<code>example.com</code>) of het IP-adres en halen een wijziging op
        bij hun volgende sync. VaultX Invuller (0.9.3) let ook op de poort, vult nooit een https-login in op een
        http-pagina en kent ook een volledige hostnaam (<code>vault.example.com</code>) voor een nauwere koppeling.
      </p>
      <ErrorBox error={save.error} />
      {rows.length === 0 && <p className="muted small">Nog geen groepen.</p>}
      <ul className="domain-rules">
        {rows.map((text, i) => (
          <li key={i} className="row">
            <label className="field domain-rule">
              <span className="small muted">Groep {i + 1}</span>
              <input
                value={text}
                placeholder="example.com, 192.168.1.10"
                spellCheck={false}
                autoCapitalize="off"
                onChange={(e) => edit(rows.map((r, j) => (j === i ? e.target.value : r)))}
              />
            </label>
            <button className="btn btn-ghost btn-danger-text" onClick={() => edit(rows.filter((_, j) => j !== i))}>
              Verwijderen<span className="sr-only"> (groep {i + 1})</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="row wrap">
        <button className="btn" onClick={() => edit([...rows, ""])}>
          + Groep
        </button>
        <button className="btn btn-primary" disabled={!changed || save.isPending} onClick={() => save.mutate(groups)}>
          {save.isPending ? "Bewaren…" : "Bewaren"}
        </button>
        {saved && !changed && (
          <span className="small muted" role="status">
            Bewaard. De apps halen het op bij hun volgende sync.
          </span>
        )}
      </div>
    </Card>
  );
}
