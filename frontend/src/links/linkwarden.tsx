// Links > Linkwarden-extensie (backlog 262, plugin links-linkwarden): de officiële extensie van Linkwarden
// bewaart in VaultX. Hier staat wat je in de extensie invult en maak je de sleutel (vxl_...); die zie je
// één keer, VaultX bewaart enkel een hash.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { Badge, ErrorBox, Loading } from "../components/ui";
import { moveFocus } from "../focus";
import { useLocale, useT } from "../i18n";

const KEYS = "/api/v1/links/linkwarden/keys";
const DAYS = [30, 90, 180, 365];
const CHROME = "https://chromewebstore.google.com/detail/linkwarden/pnidmkljnhbjfffciajlcpeldoljnidn";
const FIREFOX = "https://addons.mozilla.org/firefox/addon/linkwarden/";

interface LinkwardenKey {
  id: string;
  name: string;
  prefix: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  warnings: string[];
}

interface LinkwardenKeyMade {
  key: LinkwardenKey;
  token: string;
}

/** Het adres voor de extensie: VaultX zelf, gevolgd door /api/linkwarden. */
export function extensionAddress(origin: string = window.location.origin): string {
  return `${origin.replace(/\/$/, "")}/api/linkwarden`;
}

async function copyText(text: string, field: HTMLInputElement | null): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Geen klembord (bv. http op het LAN): selecteren, dan kopieert Ctrl+C.
    field?.select();
    return false;
  }
}

export function LinkwardenKeys() {
  const t = useT();
  const lang = useLocale();
  const qc = useQueryClient();
  const keys = useQuery({ queryKey: ["links", "linkwarden-keys"], queryFn: () => api.get<LinkwardenKey[]>(KEYS) });
  const [name, setName] = useState(() => t("links.linkwarden.defaultName"));
  const [days, setDays] = useState(365);
  const [made, setMade] = useState<LinkwardenKeyMade | null>(null);
  const [copied, setCopied] = useState<"adres" | "sleutel" | "zelf" | null>(null);
  const address = extensionAddress();
  const addressField = useRef<HTMLInputElement>(null);
  const tokenField = useRef<HTMLInputElement>(null);
  const when = new Intl.DateTimeFormat(lang, { dateStyle: "medium" });
  const date = (value: string | null) => (value ? when.format(new Date(value)) : "—");
  const refresh = () => void qc.invalidateQueries({ queryKey: ["links", "linkwarden-keys"] });

  const create = useMutation({
    mutationFn: () => api.post<LinkwardenKeyMade>(KEYS, { name: name.trim(), expires_in_days: days }),
    onSuccess: (r) => {
      setMade(r);
      setCopied(null);
      refresh();
    },
  });
  const revoke = useMutation({
    mutationFn: (k: LinkwardenKey) => api.delete(`${KEYS}/${k.id}`),
    onSuccess: (_, k) => {
      if (made?.key.id === k.id) setMade(null);
      refresh();
    },
  });

  // Een nieuwe sleutel: meteen in het veld en geselecteerd, klaar om te kopiëren.
  useEffect(() => {
    if (made) moveFocus(tokenField.current, tokenField.current?.closest("dialog, section"));
  }, [made]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.reset();
    create.mutate();
  };

  return (
    <div className="stack">
      <p className="small">{t("links.linkwarden.intro")}</p>
      <ol className="small stack">
        <li>
          {t("links.linkwarden.step1")}{" "}
          <a href={CHROME} target="_blank" rel="noreferrer">
            Chrome / Edge
          </a>
          {" · "}
          <a href={FIREFOX} target="_blank" rel="noreferrer">
            Firefox
          </a>
        </li>
        <li>
          {t("links.linkwarden.step2")}
          <div className="share-url">
            <input
              ref={addressField}
              readOnly
              aria-label={t("links.linkwarden.address")}
              value={address}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button
              className="btn"
              type="button"
              onClick={() =>
                void copyText(address, addressField.current).then((ok) => setCopied(ok ? "adres" : "zelf"))
              }
            >
              {copied === "adres" ? t("common.copied") : t("common.copy")}
            </button>
          </div>
        </li>
        <li>{t("links.linkwarden.step3")}</li>
        <li>{t("links.linkwarden.step4")}</li>
      </ol>
      <p className="small">
        <Badge tone="warn">{t("links.linkwarden.app.badge")}</Badge> <strong>{t("links.linkwarden.app.title")}</strong>{" "}
        {t("links.linkwarden.app.text")}
      </p>

      <form className="row wrap" onSubmit={submit} aria-label={t("links.linkwarden.create")}>
        <input
          value={name}
          maxLength={100}
          required
          aria-label={t("links.linkwarden.name")}
          placeholder={t("links.linkwarden.name")}
          onChange={(e) => setName(e.target.value)}
        />
        <label className="row">
          <span className="small">{t("links.linkwarden.valid")}</span>
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {DAYS.map((d) => (
              <option key={d} value={d}>
                {t("links.linkwarden.days", { count: d })}
              </option>
            ))}
          </select>
        </label>
        <button className="btn btn-primary" disabled={create.isPending || !name.trim()}>
          {create.isPending ? t("common.busy") : t("links.linkwarden.create")}
        </button>
      </form>
      <ErrorBox error={create.error ?? revoke.error} />
      {made && (
        <div className="info-box stack">
          <strong>{t("links.linkwarden.made", { name: made.key.name })}</strong>
          <div className="share-url">
            <input
              ref={tokenField}
              readOnly
              aria-label={t("links.linkwarden.key")}
              value={made.token}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button
              className="btn"
              type="button"
              onClick={() =>
                void copyText(made.token, tokenField.current).then((ok) => setCopied(ok ? "sleutel" : "zelf"))
              }
            >
              {copied === "sleutel" ? t("common.copied") : t("common.copy")}
            </button>
          </div>
          <span className="small" role="status">
            {copied === "zelf" ? t("links.linkwarden.copySelf") : t("links.linkwarden.once")}
          </span>
        </div>
      )}

      <h3 className="small">{t("links.linkwarden.keys")}</h3>
      {keys.isLoading && <Loading />}
      <ErrorBox error={keys.error} />
      {keys.data?.length === 0 && <p className="small muted">{t("links.linkwarden.none")}</p>}
      {keys.data && keys.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("links.linkwarden.name")}</th>
                <th>{t("links.linkwarden.expires")}</th>
                <th>{t("links.linkwarden.lastUsed")}</th>
                <th>
                  <span className="sr-only">{t("links.linkwarden.revoke")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {keys.data.map((k) => (
                <tr key={k.id}>
                  <td>
                    {k.name}
                    <div className="small muted mono">{k.prefix}…</div>
                  </td>
                  <td>
                    {date(k.expires_at)}{" "}
                    {k.warnings.map((w) => (
                      <Badge key={w} tone="warn">
                        {w}
                      </Badge>
                    ))}
                  </td>
                  <td>{k.last_used_at ? date(k.last_used_at) : t("links.linkwarden.never")}</td>
                  <td>
                    <button
                      className="btn btn-ghost small"
                      disabled={revoke.isPending}
                      aria-label={t("links.linkwarden.revokeLabel", { name: k.name })}
                      onClick={() => revoke.mutate(k)}
                    >
                      {t("links.linkwarden.revoke")}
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
