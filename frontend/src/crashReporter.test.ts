import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAX_PER_PAGE, describe as describeErr, foreign, reportCrash, resetCrashReporter, setCrashReporting } from "./crashReporter";

describe("crashrapporten uit de browser", () => {
  const fetchMock = vi.fn(() => Promise.resolve(new Response("{}")));
  beforeEach(() => {
    resetCrashReporter();
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockClear();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("sends nothing while the plugin is off", () => {
    reportCrash(new Error("x"));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sends each error once, at most a few per page, without query string", () => {
    setCrashReporting(true);
    history.replaceState(null, "", "/notes?n=geheim#x");
    const err = new TypeError("a is undefined");
    reportCrash(err);
    reportCrash(err);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/crash-reports/client");
    const body = JSON.parse(String(init.body));
    expect(body).toMatchObject({ kind: "TypeError", message: "a is undefined", path: "/notes" });
    for (let i = 0; i < 20; i++) reportCrash(new Error(`e${i}`));
    expect(fetchMock).toHaveBeenCalledTimes(MAX_PER_PAGE);
  });

  it("describes non-errors and skips errors from extensions", () => {
    expect(describeErr({ a: 1 }, "unhandledrejection")).toMatchObject({ kind: "unhandledrejection", message: '{"a":1}' });
    expect(foreign({ kind: "error", message: "x", stack: "at chrome-extension://abc/x.js:1", path: "/" })).toBe(true);
    expect(foreign({ kind: "error", message: "Script error.", stack: "", path: "/" })).toBe(true);
    expect(foreign({ kind: "error", message: "x", stack: "at /assets/app.js:1", path: "/" })).toBe(false);
  });
});
