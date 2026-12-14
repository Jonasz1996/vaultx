/// <reference types="node" />
// Ingang van het commando vaultx-ssh-agent (gebouwd naar vaultx-ssh-agent.mjs, backlog 118); zie sshcli.ts.
import { main } from "./sshcli";
import { chooseLanguage, languageFromEnv } from "./texts";

chooseLanguage(languageFromEnv(process.env));
main(process.argv.slice(2)).then(
  (code) => process.exit(code),
  (err) => {
    process.stderr.write(`VaultX: ${String(err)}\n`);
    process.exit(1);
  },
);
