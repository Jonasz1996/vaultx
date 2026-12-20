// Keuzescherm voor een Authentik-identiteit die VaultX nog niet kent (bv. akadmin). VaultX maakt
// daarvoor niet vanzelf een nieuw, leeg account: je koppelt ze aan je bestaande account, of je
// maakt bewust een nieuw account.

import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api/client";
import type { Me } from "../api/types";
import { ErrorBox } from "../components/ui";
import { userLabel } from "../format";
import { t } from "../i18n";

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
  const who = pending ? (pending.username ?? pending.email ?? t("ui.newIdentity.thisIdentity")) : "";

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
            {t("ui.newIdentity.loading")}
          </p>
        ) : linked ? (
          <>
            <div className="info-box">
              {t("ui.newIdentity.linkedFromNowOnWith")} <strong>{linked}</strong> {t("ui.newIdentity.youGetIntoYourVaultx")}
              {me ? ` ${userLabel(me)}` : ""}.
            </div>
            <a className="btn btn-primary btn-wide" href={next}>
              {t("ui.newIdentity.continue")}
            </a>
          </>
        ) : !pending ? (
          <>
            <p className="muted">{t("ui.newIdentity.noAuthentikAccountIsWaiting")}</p>
            <a className="btn btn-primary btn-wide" href="/login?lokaal=1">
              {t("ui.newIdentity.toTheLoginPage")}
            </a>
          </>
        ) : (
          <>
            <p>
              {t("ui.newIdentity.youSignedInToAuthentik")} <strong>{who}</strong>
              {pending.email && pending.email !== who ? ` (${pending.email})` : ""}{t("ui.newIdentity.vaultxDoesnTKnowThat")}
            </p>
            <ErrorBox error={error} />
            {me ? (
              <>
                <p className="muted small">
                  {t("ui.newIdentity.youReSignedInAs")} <strong>{userLabel(me)}</strong>{t("ui.newIdentity.afterLinkingWith")} {who} {t("ui.newIdentity.youGetIntoThisAccount")}
                </p>
                <button className="btn btn-primary btn-wide" onClick={link} disabled={busy}>
                  {t("ui.newIdentity.linkTo")} {userLabel(me)}
                </button>
              </>
            ) : (
              <>
                <p className="muted small">
                  {t("ui.newIdentity.doYouAlreadyHaveA")}{" "}
                  {who} {t("ui.newIdentity.toIt")}
                </p>
                <a className="btn btn-primary btn-wide" href={`/login?lokaal=1&next=${encodeURIComponent(here)}`}>
                  {t("ui.newIdentity.linkToMyExistingAccount")}
                </a>
              </>
            )}
            {pending.can_create ? (
              <button className="btn btn-wide" onClick={create} disabled={busy}>
                {t("ui.newIdentity.createNewVaultxAccount")}
              </button>
            ) : (
              <p className="muted small">
                {t("ui.newIdentity.newAccountsThroughAuthentikAre")}
              </p>
            )}
            <button className="btn btn-ghost btn-wide" onClick={cancel} disabled={busy}>
              {t("ui.newIdentity.cancel")}
            </button>
          </>
        )}
      </div>
    </main>
  );
}
