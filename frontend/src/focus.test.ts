import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { focusHeading, focusLost, installFocusKeeper, moveFocus } from "./focus";

// Wat Chromium doet met een knop die uitgeschakeld wordt terwijl hij de focus heeft: blur en focusout
// zonder relatedTarget, en de focus staat op <body> (backlog 230). happy-dom laat een uitgeschakelde knop
// niet blurren, dus hier eerst blur en dan disabled, in dezelfde taak: de keeper kijkt pas erna.
function disableWhileFocused(button: HTMLButtonElement) {
  button.blur();
  button.disabled = true;
}

const tick = () => new Promise((r) => setTimeout(r, 0));

describe("focus na een actie (backlog 230)", () => {
  let stop: () => void;
  beforeEach(() => {
    document.body.innerHTML = `
      <main><h1>Links</h1>
        <section class="card"><div class="card-head"><h2>Sessies in Authentik</h2></div>
          <button id="actie">Afmelden</button><input id="elders" aria-label="Zoeken">
        </section>
      </main>`;
    stop = installFocusKeeper(document);
  });
  afterEach(() => stop());

  const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

  it("zet de focus terug op een knop die weer bruikbaar wordt", async () => {
    const button = $<HTMLButtonElement>("actie");
    button.focus();
    disableWhileFocused(button);
    await tick();
    expect(focusLost()).toBe(true);
    button.disabled = false;
    await tick();
    expect(document.activeElement).toBe(button);
  });

  it("laat de focus waar je intussen zelf heen ging", async () => {
    const button = $<HTMLButtonElement>("actie");
    button.focus();
    disableWhileFocused(button);
    await tick();
    $("elders").focus();
    button.disabled = false;
    await tick();
    expect(document.activeElement).toBe($("elders"));
  });

  it("doet niets bij focus die gewoon wegvalt (een klik naast de knop)", async () => {
    const button = $<HTMLButtonElement>("actie");
    button.focus();
    button.blur();
    await tick();
    button.disabled = true;
    button.disabled = false;
    await tick();
    expect(focusLost()).toBe(true);
  });

  it("moveFocus enkel als de focus kwijt is of nog bij de actie staat", () => {
    const button = $<HTMLButtonElement>("actie");
    const other = $<HTMLInputElement>("elders");
    expect(moveFocus(other, button)).toBe(true); // kwijt (body)
    expect(moveFocus(button, document.querySelector("h1"))).toBe(false); // je staat elders
    expect(document.activeElement).toBe(other);
    expect(moveFocus(button, other)).toBe(true); // nog bij de actie
    expect(document.activeElement).toBe(button);
    expect(moveFocus(null, button)).toBe(false);
  });

  it("focusHeading kiest de kop van de kaart en maakt hem even focusbaar", () => {
    const button = $<HTMLButtonElement>("actie");
    const heading = document.querySelector("h2") as HTMLElement;
    button.focus();
    expect(focusHeading(button)).toBe(true);
    expect(document.activeElement).toBe(heading);
    expect(heading.getAttribute("tabindex")).toBe("-1");
    $("elders").focus();
    expect(heading.hasAttribute("tabindex")).toBe(false); // weer gewoon tekst
  });

  it("focusHeading laat een kop die je niet focust zoals hij was", () => {
    $("elders").focus();
    expect(focusHeading(document.querySelector("h1"))).toBe(false);
    expect(document.querySelector("h1")?.hasAttribute("tabindex")).toBe(false);
    expect(document.activeElement).toBe($("elders"));
  });
});
