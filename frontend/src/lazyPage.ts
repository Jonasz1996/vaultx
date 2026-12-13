import { type ComponentType, lazy } from "react";

const RELOAD_KEY = "vx-chunk-reload";

/** Een component die pas laadt als ze getoond wordt (een pagina, of een deel van het dashboard, backlog
 * 281). Na een update kan een open tabblad nog naar oude bestandsnamen vragen: dan één keer de pagina
 * herladen. */
export function page<K extends string>(load: () => Promise<Record<K, ComponentType<any>>>, name: K) {
  return lazy(() =>
    load().then(
      (m) => {
        try {
          sessionStorage.removeItem(RELOAD_KEY);
        } catch {
          /* geen opslag: niets te doen */
        }
        return { default: m[name] };
      },
      (err: unknown) => {
        let reloaded = false;
        try {
          reloaded = sessionStorage.getItem(RELOAD_KEY) === "1";
          if (!reloaded) sessionStorage.setItem(RELOAD_KEY, "1");
        } catch {
          reloaded = true;
        }
        if (!reloaded) window.location.reload();
        throw err;
      },
    ),
  );
}
