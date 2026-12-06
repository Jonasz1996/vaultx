// Mijn account > Authentik-accounts: meerdere Authentik-identiteiten (bv. jonas en akadmin) komen
// in hetzelfde VaultX-account. Koppelen gaat via een gewone Authentik-login met ?link=1.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { formatDate, relative } from "../format";
import { Badge, Card, Empty, ErrorBox } from "./ui";

interface Identities {
  primary: { issuer: string; username: string | null; email: string | null } | null;
  linked: {
    id: string;
    username: string | null;
    email: string | null;
    created_at: string;
    last_login_at: string | null;
  }[];
}

export function AuthentikIdentities({ justLinked }: { justLinked: string | null }) {
  const qc = useQueryClient();
  const methods = useQuery({
    queryKey: ["auth", "methods"],
    queryFn: () => api.get<{ authentik: boolean }>("/auth/methods"),
  });
  const authentik = !!methods.data?.authentik;
  const q = useQuery({ queryKey: ["me", "identities"], queryFn: () => api.get<Identities>("/api/v1/me/identities") });
  const unlink = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/me/identities/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["me", "identities"] }),
  });
  const here = window.location.pathname;
  const linkHref = `/auth/login?${new URLSearchParams({ link: "1", next: here })}`;
  const data = q.data;
  return (
    <Card
      title="Authentik-accounts"
      actions={
        authentik && (
          <a className="btn" href={linkHref}>
            Authentik-account koppelen
          </a>
        )
      }
    >
      <ErrorBox error={q.error ?? unlink.error} />
      {methods.data && !authentik && (
        <div className="info-box small">Koppelen kan enkel op het adres waar Authentik-login werkt.</div>
      )}
      {justLinked === "1" && <div className="info-box small">Het Authentik-account is gekoppeld.</div>}
      {justLinked === "eigen" && (
        <div className="warn-box small">
          Je meldde bij Authentik aan met het account dat al bij dit VaultX-account hoort. Meld bij Authentik af en kies
          bij het koppelen het andere account (bv. akadmin).
        </div>
      )}
      <p className="muted small">
        Authentik is een extra manier om in te loggen: je e-mail en wachtwoord blijven altijd werken. Koppel hier een
        tweede Authentik-account (bv. akadmin), dan kom je daarmee in dit account in plaats van in een nieuw, leeg
        account. Ben je bij Authentik al als een ander account aangemeld, meld daar dan eerst af.
      </p>
      {data && !data.primary && !data.linked.length && <Empty>Nog geen Authentik-account gekoppeld.</Empty>}
      {data && (data.primary || data.linked.length > 0) && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Authentik-account</th>
                <th>Gekoppeld</th>
                <th>Laatst gebruikt</th>
                <th><span className="sr-only">Acties</span></th>
              </tr>
            </thead>
            <tbody>
              {data.primary && (
                <tr>
                  <td>
                    {data.primary.username ?? data.primary.email} <Badge tone="info">eigen</Badge>
                  </td>
                  <td className="muted">—</td>
                  <td className="muted">—</td>
                  <td />
                </tr>
              )}
              {data.linked.map((i) => (
                <tr key={i.id}>
                  <td>
                    {i.username ?? i.email}
                    {i.email && i.username && <span className="muted small"> {i.email}</span>}
                  </td>
                  <td>{formatDate(i.created_at)}</td>
                  <td>{i.last_login_at ? relative(i.last_login_at) : "nooit"}</td>
                  <td>
                    <button
                      className="btn btn-ghost small"
                      onClick={() => unlink.mutate(i.id)}
                      disabled={unlink.isPending}
                    >
                      Loskoppelen
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
