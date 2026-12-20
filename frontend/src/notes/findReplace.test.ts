import { describe, expect, it } from "vitest";
import { findMatches, matchAt, replaceAll, replaceOne, type FindOptions } from "./findReplace";

const plain: FindOptions = { caseSensitive: false, regex: false, wholeWord: false };
const TEXT = "Proxmox op pve1. proxmox-backup op pve2.\nPROXMOX klaar? (ja)";

describe("zoeken en vervangen", () => {
  it("finds without case by default, with special characters literally", () => {
    expect(findMatches(TEXT, "proxmox", plain).matches).toEqual([[0, 7], [17, 24], [41, 48]]);
    expect(findMatches(TEXT, "proxmox", { ...plain, caseSensitive: true }).matches).toEqual([[17, 24]]);
    expect(findMatches(TEXT, "(ja)", plain).matches).toEqual([[56, 60]]);
    expect(findMatches(TEXT, "?", plain).matches).toHaveLength(1);
    expect(findMatches(TEXT, "", plain)).toEqual({ matches: [], error: null });
  });

  it("whole words skip parts of words", () => {
    expect(findMatches("pve pve1 pve", "pve", { ...plain, wholeWord: true }).matches).toEqual([[0, 3], [9, 12]]);
    expect(findMatches("café cafés", "café", { ...plain, wholeWord: true }).matches).toEqual([[0, 4]]);
  });

  it("regex: matches, groups in the replacement, and an error for an invalid pattern", () => {
    const re = { ...plain, regex: true };
    expect(findMatches(TEXT, "pve\\d", re).matches).toEqual([[11, 15], [35, 39]]);
    expect(replaceAll(TEXT, "pve(\\d)", "node-$1", re).text).toContain("op node-1. proxmox-backup op node-2.");
    expect(replaceAll("2026-12-19", "(?<j>\\d{4})-(\\d\\d)-(\\d\\d)", "$3/$2/$<j>", re).text).toBe("19/12/2026");
    expect(findMatches(TEXT, "(", re).error).toBeTruthy();
    expect(findMatches(TEXT, "(", re).matches).toEqual([]);
    // Lege treffers tellen niet.
    expect(findMatches("abc", "x*", re).matches).toEqual([]);
  });

  it("regex with context: ^ and lookbehind see the whole note when replacing one match", () => {
    const re = { ...plain, regex: true };
    const text = "- a\n- b\n- c";
    const m = findMatches(text, "^- ", re);
    // Zonder m-vlag is ^ enkel het begin van de notitie.
    expect(m.matches).toEqual([[0, 2]]);
    const lb = findMatches("x1 y1 x2", "(?<=x)\\d", re).matches;
    expect(lb).toEqual([[1, 2], [7, 8]]);
    expect(replaceOne("x1 y1 x2", lb[1], "(?<=x)(\\d)", "[$1]", re)).toEqual({ text: "x1 y1 x[2]", end: 10 });
  });

  it("replaces literally without regex, also $ signs", () => {
    expect(replaceAll("prijs: 5", "5", "$1", plain).text).toBe("prijs: $1");
    const { text, count } = replaceAll(TEXT, "proxmox", "PVE", plain);
    expect(count).toBe(3);
    expect(text).toBe("PVE op pve1. PVE-backup op pve2.\nPVE klaar? (ja)");
  });

  it("replaces one match and says where it ends", () => {
    const { matches } = findMatches(TEXT, "pve", plain);
    expect(replaceOne(TEXT, matches[1], "pve", "node", plain)).toEqual({ text: TEXT.replace("pve2", "node2"), end: 39 });
  });

  it("picks the match at or after the cursor, wrapping around", () => {
    const m: [number, number][] = [[2, 4], [10, 12]];
    expect(matchAt(m, 0)).toBe(0);
    expect(matchAt(m, 5)).toBe(1);
    expect(matchAt(m, 11)).toBe(0);
    expect(matchAt([], 3)).toBe(-1);
  });
});
