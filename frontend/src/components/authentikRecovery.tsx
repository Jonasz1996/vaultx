// Toegang > Herstellink voor een gebruiker (backlog 227): een eenmalige link van Authentik waarmee iemand
// een nieuw wachtwoord of een nieuwe tweede factor instelt (bv. gsm kwijt). Enkel voor
// instantiebeheerders. De link staat enkel in het geheugen van deze pagina: VaultX bewaart of logt hem nooit.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AuthentikRecovery, AuthentikRecoveryLink, AuthentikRecoveryUser } from "../api/types";
import { focusHeading, moveFocus } from "../focus";
import { formatDate, relative } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";
import { t } from "../i18n";

const RECOVERY = "/api/v1/authentik-recovery";

export function AuthentikRecoveryCard() {
  const status = useQuery({
    queryKey: ["authentik-recovery"],
    queryFn: () => api.get<AuthentikRecovery>(RECOVERY),
    staleTime: 60_000,
  });
  return (
    <Card id="herstellink" title={t("authentikUi.authentikRecovery.recoveryLinkForAUser")}>
      {status.isLoading && <Loading />}
      <ErrorBox error={status.error} />
      {status.data && !status.data.authentik && (
        <p className="small muted">{status.data.error ?? t("authentikUi.authentikRecovery.authentikIsNotReachable")}</p>
      )}
      {status.data?.authentik && !status.data.flow && (
        <div className="warn-box small">
          <p>{status.data.error}</p>
        </div>
      )}
      {status.data?.authentik && status.data.flow && <RecoveryBody />}
    </Card>
  );
}

function RecoveryBody() {
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  const [made, setMade] = useState<AuthentikRecoveryLink | null>(null);
  const [copied, setCopied] = useState<"ja" | "zelf" | null>(null);
  const field = useRef<HTMLInputElement>(null);
  // De knop "Herstellink maken" waarop je drukte: Verbergen zet de focus daar terug (backlog 230).
  const origin = useRef<HTMLElement | null>(null);
  const users = useQuery({
    queryKey: ["authentik-recovery", "users", term],
    queryFn: () => api.get<AuthentikRecoveryUser[]>(`${RECOVERY}/users`, { search: term }),
    enabled: term !== "",
    staleTime: 0,
  });
  const create = useMutation({
    mutationFn: (u: AuthentikRecoveryUser) => api.post<AuthentikRecoveryLink>(`${RECOVERY}/users/${u.pk}`),
    onMutate: () => setMade(null),
    onSuccess: (r) => {
      setMade(r);
      setCopied(null);
    },
  });

  // Een nieuwe link: meteen in het veld en geselecteerd, klaar om te kopiëren (backlog 230).
  useEffect(() => {
    if (made) moveFocus(field.current, origin.current?.closest("section.card"));
  }, [made]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.reset();
    setMade(null);
    setTerm(search.trim());
  };

  const copy = async () => {
    if (!made) return;
    try {
      await navigator.clipboard.writeText(made.link);
      setCopied("ja");
    } catch {
      // Geen klembord (bv. http op het LAN): de link selecteren, dan kopieert Ctrl+C hem.
      field.current?.select();
      setCopied("zelf");
    }
  };

  return (
    <>
      <p className="small">
        {t("authentikUi.authentikRecovery.someoneLostTheirPasswordOr")} <strong>{t("authentikUi.authentikRecovery.oneTimeLinkFromAuthentik")}</strong>{" "}
        {t("authentikUi.authentikRecovery.withWhichThatPersonSets")}
      </p>
      <form className="row wrap" onSubmit={submit} role="search" aria-label={t("authentikUi.authentikRecovery.searchUserInAuthentik")}>
        <input
          className="search"
          value={search}
          maxLength={100}
          placeholder={t("authentikUi.authentikRecovery.usernameNameOrEmailAddress")}
          aria-label={t("authentikUi.authentikRecovery.userInAuthentik")}
          onChange={(e) => setSearch(e.target.value)}
        />
        <button className="btn" disabled={!search.trim() || users.isFetching}>
          {users.isFetching ? t("authentikUi.authentikRecovery.searching") : t("authentikUi.authentikRecovery.search")}
        </button>
      </form>
      <ErrorBox error={users.error ?? create.error} />
      {made && (
        <div className="info-box stack">
          <strong>{t("authentikUi.authentikRecovery.recoveryLinkFor")} {made.username}</strong>
          <div className="share-url">
            <input
              ref={field}
              readOnly
              aria-label={t("authentikUi.authentikRecovery.recoveryLinkForUsername", { username: made.username })}
              value={made.link}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button className="btn" type="button" onClick={() => void copy()}>
              {copied === "ja" ? t("authentikUi.authentikRecovery.copied") : t("authentikUi.authentikRecovery.copy")}
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={(e) => {
                // Het veld en deze knop verdwijnen: terug naar de knop van die gebruiker, anders de kop.
                if (!moveFocus(origin.current, e.currentTarget)) focusHeading(e.currentTarget);
                setMade(null);
              }}
            >
              {t("authentikUi.authentikRecovery.hide")}
            </button>
          </div>
          <span className="small" role="status">
            {copied === "zelf"
              ? t("authentikUi.authentikRecovery.copyingDidnTWorkBy")
              : t("authentikUi.authentikRecovery.worksOnceHowLongIs", { username: made.username })}
          </span>
        </div>
      )}
      {term && users.isLoading && <Loading />}
      {term && users.data && users.data.length === 0 && <Empty>{t("authentikUi.authentikRecovery.noActiveUserFoundFor")}{term}".</Empty>}
      {users.data && users.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("authentikUi.authentikRecovery.user")}</th>
                <th>{t("authentikUi.authentikRecovery.lastSignedIn")}</th>
                <th>
                  <span className="sr-only">{t("authentikUi.authentikRecovery.recoveryLink")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.pk}>
                  <td>
                    {u.username} {u.is_superuser && <Badge tone="bad">{t("authentikUi.authentikRecovery.administrator")}</Badge>}
                    {(u.name || u.email) && (
                      <div className="small muted">{[u.name !== u.username && u.name, u.email].filter(Boolean).join(" · ")}</div>
                    )}
                  </td>
                  <td title={u.last_login ? formatDate(u.last_login) : undefined}>{relative(u.last_login)}</td>
                  <td>
                    <button
                      className="btn small"
                      disabled={create.isPending}
                      aria-label={t("authentikUi.authentikRecovery.createRecoveryLinkUsername", { username: u.username })}
                      onClick={(e) => {
                        origin.current = e.currentTarget;
                        create.mutate(u);
                      }}
                    >
                      {t("authentikUi.authentikRecovery.createRecoveryLink")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
