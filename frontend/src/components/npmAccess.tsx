import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { DiscoveredHost, ProtectionAccessView } from "../api/types";
import { useT } from "../i18n";
import { AccessPicker } from "./npmProtection";
import { ErrorBox, Loading, Modal } from "./ui";

/**
 * Backlog 247: de toegang van een host die VaultX met Authentik beschermde, wijzigen zonder de bescherming
 * weg te halen. Het voorbeeld toont welke groepen erbij komen en weggaan; VaultX wijzigt enkel zijn eigen
 * groepsbindingen in Authentik, eerst de nieuwe en dan de oude, en zet alles terug als iets misloopt.
 */
export function AccessDialog({
  base,
  orgId,
  host,
  onClose,
  onDone,
}: {
  base: string;
  orgId: string;
  host: DiscoveredHost;
  onClose: () => void;
  onDone: () => void;
}) {
  const t = useT();
  const url = `${base}/hosts/${host.id}/protection/access`;
  // Leeg = de huidige toegang: het eerste voorbeeld leest die na (en toont of er iets te herstellen valt).
  const [access, setAccess] = useState<string | null>(null);
  const plan = useQuery({
    queryKey: ["npm-access", host.id, access],
    queryFn: () => api.get<ProtectionAccessView>(url, access ? { access } : undefined),
    placeholderData: keepPreviousData,
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const p = plan.data;
  const value = access ?? p?.access;
  const apply = useMutation({
    mutationFn: () => api.post<ProtectionAccessView>(url, { access: value }),
    onSettled: onDone,
  });
  const title = t("npm.access.title", { domain: host.domain_names[0] });
  const done = apply.data;

  if (done) {
    const ok = done.status === "applied" || done.status === "unchanged";
    return (
      <Modal title={title} open onClose={onClose}>
        <p className={ok ? "good-box" : "error-box"} role="status">
          {t(`npm.access.status.${done.status}`, { label: done.access_label, message: done.message ?? "" })}
        </p>
        <div className="form-actions">
          <button className="btn" onClick={onClose}>
            {t("npm.access.close")}
          </button>
        </div>
      </Modal>
    );
  }
  return (
    <Modal title={title} open onClose={onClose}>
      <div className="form">
        {p && <p className="muted">{t("npm.access.now", { label: p.previous_label })}</p>}
        {value && <AccessPicker orgId={orgId} value={value} onChange={setAccess} label={t("npm.access.pick")} />}
        {plan.isLoading || plan.isPlaceholderData ? (
          <Loading />
        ) : !p ? (
          <ErrorBox error={plan.error} />
        ) : (
          <>
            {p.checks.length > 0 && (
              <ul className="checks">
                {p.checks.map((c) => (
                  <li key={c.code} className={`check-${c.level}`} title={c.code}>
                    {c.message}
                  </li>
                ))}
              </ul>
            )}
            {p.steps.length > 0 && (
              <div>
                <strong>{t("npm.access.steps")}</strong>
                <ol className="steps">
                  {p.steps.map((s) => (
                    <li key={s}>{s}</li>
                  ))}
                </ol>
              </div>
            )}
          </>
        )}
        <ErrorBox error={apply.error} />
        <div className="form-actions">
          <button className="btn btn-ghost" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button
            className="btn btn-primary"
            disabled={!p?.can_apply || plan.isPlaceholderData || apply.isPending}
            onClick={() => apply.mutate()}
          >
            {apply.isPending ? t("common.busy") : t("npm.access.apply")}
          </button>
        </div>
      </div>
    </Modal>
  );
}
