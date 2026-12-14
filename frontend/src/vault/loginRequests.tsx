// Inloggen met apparaat (backlog 195, plugin inloggen-met-apparaat): een aanvraag van een ander toestel
// verschijnt bovenaan de webkluis met het soort toestel, het IP-adres, het tijdstip en de vingerafdrukzin.
// Dat is dezelfde zin als op het nieuwe toestel: Bitwarden rekent hem uit het e-mailadres (kleine letters)
// en de publieke sleutel van de aanvraag, met de berekening van fingerprintPhrase (crypto.ts).
// Bevestigen versleutelt de user key voor dat toestel. De webkluis houdt de ruwe sleutel niet bij en
// vraagt daarom het master password, zoals bij noodtoegang.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { ErrorBox, Modal } from "../components/ui";
import { formatDate } from "../format";
import { fingerprintPhrase } from "./crypto";
import { loadEffWords } from "./wordList";
import { Phrase } from "./fingerprint";
import { useWebVault } from "./webSession";
import { t, useT } from "../i18n";

/** Wat de webkluis gebruikt van een ``AuthRequestResponseModel``. */
export interface LoginRequest {
  id: string;
  publicKey: string;
  requestDeviceType: string;
  requestIpAddress: string | null;
  creationDate: string;
}

export const LOGIN_REQUESTS_KEY = ["webvault", "auth-requests"];
const LIFETIME_MS = 15 * 60_000;
const POLL_MS = 10_000;

/** Hoeveel minuten de aanvraag nog geldt (naar boven afgerond); 0 = verlopen. */
export function minutesLeft(created: string, now = Date.now()): number {
  const left = new Date(created).getTime() + LIFETIME_MS - now;
  return left > 0 ? Math.ceil(left / 60_000) : 0;
}

/** De aanvragen die nog gelden, nieuwste eerst. */
export function openRequests(list: LoginRequest[], now = Date.now()): LoginRequest[] {
  return list
    .filter((r) => minutesLeft(r.creationDate, now) > 0)
    .sort((a, b) => new Date(b.creationDate).getTime() - new Date(a.creationDate).getTime());
}

/** De vingerafdrukzin die het nieuwe toestel toont: e-mailadres in kleine letters + publieke sleutel. */
export async function requestPhrase(email: string, publicKey: string): Promise<string> {
  return fingerprintPhrase(email.trim().toLowerCase(), publicKey, await loadEffWords());
}

function useRequestPhrase(email: string | null, req: LoginRequest | null) {
  return useQuery({
    queryKey: ["webvault", "auth-request-phrase", req?.id, req?.publicKey],
    queryFn: () => requestPhrase(email ?? "", req?.publicKey ?? ""),
    enabled: !!email && !!req,
    staleTime: Infinity,
  });
}

function where(req: LoginRequest): string {
  return req.requestIpAddress ? t("sharing.where.ip", { requestIpAddress: req.requestIpAddress }) : t("sharing.where.ipUnknown");
}

export function LoginRequestsBanner() {
  const t = useT();
  const { request, email, deviceId } = useWebVault();
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState<LoginRequest | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const pending = useQuery({
    queryKey: LOGIN_REQUESTS_KEY,
    queryFn: () => request<{ data: LoginRequest[] }>("GET", "/api/auth-requests/pending"),
    refetchInterval: POLL_MS,
  });
  const deny = useMutation({
    mutationFn: (r: LoginRequest) =>
      request("PUT", `/api/auth-requests/${r.id}`, {
        key: null,
        masterPasswordHash: null,
        deviceIdentifier: deviceId,
        requestApproved: false,
      }),
    onMutate: () => setDone(null),
    onSuccess: (_data, r) => setDone(t("sharing.loginRequestsBanner.denied", { requestDeviceType: r.requestDeviceType })),
    onSettled: () => qc.invalidateQueries({ queryKey: LOGIN_REQUESTS_KEY }),
  });
  const list = openRequests(pending.data?.data ?? []);

  return (
    <>
      {list.length > 0 && (
        <section className="warn-box wv-pending wv-login-requests" aria-labelledby="wv-login-requests-title">
          <p id="wv-login-requests-title" className="wv-login-title">
            <strong>
              {list.length === 1 ? t("sharing.loginRequestsBanner.one") : t("sharing.loginRequestsBanner.many", { length: list.length })}
            </strong>
          </p>
          {list.map((r) => (
            <LoginRequestRow
              key={r.id}
              req={r}
              email={email}
              busy={deny.isPending}
              onConfirm={() => {
                setDone(null);
                setConfirming(r);
              }}
              onDeny={() => deny.mutate(r)}
            />
          ))}
          <ErrorBox error={deny.error} />
        </section>
      )}
      {done && (
        <p className="small wv-login-done" role="status">
          {done}
        </p>
      )}
      <ApproveDialog
        req={confirming}
        email={email}
        onClose={() => setConfirming(null)}
        onApproved={(r) => setDone(t("sharing.loginRequestsBanner.approved", { requestDeviceType: r.requestDeviceType }))}
      />
    </>
  );
}

function LoginRequestRow({
  req,
  email,
  busy,
  onConfirm,
  onDeny,
}: {
  req: LoginRequest;
  email: string | null;
  busy: boolean;
  onConfirm: () => void;
  onDeny: () => void;
}) {
  const t = useT();
  const phrase = useRequestPhrase(email, req);
  const label = `${req.requestDeviceType}, ${formatDate(req.creationDate)}`;
  return (
    <div className="row wrap wv-login-request">
      <span className="stack">
        <span>
          <strong>{req.requestDeviceType}</strong>{" "}{t("sharing.loginRequestRow.wants", { where: where(req), date: formatDate(req.creationDate), minutesLeft: minutesLeft(req.creationDate) })}
        </span>
        <span className="small">
          {t("sharing.loginRequestRow.phrase")}{" "}<Phrase value={phrase.data} />{t("sharing.loginRequestRow.confirmOnly")}
        </span>
      </span>
      <span className="row">
        <button className="btn btn-primary" disabled={busy || !phrase.data} onClick={onConfirm}>
          {t("sharing.loginRequestRow.confirm")}<span className="sr-only"> ({label})</span>
        </button>
        <button className="btn" disabled={busy} onClick={onDeny}>
          {t("sharing.loginRequestRow.refuse")}<span className="sr-only"> ({label})</span>
        </button>
      </span>
    </div>
  );
}

function ApproveDialog({
  req,
  email,
  onClose,
  onApproved,
}: {
  req: LoginRequest | null;
  email: string | null;
  onClose: () => void;
  onApproved: (r: LoginRequest) => void;
}) {
  const t = useT();
  const { request, deviceId, wrapUserKey } = useWebVault();
  const qc = useQueryClient();
  const [password, setPassword] = useState("");
  const phrase = useRequestPhrase(email, req);
  const approve = useMutation({
    mutationFn: async (r: LoginRequest) => {
      const key = await wrapUserKey(password, r.publicKey);
      await request("PUT", `/api/auth-requests/${r.id}`, {
        key,
        masterPasswordHash: null,
        deviceIdentifier: deviceId,
        requestApproved: true,
      });
      return r;
    },
    onSuccess: (r) => {
      onApproved(r);
      close();
    },
    onSettled: () => qc.invalidateQueries({ queryKey: LOGIN_REQUESTS_KEY }),
  });
  function close() {
    setPassword("");
    approve.reset();
    onClose();
  }
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (req && password) approve.mutate(req);
  };

  return (
    <Modal title={t("sharing.approveDialog.title")} open={req !== null} onClose={close}>
      {req && (
        <form className="stack" onSubmit={submit}>
          <p>
            <strong>{req.requestDeviceType}</strong>{" "}{t("sharing.approveDialog.receives", { where: where(req), date: formatDate(req.creationDate) })}
          </p>
          <p className="small">
            {t("sharing.approveDialog.phrase")}{" "}<Phrase value={phrase.data} />{t("sharing.approveDialog.otherWords")}
          </p>
          <label>
            {t("sharing.approveDialog.yourMaster")}
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <ErrorBox error={approve.error} />
          <div className="row">
            <button className="btn btn-primary" disabled={approve.isPending || !password}>
              {approve.isPending ? t("common.busy") : t("sharing.approveDialog.confirm")}
            </button>
            <button type="button" className="btn" onClick={close}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
