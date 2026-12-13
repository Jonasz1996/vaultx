// Ontgrendelde kluis in de browser. De user key leeft enkel in het geheugen van dit tabblad,
// als niet-exporteerbare WebCrypto-sleutel; herladen, vergrendelen of een tijd niets doen
// (standaard 15 minuten, per browser te kiezen: vault/lockTimeout.ts) gooit hem weg.

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, setKeyGeneration } from "../api/client";
import type { VaultStatus } from "../api/types";
import type { UserKey } from "../vault/crypto";
import { lockMinutes } from "../vault/lockTimeout";

interface VaultKeyState {
  key: UserKey | null;
  unlock: (status: VaultStatus, masterPassword: string) => Promise<void>;
  /** Ontgrendelen met een passkey (plugin kluis-passkey, backlog 264). */
  unlockWithPasskey: () => Promise<void>;
  lock: () => void;
}

const VaultKeyContext = createContext<VaultKeyState | null>(null);

// De crypto van de kluis laadt pas bij het ontgrendelen (backlog 281), niet in de eerste download.
const vaultCrypto = () => import("../vault/crypto");

export function VaultKeyProvider({ children }: { children: ReactNode }) {
  const [key, setKey] = useState<UserKey | null>(null);
  const lastActivity = useRef(Date.now());

  // Vergrendelen vergeet ook de sleutelgeneratie: zonder sleutel schrijft dit tabblad niets weg.
  const forget = useCallback(() => {
    setKey(null);
    setKeyGeneration(null);
  }, []);
  const lock = forget;

  const unlock = useCallback(async (status: VaultStatus, masterPassword: string) => {
    if (!status.kdf_salt || status.kdf === null || !status.kdf_iterations) throw new Error("Je kluis is nog niet actief");
    const { deriveLogin, openUserKey } = await vaultCrypto();
    const { masterKey, loginHash } = await deriveLogin(
      {
        salt: status.kdf_salt,
        kdf: status.kdf,
        iterations: status.kdf_iterations,
        memory: status.kdf_memory,
        parallelism: status.kdf_parallelism,
      },
      masterPassword,
    );
    try {
      const res = await api.post<{ user_key: string; key_generation?: number }>("/api/v1/me/vault/unlock", {
        master_password_hash: loginHash,
      });
      lastActivity.current = Date.now();
      const opened = await openUserKey(masterKey, res.user_key);
      setKeyGeneration(res.key_generation ?? null);
      setKey(opened);
    } finally {
      masterKey.fill(0);
    }
  }, []);

  const unlockWithPasskey = useCallback(async () => {
    // Pas laden als iemand het gebruikt: houdt de eerste download klein.
    const { askUnlockPasskey, PASSKEY_UNLOCK_BASE } = await import("../vault/passkeyUnlock");
    // Eerst laden, dan de passkey vragen: zo wist de finally hieronder de PRF-uitvoer altijd.
    const { openUserKeyWithPrf } = await vaultCrypto();
    const { assertion, prf } = await askUnlockPasskey();
    try {
      const res = await api.post<{ wrapped_user_key: string; key_generation?: number }>(
        `${PASSKEY_UNLOCK_BASE}/unlock`,
        { credential: assertion },
      );
      lastActivity.current = Date.now();
      const opened = await openUserKeyWithPrf(res.wrapped_user_key, prf);
      setKeyGeneration(res.key_generation ?? null);
      setKey(opened);
    } finally {
      prf.fill(0);
    }
  }, []);

  useEffect(() => {
    if (!key) return;
    const touch = () => (lastActivity.current = Date.now());
    const events = ["keydown", "pointerdown", "wheel"] as const;
    events.forEach((e) => window.addEventListener(e, touch, { passive: true }));
    const check = () => {
      if (Date.now() - lastActivity.current > lockMinutes() * 60_000) forget();
    };
    // Browsers vertragen timers in achtergrondtabs: bij terugkeren naar de tab meteen controleren.
    const onVisible = () => document.visibilityState === "visible" && check();
    document.addEventListener("visibilitychange", onVisible);
    const timer = window.setInterval(check, 15_000);
    return () => {
      events.forEach((e) => window.removeEventListener(e, touch));
      document.removeEventListener("visibilitychange", onVisible);
      window.clearInterval(timer);
    };
  }, [key, forget]);

  return <VaultKeyContext.Provider value={{ key, unlock, unlockWithPasskey, lock }}>{children}</VaultKeyContext.Provider>;
}

export function useVaultKey(): VaultKeyState {
  const ctx = useContext(VaultKeyContext);
  if (!ctx) throw new Error("VaultKeyProvider ontbreekt");
  return ctx;
}
