// Backlog 276: is de sleutelafleiding van je kluis zwakker dan de standaard van Bitwarden? Dezelfde
// grens als het kluisoverzicht voor beheerders (backend/app/services/vault_admin.py).

export const MIN_PBKDF2_ITERATIONS = 600_000;
export const MIN_ARGON2_MEMORY_MIB = 64;

export interface KdfSettings {
  kdf: number | null;
  kdf_iterations: number | null;
  kdf_memory: number | null;
}

/** "pbkdf2" of "argon2" als de kluis onder de standaard van Bitwarden zit, anders null (ook zonder kluis). */
export function weakKdf(s: KdfSettings): "pbkdf2" | "argon2" | null {
  if (s.kdf === null || !s.kdf_iterations) return null;
  if (s.kdf === 1) return (s.kdf_memory ?? 0) < MIN_ARGON2_MEMORY_MIB ? "argon2" : null;
  return s.kdf_iterations < MIN_PBKDF2_ITERATIONS ? "pbkdf2" : null;
}
