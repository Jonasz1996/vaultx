// Kluis ontgrendelen met een passkey (backlog 264, plugin kluis-passkey), zoals "Log in with passkey" van
// Bitwarden. De passkey geeft met de uitbreiding PRF 32 geheime bytes; daarmee pakt de browser de user key
// in (vault/crypto.ts). VaultX bewaart enkel het ingepakte resultaat en ziet de PRF-uitvoer nooit.
//
// Koppelen: master password (en de tweede stap) -> opties -> passkey maken (met PRF) -> zo nodig nog een
// aanraking voor de PRF-uitvoer -> user key inpakken -> naar VaultX.
// Ontgrendelen: challenge (enkel met een VaultX-sessie) -> passkey met PRF -> de webkluis haalt tokens met
// grant_type=webauthn, Notities en de Configs-kluis vragen /unlock; daarna pakt de browser de sleutel uit.

import { api } from "../api/client";
import type { WebAuthnOptions } from "../api/types";
import { createWithPrf, getWithPrf, prfOfNewPasskey } from "../webauthnPrf";
import { deriveLogin, wrapUserKeyWithPrf, type UnlockParams } from "./crypto";

export const PASSKEY_UNLOCK_BASE = "/api/v1/me/vault/unlock-passkeys";

/** Tekst voor de fout als de passkey geen PRF geeft (de pagina's van de kluis zijn nog Nederlandstalig;
 * de vertaalde kaart bij de instellingen gebruikt vault.passkeyUnlock.noPrf). */
export const NO_PRF_TEXT =
  "Deze passkey kan je kluis niet ontgrendelen: hij of je browser ondersteunt de uitbreiding PRF niet. Een " +
  "YubiKey 5, Google Wachtwoordmanager (Android), de iCloud-sleutelhanger en Windows Hello (Windows 11) " +
  "kunnen het meestal wel.";

/** De passkey kent PRF niet (of de browser niet): dan kan hij de kluis niet ontgrendelen. */
export class NoPrfError extends Error {
  constructor() {
    super(NO_PRF_TEXT);
  }
}

interface Start {
  options: WebAuthnOptions;
  prf_salt: string;
  user_key: string;
}

/** Een passkey koppelen. `proof` geeft de tweede stap (code of sleutel) als die aan staat; hij loopt na
 * het afleiden van de sleutel en voor de passkey zelf. */
export async function addUnlockPasskey(input: {
  params: UnlockParams;
  masterPassword: string;
  name: string;
  proof: () => Promise<Record<string, unknown>>;
}): Promise<void> {
  const { masterKey, loginHash } = await deriveLogin(input.params, input.masterPassword);
  let prf: Uint8Array<ArrayBuffer> | null = null;
  try {
    const start = await api.post<Start>(`${PASSKEY_UNLOCK_BASE}/options`, {
      master_password_hash: loginHash,
      ...(await input.proof()),
    });
    const created = await createWithPrf(start.options, start.prf_salt);
    if (created.enabled === false) throw new NoPrfError();
    prf = created.prf;
    if (!prf) {
      const rp = start.options.rp as { id?: string } | undefined;
      prf = await prfOfNewPasskey(String(created.credential.rawId), start.prf_salt, rp?.id);
    }
    if (!prf) throw new NoPrfError();
    const wrapped = await wrapUserKeyWithPrf(masterKey, start.user_key, prf);
    await api.post(PASSKEY_UNLOCK_BASE, {
      name: input.name.trim(),
      credential: created.credential,
      wrapped_user_key: wrapped,
    });
  } finally {
    masterKey.fill(0);
    prf?.fill(0);
  }
}

/** Stap 1 van ontgrendelen: de challenge van VaultX en de passkey met PRF. De aanroeper wist `prf`. */
export async function askUnlockPasskey(): Promise<{ assertion: Record<string, unknown>; prf: Uint8Array<ArrayBuffer> }> {
  const { options } = await api.post<{ options: WebAuthnOptions }>(`${PASSKEY_UNLOCK_BASE}/challenge`);
  const { assertion, prf } = await getWithPrf(options);
  if (!prf) throw new NoPrfError();
  return { assertion, prf };
}
