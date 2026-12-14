// security.txt (RFC 9116, security-bundel 13/12) op /.well-known/security.txt: waar je een
// kwetsbaarheid meldt (SECURITY.md: privé via GitHub). vite.config.ts schrijft het bij elke build
// opnieuw in dist, met Expires net geen jaar verder (de RFC raadt minder dan een jaar aan): wie
// bijwerkt, heeft altijd een geldige. Een eigen security.txt voor jouw installatie zet je in de
// proxy ervoor, op hetzelfde pad.

export const REPO = "https://github.com/jbogaert-labs/vaultx";

/** De inhoud van security.txt, met Expires 364 dagen na `now` (om middernacht UTC). */
export function securityTxt(now = new Date()) {
  const expires = new Date(now.getTime() + 364 * 86_400_000);
  expires.setUTCHours(0, 0, 0, 0);
  return [
    "# VaultX: meld een kwetsbaarheid privé, nooit in een publiek issue (SECURITY.md).",
    "# VaultX: report a vulnerability privately, never in a public issue (SECURITY.md).",
    `Contact: ${REPO}/security/advisories/new`,
    `Expires: ${expires.toISOString()}`,
    `Policy: ${REPO}/security/policy`,
    "Preferred-Languages: en, nl",
    "",
  ].join("\n");
}
