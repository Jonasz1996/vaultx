import { describe, expect, it } from "vitest";
import { isTyping, shortcutFor, step } from "./shortcuts";

describe("sneltoetsen", () => {
  it("kent de toetsen", () => {
    expect(shortcutFor({ key: "/" }, false)).toBe("search");
    expect(shortcutFor({ key: "n" }, false)).toBe("new");
    expect(shortcutFor({ key: "ArrowDown" }, false)).toBe("next");
    expect(shortcutFor({ key: "k" }, false)).toBe("prev");
    expect(shortcutFor({ key: "p" }, false)).toBe("copy-password");
    expect(shortcutFor({ key: "t" }, false)).toBe("copy-totp");
    expect(shortcutFor({ key: "x" }, false)).toBeNull();
  });
  it("laat typen en browsersneltoetsen met rust", () => {
    expect(shortcutFor({ key: "n" }, true)).toBeNull();
    expect(shortcutFor({ key: "t" }, true)).toBeNull();
    expect(shortcutFor({ key: "t", ctrlKey: true }, false)).toBeNull(); // nieuw tabblad
    expect(shortcutFor({ key: "Escape" }, true)).toBe("escape");
    expect(shortcutFor({ key: "p", ctrlKey: true }, false)).toBeNull();
    expect(shortcutFor({ key: "/", metaKey: true }, false)).toBeNull();
  });
  it("opent de snelkiezer met Ctrl+O of ⌘O, ook tijdens het typen", () => {
    expect(shortcutFor({ key: "o", ctrlKey: true }, false)).toBe("open");
    expect(shortcutFor({ key: "o", metaKey: true }, true)).toBe("open");
    expect(shortcutFor({ key: "O", ctrlKey: true }, true)).toBe("open");
    expect(shortcutFor({ key: "o" }, false)).toBeNull();
    expect(shortcutFor({ key: "O", ctrlKey: true, shiftKey: true }, false)).toBeNull();
    expect(shortcutFor({ key: "o", ctrlKey: true, altKey: true }, false)).toBeNull();
  });
  it("herkent invoervelden", () => {
    expect(isTyping({ tagName: "INPUT" } as unknown as EventTarget)).toBe(true);
    expect(isTyping({ tagName: "BUTTON" } as unknown as EventTarget)).toBe(false);
    expect(isTyping({ tagName: "DIV", isContentEditable: true } as unknown as EventTarget)).toBe(true);
    expect(isTyping(null)).toBe(false);
  });
  it("stapt door de lijst", () => {
    const ids = ["a", "b", "c"];
    expect(step(ids, null, 1)).toBe("a");
    expect(step(ids, null, -1)).toBe("c");
    expect(step(ids, "b", 1)).toBe("c");
    expect(step(ids, "c", 1)).toBe("c");
    expect(step(ids, "a", -1)).toBe("a");
    expect(step([], null, 1)).toBeNull();
  });
});
