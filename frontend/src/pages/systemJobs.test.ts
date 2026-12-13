import { describe, expect, it } from "vitest";
import { translate } from "../i18n";
import { formatDuration, jobName, sortJobs, type Job, type JobState } from "./systemJobs";

const job = (key: string, state: JobState, stuck = false): Job => ({
  key,
  label: key,
  plugin: null,
  plugin_on: true,
  period_seconds: 60,
  state,
  runs: stuck
    ? [
        {
          node: "vaultx-2",
          active_node: true,
          started_at: "2026-12-13T10:00:00Z",
          finished_at: "2026-12-13T10:00:01Z",
          duration_ms: 1000,
          ok: true,
          error: null,
          runs: 5,
          failures: 0,
          last_ok_at: "2026-12-13T10:00:01Z",
          stuck: true,
        },
      ]
    : [],
});

describe("achtergrondtaken (backlog 279)", () => {
  it("wat aandacht vraagt eerst, wat uit staat laatst, verder in de vaste volgorde", () => {
    const jobs = [
      job("a", "off"),
      job("b", "ok"),
      job("c", "late"),
      job("d", "waiting"),
      job("e", "ok", true),
      job("f", "failing"),
      job("g", "ok"),
    ];
    expect(sortJobs(jobs).map((j) => j.key)).toEqual(["f", "c", "e", "b", "g", "d", "a"]);
  });

  it("duur in ms, seconden of minuten", () => {
    expect(formatDuration(840, "nl")).toBe("840 ms");
    expect(formatDuration(2400, "nl")).toBe("2,4 s");
    expect(formatDuration(2400, "en")).toBe("2.4 s");
    expect(formatDuration(185_000, "nl")).toBe("3 min 5 s");
  });

  it("de naam van de taak in de taal van de gebruiker, anders die van de server", () => {
    const tEn = (key: string) => translate("en", key);
    const tNl = (key: string) => translate("nl", key);
    expect(jobName({ key: "links-rss", label: "RSS-feeds ophalen" }, tEn)).toBe("Fetch RSS feeds");
    expect(jobName({ key: "links-rss", label: "RSS-feeds ophalen" }, tNl)).toBe("RSS-feeds ophalen");
    expect(jobName({ key: "nieuw", label: "Nieuwe taak" }, tEn)).toBe("Nieuwe taak");
  });
});
