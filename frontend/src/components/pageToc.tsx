// Inhoud bovenaan een lange pagina (backlog 241): ankers naar de kaarten, en elke kaart een eigen adres
// (/toegang#sessies). Gewone links met enkel een #: de browser scrolt en zet de plaats voor Tab op de kaart.

import { useEffect, useRef } from "react";
import { useLocation } from "react-router";
import { t } from "../i18n";

export interface TocItem {
  id: string;
  label: string;
}

export function PageToc({ items, label = t("ui.pageToc.onThisPage") }: { items: TocItem[]; label?: string }) {
  if (items.length < 3) return null; // twee kaarten zie je zo ook
  return (
    <nav className="page-toc" aria-label={label}>
      <span className="muted">{label}:</span>
      <ul>
        {items.map((i) => (
          <li key={i.id}>
            <a href={`#${i.id}`}>{i.label}</a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Hoe lang de pagina wacht op de kaart uit het adres (die tekent pas als haar gegevens er zijn). */
const WAIT_MS = 10_000;

/**
 * Springt naar het anker in het adres (/toegang#sessies) zodra die kaart er is. De browser doet dat zelf
 * enkel als het element er al staat bij het laden, en kaarten verschijnen pas na hun gegevens of na
 * "wie ben ik". Eén keer per anker: daarna scrolt enkel de gebruiker.
 */
export function useHashScroll(): void {
  const { hash } = useLocation();
  const done = useRef("");
  useEffect(() => {
    if (!hash || hash.length < 2 || done.current === hash) return;
    let id: string;
    try {
      id = decodeURIComponent(hash.slice(1));
    } catch {
      return;
    }
    const jump = () => {
      const el = document.getElementById(id);
      if (!el) return false;
      done.current = hash;
      el.scrollIntoView({ block: "start" });
      return true;
    };
    if (jump()) return;
    let timer = 0;
    const observer = new MutationObserver(() => {
      if (jump()) stop();
    });
    const stop = () => {
      observer.disconnect();
      window.clearTimeout(timer);
    };
    timer = window.setTimeout(stop, WAIT_MS);
    observer.observe(document.body, { childList: true, subtree: true });
    return stop;
  }, [hash]);
}
