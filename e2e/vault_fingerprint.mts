// Vingerafdrukzin (backlog 187) met exact de code van de webkluis (frontend/src/vault/crypto.ts), om
// te vergelijken met `bw get fingerprint me` van de echte Bitwarden-CLI. Leest JSON van stdin, print JSON:
//   other: {userId, publicKey}                                       -> {phrase}  (wat een beheerder ziet)
//   own:   {userId, params, password, encUserKey, encPrivateKey}     -> {phrase, publicKey}  (wat je zelf ziet)
//   node --experimental-strip-types e2e/vault_fingerprint.mts other|own < input.json
import { deriveLogin, fingerprintPhrase, openUserKey, ownPublicKey } from "../frontend/src/vault/crypto.ts";
import { EFF_WORDS } from "../frontend/src/vault/effWords.ts";

const mode = process.argv[2];
const input = JSON.parse(await new Response(process.stdin as unknown as ReadableStream).text());

if (mode === "other") {
  console.log(JSON.stringify({ phrase: await fingerprintPhrase(input.userId, input.publicKey, EFF_WORDS) }));
} else if (mode === "own") {
  const { masterKey } = await deriveLogin(input.params, input.password);
  const userKey = await openUserKey(masterKey, input.encUserKey);
  const publicKey = await ownPublicKey(input.encPrivateKey, userKey);
  console.log(JSON.stringify({ phrase: await fingerprintPhrase(input.userId, publicKey, EFF_WORDS), publicKey }));
} else {
  console.error("gebruik: vault_fingerprint.mts other|own < input.json");
  process.exit(2);
}
