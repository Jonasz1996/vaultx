import { describe, expect, it } from "vitest";
import { isBusy, stateTone, targetOf } from "./aboutModel";

describe("aboutModel", () => {
  it("no target before checking", () => {
    expect(targetOf(undefined)).toBeNull();
    expect(targetOf({ status: "niet-gecontroleerd", repo: "o/r", running: "0.7.0" })).toBeNull();
  });

  it("busy while a request waits or the helper runs", () => {
    expect(isBusy(null, "v1.0.0")).toBe(true);
    expect(isBusy({ state: "bezig" } as never, null)).toBe(true);
    expect(isBusy({ state: "gelukt" } as never, null)).toBe(false);
  });

  it("tones", () => {
    expect(stateTone("gelukt")).toBe("good");
    expect(stateTone("teruggezet")).toBe("warn");
    expect(stateTone("mislukt")).toBe("bad");
  });
});
