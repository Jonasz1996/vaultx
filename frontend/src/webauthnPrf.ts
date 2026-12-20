// Passkeys met de uitbreiding PRF (backlog 264, plugin kluis-passkey). Een passkey met PRF geeft voor dezelfde
// invoer altijd dezelfde 32 geheime bytes. Daarmee pakt de browser de sleutel van de kluis in. Die bytes gaan
// nooit naar VaultX: de antwoorden hieronder voor de server bevatten geen uitbreidingsresultaten (bij
// koppelen enkel of PRF aan staat). Apart van webauthn.ts, zodat het niet in de eerste download zit.

import { assertionJson, descriptors, explain, fromB64url, toB64url, type Json } from "./webauthn";
import { t } from "./i18n";

/** De PRF-uitvoer uit een antwoord van de browser, als kopie (de aanroeper wist ze na gebruik). */
function prfOutput(cred: PublicKeyCredential): Uint8Array<ArrayBuffer> | null {
  const first = cred.getClientExtensionResults().prf?.results?.first;
  if (!first) return null;
  const view = first instanceof ArrayBuffer ? new Uint8Array(first) : new Uint8Array(first.buffer, first.byteOffset, first.byteLength);
  return view.length ? Uint8Array.from(view) : null;
}

/** Passkey koppelen met PRF. `prf` is de uitvoer als de passkey ze meteen geeft (niet elke passkey doet
 * dat bij het koppelen); `enabled` is false als de passkey zegt dat hij PRF niet kent. */
export async function createWithPrf(
  options: Json,
  salt: string,
): Promise<{ credential: Json; prf: Uint8Array<ArrayBuffer> | null; enabled: boolean | null }> {
  const user = options.user as Json;
  const publicKey: PublicKeyCredentialCreationOptions = {
    ...(options as unknown as PublicKeyCredentialCreationOptions),
    challenge: fromB64url(options.challenge as string),
    user: { ...(user as unknown as PublicKeyCredentialUserEntity), id: fromB64url(user.id as string) },
    excludeCredentials: descriptors(options.excludeCredentials),
    extensions: { prf: { eval: { first: fromB64url(salt) } } },
  };
  let cred: PublicKeyCredential;
  try {
    cred = (await navigator.credentials.create({ publicKey })) as PublicKeyCredential;
  } catch (err) {
    throw explain(err);
  }
  const response = cred.response as AuthenticatorAttestationResponse;
  const enabled = cred.getClientExtensionResults().prf?.enabled;
  return {
    credential: {
      id: cred.id,
      rawId: toB64url(cred.rawId),
      type: cred.type,
      response: {
        clientDataJSON: toB64url(response.clientDataJSON),
        attestationObject: toB64url(response.attestationObject),
        transports: typeof response.getTransports === "function" ? response.getTransports() : [],
      },
      // Enkel of PRF aan staat, nooit de uitvoer.
      clientExtensionResults: typeof enabled === "boolean" ? { prf: { enabled } } : {},
    },
    prf: prfOutput(cred),
    enabled: typeof enabled === "boolean" ? enabled : null,
  };
}

/** De PRF-uitvoer van een net gekoppelde passkey, als hij ze bij het koppelen niet gaf. Een tweede
 * aanraking; de challenge is lokaal (dit antwoord gaat niet naar de server). */
export async function prfOfNewPasskey(credentialId: string, salt: string, rpId?: string): Promise<Uint8Array<ArrayBuffer> | null> {
  const publicKey: PublicKeyCredentialRequestOptions = {
    challenge: crypto.getRandomValues(new Uint8Array(32)),
    ...(rpId ? { rpId } : {}),
    allowCredentials: [{ type: "public-key", id: fromB64url(credentialId) }],
    userVerification: "required",
    timeout: 120_000,
    extensions: { prf: { eval: { first: fromB64url(salt) } } },
  };
  try {
    return prfOutput((await navigator.credentials.get({ publicKey })) as PublicKeyCredential);
  } catch (err) {
    throw explain(err);
  }
}

/** Ontgrendelen met een passkey: het antwoord voor de server (zonder PRF-uitvoer) en de PRF-uitvoer voor
 * de invoer die de server in `extensions.prf.eval.first` meegaf. */
export async function getWithPrf(options: Json): Promise<{ assertion: Json; prf: Uint8Array<ArrayBuffer> | null }> {
  const salt = (options.extensions as { prf?: { eval?: { first?: string } } } | undefined)?.prf?.eval?.first;
  if (!salt) throw new Error(t("ui.webauthnPrf.theServerDidnTAsk"));
  const publicKey: PublicKeyCredentialRequestOptions = {
    ...(options as unknown as PublicKeyCredentialRequestOptions),
    challenge: fromB64url(options.challenge as string),
    allowCredentials: descriptors(options.allowCredentials),
    extensions: { prf: { eval: { first: fromB64url(salt) } } },
  };
  let cred: PublicKeyCredential;
  try {
    cred = (await navigator.credentials.get({ publicKey })) as PublicKeyCredential;
  } catch (err) {
    throw explain(err);
  }
  return { assertion: assertionJson(cred), prf: prfOutput(cred) };
}
