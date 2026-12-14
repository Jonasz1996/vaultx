// Laat Node (--experimental-strip-types of --experimental-transform-types) TypeScript-imports zonder extensie
// vinden, zoals Vite dat doet: "./crypto" wordt "./crypto.ts". Enkel voor de e2e-helpers die code van de
// webkluis in Node draaien (backlog 217: e2e/vault_rotate.mts gebruikt frontend/src/vault/keyRotation.ts zoals
// het is; vault/crypto.ts importeert ../i18n/core voor zijn meldingen). Elke node-aanroep van zo'n helper:
//   node --experimental-transform-types --import ./e2e/ts_resolve.mjs e2e/vault_rotate.mts
import { register } from "node:module";

const hooks = `
export async function resolve(specifier, context, next) {
  try {
    return await next(specifier, context);
  } catch (err) {
    const relative = specifier.startsWith("./") || specifier.startsWith("../");
    if (err?.code !== "ERR_MODULE_NOT_FOUND" || !relative || /\\.[cm]?[jt]sx?$/.test(specifier)) throw err;
    return next(specifier + ".ts", context);
  }
}
`;
register(`data:text/javascript,${encodeURIComponent(hooks)}`);
