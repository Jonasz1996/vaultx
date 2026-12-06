// In de media-viewer geen KaTeX en highlight.js (te groot voor elke snapshot): de renderer toont
// dan de broncode van wiskunde en code, zoals de webinterface vóór die geladen zijn.
export function loadedExtras(): { katex: null; highlight: null } {
  return { katex: null, highlight: null };
}

export function loadExtras(): Promise<void> {
  return Promise.resolve();
}
