import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { bulkDone } from "./bulk";
import { onReadingList, readingViewOf, watchEnd } from "./reading";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

/** Een IntersectionObserver die de test zelf laat melden of het einde in beeld is. */
class FakeObserver {
  static last: FakeObserver | null = null;
  disconnected = false;
  observed: Element[] = [];
  constructor(private readonly callback: IntersectionObserverCallback) {
    FakeObserver.last = this;
  }
  observe(target: Element) {
    this.observed.push(target);
  }
  disconnect() {
    this.disconnected = true;
  }
  unobserve() {}
  takeRecords() {
    return [];
  }
  report(isIntersecting: boolean) {
    if (this.disconnected) return;
    const entry = { isIntersecting } as IntersectionObserverEntry;
    this.callback([entry], this as unknown as IntersectionObserver);
  }
}

const Observer = FakeObserver as unknown as typeof IntersectionObserver;

describe("leeslijst (backlog 258)", () => {
  it("de weergaven in de zijbalk", () => {
    expect(readingViewOf("leeslijst")).toBe("later");
    expect(readingViewOf("gelezen")).toBe("read");
    expect(readingViewOf("")).toBeUndefined();
    expect(readingViewOf("pinned")).toBeUndefined();
  });

  it("op de leeslijst = op Later lezen gezet en nog niet gelezen", () => {
    const at = "2026-12-13T12:00:00Z";
    expect(onReadingList({ read_later_at: at, read_at: null })).toBe(true);
    expect(onReadingList({ read_later_at: at, read_at: at })).toBe(false);
    expect(onReadingList({ read_later_at: null, read_at: null })).toBe(false);
    expect(onReadingList({})).toBe(false);
  });

  it("gelezen als het einde in beeld komt nadat je scrolde, één keer", () => {
    const onEnd = vi.fn();
    const end = document.createElement("div");
    const stop = watchEnd(end, onEnd, Observer);
    const io = FakeObserver.last!;
    expect(io.observed).toEqual([end]);
    io.report(false); // de tekst is langer dan het scherm
    expect(onEnd).not.toHaveBeenCalled();
    io.report(true); // tot het einde gescrold
    io.report(true);
    expect(onEnd).toHaveBeenCalledTimes(1);
    expect(io.disconnected).toBe(true);
    stop();
  });

  it("past de tekst meteen op het scherm, dan is openen nog geen lezen", () => {
    const onEnd = vi.fn();
    const stop = watchEnd(document.createElement("div"), onEnd, Observer);
    const io = FakeObserver.last!;
    io.report(true);
    expect(onEnd).not.toHaveBeenCalled();
    io.report(false); // de tekst werd langer (bv. de markeringen) of je scrolde weg
    io.report(true);
    expect(onEnd).toHaveBeenCalledTimes(1);
    stop();
  });

  it("stoppen voor het einde: niets", () => {
    const onEnd = vi.fn();
    const stop = watchEnd(document.createElement("div"), onEnd, Observer);
    const io = FakeObserver.last!;
    io.report(false);
    stop();
    io.report(true);
    expect(onEnd).not.toHaveBeenCalled();
  });

  it("de melding na een bulkactie", () => {
    expect(bulkDone("later", 1)).toBe("1 link op de leeslijst gezet.");
    expect(bulkDone("read", 3)).toBe("3 links gelezen.");
    expect(bulkDone("read", 0)).toBe("Niets veranderd: de selectie stond al zo.");
  });
});
