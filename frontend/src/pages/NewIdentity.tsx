// Keuzescherm voor een Authentik-identiteit die VaultX nog niet kent (bv. akadmin). VaultX maakt
// daarvoor niet vanzelf een nieuw, leeg account: je koppelt ze aan je bestaande account, of je
// maakt bewust een nieuw account.

import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api/client";
import type { Me } from "../api/types";
import { ErrorBox } from "../components/ui";
import { userLabel } from "../format";

interface Pending {
  username: string | null;
  email: string | null;
  name: string | null;
  can_create?: boolean;
}

export function NewIdentityPage() {
  const [params] = useSearchParams();
  const next = params.get("next") ?? "/";
  const [pending, setPending] = useState<Pending | null | undefined>(undefined);
  const [me, setMe] = useState<Me | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [linked, setLinked] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<Pending>("/auth/pending")
      .then(setPending)
      .catch(() => setPending(null));
    api
      .get<Me>("/api/v1/me")
      .then(setMe)
      .catch(() => setMe(null));
  }, []);

  const here = `/login/nieuw${next !== "/" ? `?next=${encodeURIComponent(next)}` : ""}`;
  const who = pending ? (pending.username ?? pending.email ?? "deze identiteit") : "";

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };
  const link = () =>
    run(async () => {
      const res = await api.post<{ linked: string }>("/auth/pending/link", {});
      setLinked(res.linked);
      setBusy(false);
    });
  const create = () =>
    run(async () => {
      const res = await api.post<{ redirect_url: string }>("/auth/pending/create", {});
      window.location.assign(next !== "/" ? next : res.redirect_url);
    });
  const cancel = () =>
    run(async () => {
      await api.post("/auth/pending/cancel", {});
      window.location.assign("/login?lokaal=1");
    });

  return (
    <main className="login">
      <div className="login-card">
        <img src="/favicon.svg" alt="" width={48} height={48} />
        <h1>VaultX</h1>
        {pending === undefined ? (
          <p className="muted" role="status">
            Laden…
          </p>
        ) : linked ? (
          <>
            <div className="info-box">
              Gekoppeld. Voortaan kom je met Authentik-account <strong>{linked}</strong> in je VaultX-account
              {me ? ` ${userLabel(me)}` : ""}.
            </div>
            <a className="btn btn-primary btn-wide" href={next}>
              Verder
            </a>
          </>
        ) : !pending ? (
          <>
            <p className="muted">Er wacht geen Authentik-account op een keuze (meer). Log opnieuw in.</p>
            <a className="btn btn-primary btn-wide" href="/login?lokaal=1">
              Naar de loginpagina
            </a>
          </>
        ) : (
          <>
            <p>
              Je meldde aan bij Authentik als <strong>{who}</strong>
              {pending.email && pending.email !== who ? ` (${pending.email})` : ""}. VaultX kent dat account nog niet.
            </p>
            <ErrorBox error={error} />
            {me ? (
              <>
                <p className="muted small">
                  Je bent aangemeld als <strong>{userLabel(me)}</strong>. Na het koppelen kom je met {who} in dit
                  account, met dezelfde kluis en notities.
                </p>
                <button className="btn btn-primary btn-wide" onClick={link} disabled={busy}>
                  Koppelen aan {userLabel(me)}
                </button>
              </>
            ) : (
              <>
                <p className="muted small">
                  Heb je al een VaultX-account? Log daar eerst mee in (bv. met e-mail en wachtwoord), daarna koppel je{" "}
                  {who} eraan.
                </p>
                <a className="btn btn-primary btn-wide" href={`/login?lokaal=1&next=${encodeURIComponent(here)}`}>
                  Koppelen aan mijn bestaande account
                </a>
              </>
            )}
            {pending.can_create ? (
              <button className="btn btn-wide" onClick={create} disabled={busy}>
                Nieuw VaultX-account maken
              </button>
            ) : (
              <p className="muted small">
                Nieuwe accounts via Authentik staan uit. Heb je nog geen VaultX-account, vraag er dan een aan
                de beheerder.
              </p>
            )}
            <button className="btn btn-ghost btn-wide" onClick={cancel} disabled={busy}>
              Annuleren
            </button>
          </>
        )}
      </div>
    </main>
  );
}
