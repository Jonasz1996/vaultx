import { useEffect } from "react";

// Installeren als app (backlog 249, plugin app-installeren). Het manifest (public/manifest.webmanifest)
// staat pas in de pagina na het inloggen en als de plugin aan staat: uit = de browser biedt VaultX niet
// als app aan. Geen service worker: VaultX bewaart niets offline en laadt na een update altijd de nieuwe
// code; installeren via het menu van de browser vraagt er geen (Chrome 108+ op Android, 112+ op de pc).
const HEAD_LINKS: [rel: string, href: string][] = [
  ["manifest", "/manifest.webmanifest"],
  // iOS (Zet op beginscherm) neemt dit pictogram; iOS kent geen Delen naar een web-app.
  ["apple-touch-icon", "/app-180.png"],
];

export function useAppManifest(on: boolean): void {
  useEffect(() => {
    if (!on) return;
    const added = HEAD_LINKS.map(([rel, href]) => {
      const link = document.createElement("link");
      link.rel = rel;
      link.href = href;
      document.head.append(link);
      return link;
    });
    return () => added.forEach((link) => link.remove());
  }, [on]);
}
