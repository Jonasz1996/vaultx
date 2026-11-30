// Wiskunde (KaTeX) en code-kleuren (highlight.js) zijn samen het grootste deel van de notities.
// Ze laden pas als de pagina Notities opent, los van de rest, zodat de notities zelf meteen
// verschijnen. Tot ze er zijn, toont de renderer de broncode; daarna rendert de pagina opnieuw.

import { useEffect, useState } from "react";

type Katex = (typeof import("katex"))["default"];
type Highlight = (typeof import("./highlight"))["highlight"];

let katex: Katex | null = null;
let highlight: Highlight | null = null;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

export function loadedExtras(): { katex: Katex | null; highlight: Highlight | null } {
  return { katex, highlight };
}

export function loadExtras(): Promise<void> {
  loading ??= Promise.all([import("katex"), import("./highlight")]).then(([k, h]) => {
    katex = k.default;
    highlight = h.highlight;
    for (const f of listeners) f();
  });
  return loading;
}

/** True zodra KaTeX en highlight.js er zijn; laadt ze bij de eerste keer. */
export function useExtras(): boolean {
  const [ready, setReady] = useState(katex !== null);
  useEffect(() => {
    if (katex) return;
    const done = () => setReady(true);
    listeners.add(done);
    void loadExtras().catch(() => {
      /* offline of oude bestandsnaam na een update: broncode blijft staan */
    });
    return () => {
      listeners.delete(done);
    };
  }, []);
  return ready;
}
