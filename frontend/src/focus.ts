// Toetsenbordfocus na een actie (backlog 230).
//
// Een knop die tijdens zijn verzoek uitgeschakeld wordt (disabled={x.isPending}) verliest in Chromium de
// focus: die valt naar <body>. Wie met het toetsenbord of een schermlezer werkt, staat dan nergens meer
// en een tweede Enter doet niets. installFocusKeeper() zet de focus terug op zo'n knop zodra hij weer
// bruikbaar is, tenzij je intussen zelf ergens anders heen ging. Verdwijnt iets helemaal (een rij die je
// afmeldde, een link die je verbergt), dan kiest de component zelf waar de focus heen gaat, met
// moveFocus() of focusHeading().

/** Langer wachten we niet op een knop die weer bruikbaar wordt. */
const WAIT_MS = 60_000;

/** Waar focusHeading() de kop zoekt: de dichtste dialoog, kaart of pagina. */
const BOX = "dialog, section.card, [data-focus-box], main";

let parked: { el: HTMLElement; stop: () => void } | null = null;

/** De focus staat nergens: op <body> of op de pagina zelf. */
export function focusLost(doc: Document = document): boolean {
  const active = doc.activeElement;
  return active === null || active === doc.body || active === doc.documentElement;
}

function isDisabled(el: Element): boolean {
  return "disabled" in el && (el as HTMLButtonElement).disabled === true;
}

function release(): void {
  parked?.stop();
  parked = null;
}

/** Onthoud de knop tot hij weer bruikbaar is (dan focus terug) of tot er elders iets de focus krijgt. */
function park(el: HTMLElement): void {
  release();
  const doc = el.ownerDocument;
  const win = doc.defaultView ?? window;
  const watch = new win.MutationObserver(() => {
    if (isDisabled(el)) return;
    release();
    if (el.isConnected && focusLost(doc)) el.focus({ preventScroll: true });
  });
  watch.observe(el, { attributes: true, attributeFilter: ["disabled"] });
  const timer = win.setTimeout(release, WAIT_MS);
  parked = {
    el,
    stop: () => {
      watch.disconnect();
      win.clearTimeout(timer);
    },
  };
}

/** Eén keer bij het starten (main.tsx). Geeft een functie terug die het weer afzet (voor tests). */
export function installFocusKeeper(doc: Document = document): () => void {
  const win = doc.defaultView ?? window;
  const onOut = (e: FocusEvent) => {
    const el = e.target;
    // Naar een ander element (relatedTarget) is gewoon verder werken; dit is focus die wegvalt.
    if (e.relatedTarget || !(el instanceof win.HTMLElement)) return;
    // Na het event: dan staat activeElement waar de browser de focus liet.
    queueMicrotask(() => {
      if (el.isConnected && isDisabled(el) && focusLost(doc)) park(el);
    });
  };
  const onIn = () => release();
  doc.addEventListener("focusout", onOut, true);
  doc.addEventListener("focusin", onIn, true);
  return () => {
    doc.removeEventListener("focusout", onOut, true);
    doc.removeEventListener("focusin", onIn, true);
    release();
  };
}

/**
 * Zet de focus op `target`, maar enkel als ze kwijt is of nog in `from` staat (de knop of het blok waar de
 * actie begon): wie intussen elders verder werkt, laten we met rust. Geeft true als de focus er nu staat.
 */
export function moveFocus(target: HTMLElement | null | undefined, from?: Element | null): boolean {
  if (!target?.isConnected) return false;
  const doc = target.ownerDocument;
  const active = doc.activeElement;
  if (!focusLost(doc) && !(from && active && from.contains(active))) return false;
  target.focus();
  return doc.activeElement === target;
}

/**
 * De kop van de dialoog, kaart of pagina rond `from` krijgt de focus: voor als het element waarop je werkte
 * verdwijnt. Een kop zonder tabindex wordt even focusbaar (tabindex -1), tot de focus weer verder gaat.
 */
export function focusHeading(from: Element | null | undefined): boolean {
  const heading = from?.closest(BOX)?.querySelector<HTMLElement>("h1, h2, h3");
  if (!heading) return false;
  const added = !heading.hasAttribute("tabindex");
  if (added) heading.setAttribute("tabindex", "-1");
  const ok = moveFocus(heading, from);
  if (added) {
    if (ok) heading.addEventListener("blur", () => heading.removeAttribute("tabindex"), { once: true });
    else heading.removeAttribute("tabindex");
  }
  return ok;
}
