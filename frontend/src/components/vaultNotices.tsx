/** Backlog 44, 265: beveiligingsmeldingen bovenaan Mijn kluis (nieuw apparaat, mislukte pogingen, noodtoegang,
 * een passkey om te ontgrendelen). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { formatDate } from "../format";
import { ErrorBox } from "./ui";
import { useT } from "../i18n";

export interface VaultNotice {
  kind: "device" | "failed_logins" | "emergency" | "passkey";
  level: "info" | "warn" | "bad";
  at: string;
  title: string;
  detail: string;
}

const KEY = ["vault", "notices"];
const BOX = { info: "info-box", warn: "warn-box", bad: "error-box" } as const;

export function VaultNotices() {
  const t = useT();
  const qc = useQueryClient();
  const notices = useQuery({
    queryKey: KEY,
    queryFn: () =>
      api.get<{ since: string; notices: VaultNotice[] }>(
        "/api/v1/me/vault/notices",
      ),
  });
  const dismiss = useMutation({
    mutationFn: () => api.post("/api/v1/me/vault/notices/dismiss"),
    onSettled: () => qc.invalidateQueries({ queryKey: KEY }),
  });
  const list = notices.data?.notices ?? [];
  if (!list.length) return null;
  const worst = list.some((n) => n.level === "bad")
    ? "bad"
    : list.some((n) => n.level === "warn")
      ? "warn"
      : "info";
  return (
    <section
      className={`${BOX[worst]} vault-notices`}
      aria-labelledby="vault-notices-title"
    >
      <div className="row wrap" style={{ justifyContent: "space-between" }}>
        <h2 id="vault-notices-title" className="vault-notices-title">
          {t("myvault.vaultNotices.title")}
        </h2>
        <button
          className="btn"
          disabled={dismiss.isPending}
          onClick={() => dismiss.mutate()}
        >
          {t("myvault.vaultNotices.seen")}
        </button>
      </div>
      <ul className="plain-list">
        {list.map((n, i) => (
          <li key={`${n.kind}-${n.at}-${i}`}>
            <strong>{n.title}</strong>{" "}
            <span className="small">({formatDate(n.at)})</span>
            {n.detail && <div className="small">{n.detail}</div>}
          </li>
        ))}
      </ul>
      <ErrorBox error={dismiss.error} />
    </section>
  );
}
