// Team of organisatie: iemand uitnodigen via Authentik (backlog 261, plugin uitnodigen). VaultX vraagt
// Authentik een eenmalige uitnodiging; wie de link opent, maakt zelf een Authentik-account en zit meteen in
// de groep van dit team (of van de organisatie). De link staat enkel in het geheugen van deze pagina:
// VaultX bewaart, logt of meldt hem nooit, en de lijst met open uitnodigingen toont hem nooit.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { focusHeading, moveFocus } from "../focus";
import { useLocale, useT } from "../i18n";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

interface OpenInvite {
  name: string;
  email: string;
  person: string;
  expires: string | null;
  expired: boolean;
  created_by: string;
}

interface InviteStatus {
  authentik: boolean;
  flow: boolean;
  flow_slug: string;
  group: string;
  group_exists: boolean;
  invites: OpenInvite[];
  days: number[];
  error: string | null;
}

interface InviteMade {
  name: string;
  group: string;
  expires: string;
  link: string;
}

export function InviteCard({ orgId, teamId }: { orgId: string; teamId?: string }) {
  const t = useT();
  const lang = useLocale();
  const base = `/api/v1/organizations/${orgId}/authentik-invites`;
  const key = ["authentik-invites", orgId, teamId ?? ""];
  const status = useQuery({
    queryKey: key,
    queryFn: () => api.get<InviteStatus>(base, teamId ? { team_id: teamId } : undefined),
  });
  const s = status.data;
  return (
    <Card id="uitnodigen" title={t("invites.title")}>
      {status.isLoading && <Loading />}
      <ErrorBox error={status.error} />
      {s?.error && (
        <div className="warn-box small stack">
          <p>{s.error}</p>
          {s.authentik && !s.flow && (
            <div className="row wrap">
              <a
                className="btn"
                href={`/api/v1/authentik-invites/blueprint?lang=${lang === "nl" ? "nl" : "en"}`}
                download
              >
                {t("invites.blueprint")}
              </a>
              <button className="btn btn-ghost" disabled={status.isFetching} onClick={() => void status.refetch()}>
                {status.isFetching ? t("common.busy") : t("invites.recheck")}
              </button>
            </div>
          )}
        </div>
      )}
      {s && !s.error && <InviteBody status={s} base={base} queryKey={key} teamId={teamId} />}
    </Card>
  );
}

function InviteBody({
  status,
  base,
  queryKey,
  teamId,
}: {
  status: InviteStatus;
  base: string;
  queryKey: string[];
  teamId?: string;
}) {
  const t = useT();
  const lang = useLocale();
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [days, setDays] = useState(7);
  const [made, setMade] = useState<InviteMade | null>(null);
  const [copied, setCopied] = useState<"ja" | "zelf" | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const origin = useRef<HTMLButtonElement>(null);
  const when = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" });
  const date = (value: string | null) => (value ? when.format(new Date(value)) : "—");
  const query = teamId ? `?team_id=${encodeURIComponent(teamId)}` : "";

  const create = useMutation({
    mutationFn: () => api.post<InviteMade>(base, { team_id: teamId ?? null, days, email, name }),
    onMutate: () => setMade(null),
    onSuccess: (r) => {
      setMade(r);
      setCopied(null);
      setEmail("");
      setName("");
      void qc.invalidateQueries({ queryKey });
    },
  });
  const revoke = useMutation({
    mutationFn: (invite: string) => api.delete(`${base}/${encodeURIComponent(invite)}${query}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey }),
  });

  // Een nieuwe link: meteen in het veld en geselecteerd, klaar om te kopiëren.
  useEffect(() => {
    if (made) moveFocus(field.current, origin.current?.closest("section.card"));
  }, [made]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.reset();
    create.mutate();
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
    <div className="form">
      <p className="small">
        {t("invites.intro", { group: status.group })}{" "}
        {status.group_exists ? (
          <Badge tone="good">{t("invites.groupExists")}</Badge>
        ) : (
          <Badge tone="warn">{t("invites.groupMissing")}</Badge>
        )}
      </p>
      {!status.group_exists && <p className="warn-box small">{t("invites.noGroup", { group: status.group })}</p>}
      {status.group_exists && (
        <form className="row wrap" onSubmit={submit} aria-label={t("invites.title")}>
          <input
            type="email"
            value={email}
            maxLength={254}
            placeholder={t("invites.email")}
            aria-label={t("invites.email")}
            onChange={(e) => setEmail(e.target.value)}
          />
          <input
            value={name}
            maxLength={200}
            placeholder={t("invites.name")}
            aria-label={t("invites.name")}
            onChange={(e) => setName(e.target.value)}
          />
          <label className="row">
            <span className="small">{t("invites.days")}</span>
            <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {status.days.map((d) => (
                <option key={d} value={d}>
                  {t("invites.dayCount", { count: d })}
                </option>
              ))}
            </select>
          </label>
          <button ref={origin} className="btn btn-primary" disabled={create.isPending}>
            {create.isPending ? t("common.busy") : t("invites.create")}
          </button>
        </form>
      )}
      <ErrorBox error={create.error ?? revoke.error} />
      {made && (
        <div className="info-box stack">
          <strong>{t("invites.made", { group: made.group })}</strong>
          <div className="share-url">
            <input
              ref={field}
              readOnly
              aria-label={t("invites.linkLabel")}
              value={made.link}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button className="btn" type="button" onClick={() => void copy()}>
              {copied === "ja" ? t("common.copied") : t("common.copy")}
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={(e) => {
                if (!moveFocus(origin.current, e.currentTarget)) focusHeading(e.currentTarget);
                setMade(null);
              }}
            >
              {t("invites.hide")}
            </button>
          </div>
          <span className="small" role="status">
            {copied === "zelf"
              ? t("invites.copySelf")
              : t("invites.once", { date: date(made.expires), group: made.group })}
          </span>
        </div>
      )}
      <h3 className="small">{t("invites.open")}</h3>
      {status.invites.length === 0 ? (
        <Empty>{t("invites.none")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("invites.who")}</th>
                <th>{t("invites.until")}</th>
                <th>{t("invites.by")}</th>
                <th>
                  <span className="sr-only">{t("invites.revoke")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {status.invites.map((i) => (
                <tr key={i.name}>
                  <td>
                    {[i.person, i.email].filter(Boolean).join(" · ") || t("invites.anyone")}
                    <div className="small muted mono">{i.name}</div>
                  </td>
                  <td>
                    {date(i.expires)} {i.expired && <Badge tone="warn">{t("invites.expired")}</Badge>}
                  </td>
                  <td>{i.created_by || "—"}</td>
                  <td>
                    <button
                      className="btn btn-ghost small"
                      disabled={revoke.isPending}
                      aria-label={t("invites.revokeLabel", { name: i.name })}
                      onClick={() => revoke.mutate(i.name)}
                    >
                      {t("invites.revoke")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
