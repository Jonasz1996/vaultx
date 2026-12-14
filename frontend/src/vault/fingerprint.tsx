// Vingerafdrukzin in de webkluis (backlog 187): vijf woorden om te vergelijken voor je de sleutel van een
// gedeelde kluis of je noodtoegang voor iemand versleutelt. Dezelfde zin als in de Bitwarden-apps
// (Accountbeveiliging > Vingerafdrukzin); de berekening staat in crypto.ts (fingerprintPhrase).
import { useQuery } from "@tanstack/react-query";
import { ErrorBox } from "../components/ui";
import { fingerprintPhrase, ownPublicKey, type UserKey } from "./crypto";
import { loadEffWords } from "./wordList";
import { useT } from "../i18n";

export interface KeyHolder {
  user_id: string;
  public_key: string;
}

export const phraseKey = (p: KeyHolder) => `${p.user_id}:${p.public_key}`;

/**
 * De zinnen van anderen, uit precies de publieke sleutels die je daarna gebruikt. Wie de lijst toont,
 * versleutelt ook voor dezelfde objecten: een nieuwere lijst van de server telt pas na opnieuw openen.
 */
export function usePhrases(people: KeyHolder[]) {
  return useQuery({
    queryKey: ["webvault", "fingerprint", "others", people.map(phraseKey)],
    queryFn: async () => {
      const out: Record<string, string> = {};
      const words = await loadEffWords();
      for (const p of people) out[phraseKey(p)] = await fingerprintPhrase(p.user_id, p.public_key, words);
      return out;
    },
    staleTime: Infinity,
    gcTime: 0,
  });
}

/** Je eigen zin, uit je eigen private key: niet uit de kopie van je publieke sleutel op de server. */
export function useOwnPhrase(userId: string | null | undefined, privateKey: string | null, userKey: UserKey) {
  return useQuery({
    queryKey: ["webvault", "fingerprint", "own", userId, privateKey],
    enabled: !!userId && !!privateKey,
    queryFn: async () =>
      fingerprintPhrase(userId!, await ownPublicKey(privateKey!, userKey), await loadEffWords()),
    staleTime: Infinity,
  });
}

/** De vijf woorden; "…" zolang ze nog berekend worden. */
export function Phrase({ value }: { value: string | undefined }) {
  return <code className="wv-phrase">{value ?? "…"}</code>;
}

/** Waar iemand de eigen zin vindt; past na "… met wat X zelf ziet: ". */
export function WhereOwnPhrase({ inVaultX }: { inVaultX: string }) {
  const t = useT();
  return (
    <>
      {t("sharing.whereOwnPhrase.inBitwarden")}{" "}<em>{t("sharing.whereOwnPhrase.accountSecurity")}</em> &gt; <em>{t("sharing.whereOwnPhrase.fingerprintPhrase")}</em>{t("sharing.whereOwnPhrase.orInVaultX")}{" "}<em>{inVaultX}</em>
    </>
  );
}

/** Je eigen zin, voor wie je zo meteen bevestigt: `hint` zegt wie dezelfde woorden ziet. */
export function OwnPhrase({
  meId,
  userKey,
  privateKey,
  hint,
}: {
  meId: string | null;
  userKey: UserKey;
  privateKey: string | null;
  hint: string;
}) {
  const t = useT();
  const own = useOwnPhrase(meId, privateKey, userKey);
  if (!meId || !privateKey) return null;
  return (
    <div className="small stack wv-own-phrase">
      <span>
        {t("sharing.ownPhrase.yours")}{" "}<Phrase value={own.data} />
      </span>
      <span className="muted">{hint}</span>
      <ErrorBox error={own.error} />
    </div>
  );
}
