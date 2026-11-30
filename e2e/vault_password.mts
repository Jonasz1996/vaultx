// Master password wijzigen met exact dezelfde code als de VaultX-webinterface
// (frontend/src/vault/crypto.ts). Leest JSON van stdin, print JSON:
//   export: {json, password}                                    -> {file} (noodkit)
//   derive: {params, password}                                   -> {loginHash, masterKey}
//   change: {masterKey, loginHash, encUserKey, salt, newPassword, next} -> payload voor /me/vault/password
//   node --experimental-strip-types e2e/vault_password.mts derive|change < input.json
import { changeMasterPassword, decryptExport, deriveLogin, encryptExport } from "../frontend/src/vault/crypto.ts";

const mode = process.argv[2];
const input = JSON.parse(await new Response(process.stdin as unknown as ReadableStream).text());
const b64 = (b: Uint8Array) => Buffer.from(b).toString("base64");
const unb64 = (s: string) => new Uint8Array(Buffer.from(s, "base64"));

if (mode === "derive") {
  const { masterKey, loginHash } = await deriveLogin(input.params, input.password);
  console.log(JSON.stringify({ loginHash, masterKey: b64(masterKey) }));
} else if (mode === "change") {
  const current = { masterKey: unb64(input.masterKey), loginHash: input.loginHash };
  console.log(
    JSON.stringify(await changeMasterPassword(current, input.encUserKey, input.salt, input.newPassword, input.next)),
  );
} else if (mode === "export") {
  // Noodkit: {json, password} -> het bestand "JSON, met wachtwoord beveiligd" (zoals de webkluis).
  const file = await encryptExport(input.json, input.password);
  if ((await decryptExport(file, input.password)) !== input.json) throw new Error("export gaat niet terug open");
  console.log(JSON.stringify({ file }));
} else {
  console.error("gebruik: vault_password.mts derive|change|export < input.json");
  process.exit(2);
}
