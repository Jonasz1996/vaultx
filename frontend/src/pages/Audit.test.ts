import { describe, expect, it } from "vitest";
import { exportUrl } from "./Audit";

describe("exportUrl", () => {
  it("neemt de filters van de lijst over", () => {
    expect(exportUrl({ organization_id: "", instance_only: false, action: "", outcome: "" })).toBe(
      "/api/v1/audit/export.csv",
    );
    expect(exportUrl({ organization_id: "", instance_only: true, action: "auth.", outcome: "denied" })).toBe(
      "/api/v1/audit/export.csv?instance_only=true&action=auth.&outcome=denied",
    );
  });
});
