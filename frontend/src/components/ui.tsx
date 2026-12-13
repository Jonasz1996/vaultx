import { t } from "../i18n";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { ApiError } from "../api/client";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </header>
  );
}

export function Card({
  title,
  actions,
  children,
  id,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  id?: string;
}) {
  return (
    <section className="card" id={id}>
      {(title || actions) && (
        <div className="card-head">
          {title && <h2>{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

type Tone = "neutral" | "good" | "warn" | "bad" | "info";

export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="stat">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof ApiError ? error.message : error instanceof Error ? error.message : String(error);
  return <div className="error-box" role="alert">{msg}</div>;
}

export function Loading() {
  return <div className="loading">{t("common.loading")}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Modal({
  title,
  open,
  onClose,
  onClosed,
  children,
  wide = false,
}: {
  title: string;
  open: boolean;
  onClose: () => void;
  /**
   * Meteen nadat VaultX de dialoog sloot (open werd false). De browser gaf de focus dan al terug aan
   * waar ze vóór het openen stond; wil je ze ergens anders, zet ze hier (niet met een setTimeout:
   * een toets vlak na Enter kan vóór die timer komen, backlog 209).
   */
  onClosed?: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  // De titel geeft de dialoog haar naam: een schermlezer zegt bij openen "Dagnotitie instellen,
  // dialoog" in plaats van enkel "dialoog", en tests vinden haar met getByRole("dialog", {name}).
  const titleId = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) {
      d.close();
      onClosed?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- enkel bij openen en sluiten; onClosed van die render
  }, [open]);
  return (
    <dialog
      ref={ref}
      className={wide ? "modal modal-wide" : "modal"}
      aria-labelledby={titleId}
      // Het close-event komt een taak later. Ging de dialoog intussen weer open (Ctrl+O vlak na
      // Enter in de snelkiezer), dan hoort het bij de vorige keer en mag het de nieuwe niet sluiten.
      onClose={() => {
        if (!ref.current?.open) onClose();
      }}
    >
      <div className="modal-head">
        <h2 id={titleId}>{title}</h2>
        <button className="btn-icon" onClick={onClose} aria-label={t("common.close")}>
          ×
        </button>
      </div>
      {open && children}
    </dialog>
  );
}

export function SourceBadge({ source }: { source: "manual" | "idp" }) {
  return source === "idp" ? (
    <Badge tone="info" title={t("common.managedByGroup")}>
      Authentik
    </Badge>
  ) : (
    <Badge>{t("common.manual")}</Badge>
  );
}
