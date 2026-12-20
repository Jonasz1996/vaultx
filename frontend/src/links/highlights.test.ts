import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import {
  MARK_ATTR,
  anchorFor,
  applyHighlights,
  clearHighlights,
  countLabel,
  excerpt,
  firstMark,
  fullText,
  locate,
  textMap,
  type Placeable,
} from "./highlights";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const ARTICLE =
  "<h2>Containers beheren</h2>\n<p>Portainer is een <b>webinterface</b> voor Docker.</p>\n" +
  "<p>Elke nacht een back-up, elke week een controle.</p>";

let root: HTMLDivElement;

beforeEach(() => {
  document.body.innerHTML = "";
  root = document.createElement("div");
  root.innerHTML = ARTICLE;
  document.body.append(root);
});

/** Een selectie van `from` tot en met `to` (tekst in de kopie). */
function select(fromText: string, toText: string = fromText): Range {
  const map = textMap(root);
  const start = map.text.indexOf(fromText);
  const end = map.text.indexOf(toText, start) + toText.length;
  const at = (pos: number): [Text, number] => {
    for (let i = 0; i < map.nodes.length; i++) {
      const n = map.nodes[i];
      if (pos >= map.starts[i] && pos <= map.starts[i] + n.data.length) return [n, pos - map.starts[i]];
    }
    throw new Error("buiten de tekst");
  };
  const r = document.createRange();
  r.setStart(...at(start));
  r.setEnd(...at(end));
  return r;
}

function marks(): { id: string | null; text: string; cls: string }[] {
  return Array.from(root.querySelectorAll("mark")).map((m) => ({
    id: m.getAttribute(MARK_ATTR),
    text: m.textContent ?? "",
    cls: m.className,
  }));
}

function item(id: string, text: string, extra: Partial<Placeable> = {}): Placeable {
  const all = fullText(root);
  const start = all.indexOf(text);
  return {
    id,
    color: "geel",
    text,
    start,
    prefix: all.slice(Math.max(0, start - 32), start),
    suffix: all.slice(start + text.length, start + text.length + 32),
    ...extra,
  };
}

describe("anchorFor", () => {
  it("geeft de tekst, wat ervoor en erna staat en waar het begint", () => {
    const a = anchorFor(root, select("webinterface voor Docker"));
    const all = fullText(root);
    const at = all.indexOf("webinterface");
    expect(a).toEqual({
      text: "webinterface voor Docker",
      start: at,
      prefix: all.slice(at - 32, at),
      suffix: ".\n\nElke nacht een back-up, elke ", // 32 tekens, met het regeleinde na de alinea
    });
  });

  it("loopt over alinea's heen en laat witruimte aan de randen weg", () => {
    const r = select("beheren", "Portainer is");
    const a = anchorFor(root, r);
    // Een regeleinde tussen de kop en de alinea, plus de "\n" die er in de HTML al stond.
    expect(a?.text).toBe("beheren\n\nPortainer is");
    // Een selectie die op witruimte begint of eindigt (dubbelklik op het eind van een alinea).
    const all = fullText(root);
    const nl = all.lastIndexOf("\n", all.indexOf("Portainer"));
    const loose = document.createRange();
    loose.setStart(root.childNodes[1], 0); // de "\n" tussen h2 en p
    loose.setEnd(root.querySelector("b")!.firstChild!, 3);
    expect(anchorFor(root, loose)).toMatchObject({ text: "Portainer is een web", start: nl + 1 });
  });

  it("niets zonder tekst of buiten de kopie", () => {
    const r = document.createRange();
    r.setStart(root.querySelector("p")!.firstChild!, 2);
    expect(anchorFor(root, r)).toBeNull(); // ingeklapt
    const outside = document.createElement("p");
    outside.textContent = "elders";
    document.body.append(outside);
    const o = document.createRange();
    o.selectNodeContents(outside);
    expect(anchorFor(root, o)).toBeNull();
    const ws = document.createRange();
    ws.selectNode(root.childNodes[1]); // enkel "\n"
    expect(anchorFor(root, ws)).toBeNull();
  });

  it("een selectie die buiten de kopie doorloopt, telt enkel het stuk erin", () => {
    const after = document.createElement("p");
    after.textContent = "Markeringen (1)";
    document.body.append(after);
    const r = select("week een controle.");
    r.setEnd(after.firstChild!, 5);
    expect(anchorFor(root, r)?.text).toBe("week een controle.");
  });
});

describe("textMap", () => {
  it("een regeleinde tussen blokken zonder witruimte en na een <br>, niet in een alinea", () => {
    root.innerHTML = "<p>controles.</p><h2>Opzetten</h2><p>Eerst <code>restic init</code>,<br>dan cron.</p>";
    expect(fullText(root)).toBe("controles.\nOpzetten\nEerst restic init,\ndan cron.");
    const a = anchorFor(root, select("controles", "Opzetten"));
    expect(a?.text).toBe("controles.\nOpzetten");
    applyHighlights(root, [{ id: "x", color: "blauw", ...a! }]);
    expect(marks().map((m) => m.text)).toEqual(["controles.", "Opzetten"]);
    expect(fullText(root)).toBe("controles.\nOpzetten\nEerst restic init,\ndan cron."); // <mark> is inline
  });

  it("een grens tussen knopen telt vanaf de tekstknoop erna", () => {
    root.innerHTML = "<p>een</p><p>twee</p>";
    const r = document.createRange();
    r.setStart(root, 1); // vóór de tweede alinea
    r.setEnd(root, 2); // na de tweede alinea
    expect(anchorFor(root, r)).toMatchObject({ text: "twee", start: 4, prefix: "een\n", suffix: "" });
  });
});

describe("locate", () => {
  const all = "een back-up per nacht. Nog een back-up per week. Nog een back-up per maand.";
  it("op de bewaarde plek", () => {
    const start = all.indexOf("back-up per week");
    expect(locate(all, { text: "back-up per week", start, prefix: "Nog een ", suffix: ". Nog" })).toEqual([
      start,
      start + 16,
    ]);
  });

  it("de juiste van drie gelijke stukken, ook als de tekst ervoor veranderde", () => {
    const anchor = { text: "back-up", start: 30, prefix: "nacht. Nog een ", suffix: " per week" };
    const changed = `Inleiding erbij. ${all}`;
    const at = changed.indexOf("back-up per week");
    expect(locate(changed, anchor)).toEqual([at, at + 7]);
  });

  it("het dichtste stuk als niets eromheen nog klopt", () => {
    const anchor = { text: "back-up", start: 60, prefix: "zzz", suffix: "zzz" };
    const last = all.lastIndexOf("back-up");
    expect(locate(all, anchor)).toEqual([last, last + 7]);
  });

  it("null als de tekst weg is", () => {
    expect(locate(all, { text: "snapshot", start: 0, prefix: "", suffix: "" })).toBeNull();
    expect(locate(all, { text: "", start: 0, prefix: "", suffix: "" })).toBeNull();
  });
});

describe("applyHighlights", () => {
  it("zet een <mark> rond elke markering, met kleur, id en notitie", () => {
    const before = root.textContent;
    const found = applyHighlights(root, [
      item("a", "webinterface voor Docker", { color: "groen", note: "Nakijken" }),
      item("b", "Elke nacht"),
    ]);
    expect(found).toEqual(new Set(["a", "b"]));
    expect(marks()).toEqual([
      { id: "a", text: "webinterface", cls: "vx-hl vx-hl-groen" },
      { id: "a", text: " voor Docker", cls: "vx-hl vx-hl-groen" },
      { id: "b", text: "Elke nacht", cls: "vx-hl vx-hl-geel" },
    ]);
    expect(firstMark(root, "a")?.title).toBe("Nakijken");
    expect(root.textContent).toBe(before); // de tekst zelf blijft dezelfde
  });

  it("over twee alinea's: een <mark> per stuk, niet rond de witruimte ertussen", () => {
    applyHighlights(root, [item("x", "beheren\n\nPortainer")]);
    expect(marks().map((m) => m.text)).toEqual(["beheren", "Portainer"]);
    expect(root.querySelector("h2 mark")).not.toBeNull();
    expect(root.querySelector("p mark")).not.toBeNull();
  });

  it("twee markeringen in dezelfde tekstknoop en een die overlapt", () => {
    const found = applyHighlights(root, [
      item("b", "een back-up", { color: "blauw" }),
      item("a", "Elke nacht"),
      item("c", "back-up, elke week", { color: "roze" }),
      item("d", "back"), // valt helemaal binnen b: gevonden, maar niets apart
    ]);
    expect(found).toEqual(new Set(["a", "b", "c", "d"]));
    expect(marks()).toEqual([
      { id: "a", text: "Elke nacht", cls: "vx-hl vx-hl-geel" },
      { id: "b", text: "een back-up", cls: "vx-hl vx-hl-blauw" },
      { id: "c", text: ", elke week", cls: "vx-hl vx-hl-roze" },
    ]);
  });

  it("opnieuw toepassen geeft hetzelfde; wat er niet meer staat, is niet gevonden", () => {
    const list = [item("a", "webinterface"), item("b", "Elke nacht")];
    applyHighlights(root, list);
    const html = root.innerHTML;
    applyHighlights(root, list);
    expect(root.innerHTML).toBe(html);
    // De kopie werd vernieuwd: de tweede alinea staat er niet meer, de eerste schoof op.
    root.innerHTML = `<p>Nieuw: inleiding.</p>${ARTICLE.replace("Elke nacht", "Elke dag")}`;
    const found = applyHighlights(root, list);
    expect(found).toEqual(new Set(["a"]));
    expect(marks().map((m) => m.text)).toEqual(["webinterface"]);
  });

  it("een kleur die het niet kent, wordt geel; een <mark> uit de pagina blijft staan", () => {
    root.innerHTML = "<p>Een <mark>eigen</mark> stuk tekst.</p>";
    applyHighlights(root, [item("a", "stuk", { color: "paars" })]);
    expect(marks()).toEqual([
      { id: null, text: "eigen", cls: "" },
      { id: "a", text: "stuk", cls: "vx-hl vx-hl-geel" },
    ]);
    clearHighlights(root);
    expect(root.innerHTML).toBe("<p>Een <mark>eigen</mark> stuk tekst.</p>");
  });
});

describe("tekst tonen", () => {
  it("excerpt en countLabel", () => {
    expect(excerpt("  een\n\n  kort   stuk ")).toBe("een kort stuk");
    expect(excerpt("a".repeat(100), 10)).toBe(`${"a".repeat(9)}…`);
    expect(countLabel(1)).toBe("1 markering");
    expect(countLabel(3)).toBe("3 markeringen");
  });
});
