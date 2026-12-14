/// <reference types="node" />
// Ingang van het commando vaultx-notes (gebouwd naar vaultx-notes.mjs, backlog 115); zie cli.ts.
import { main } from "./cli";
import { chooseLanguage, languageFromEnv } from "./texts";

chooseLanguage(languageFromEnv(process.env));
main(process.argv.slice(2)).then(
  (code) => process.exit(code),
  (err) => {
    process.stderr.write(`VaultX: ${String(err)}\n`);
    process.exit(1);
  },
);
