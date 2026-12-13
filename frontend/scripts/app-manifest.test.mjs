// @vitest-environment node
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// Backlog 249 (plugin app-installeren): het manifest en zijn pictogrammen in public/ kloppen met wat
// Chrome vraagt om te installeren (naam, start_url, display, een pictogram van 192 en van 512 px) en
// het deeldoel bestaat als route in de webinterface.
const FRONTEND = join(fileURLToPath(new URL(".", import.meta.url)), "..");
const PUBLIC = join(FRONTEND, "public");
const manifest = JSON.parse(readFileSync(join(PUBLIC, "manifest.webmanifest"), "utf8"));

/** Breedte en hoogte uit de IHDR-kop van een PNG. */
function pngSize(file) {
  const data = readFileSync(join(PUBLIC, file));
  expect(data.subarray(1, 4).toString("latin1")).toBe("PNG");
  return `${data.readUInt32BE(16)}x${data.readUInt32BE(20)}`;
}

describe("installeren als app (backlog 249)", () => {
  it("heeft wat Chrome vraagt", () => {
    expect(manifest).toMatchObject({ id: "/", name: "VaultX", start_url: "/", scope: "/", display: "standalone" });
    expect(manifest.prefer_related_applications ?? false).toBe(false);
    const sizes = manifest.icons.filter((i) => (i.purpose ?? "any").includes("any")).map((i) => i.sizes);
    expect(sizes).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    expect(manifest.icons.some((i) => i.purpose === "maskable")).toBe(true);
  });

  it("elk pictogram bestaat en is zo groot als het manifest zegt", () => {
    for (const icon of manifest.icons) {
      expect(icon.type).toBe("image/png");
      expect(pngSize(icon.src.replace(/^\//, ""))).toBe(icon.sizes);
    }
    // iOS: apple-touch-icon (src/appManifest.ts).
    expect(readFileSync(join(FRONTEND, "src", "appManifest.ts"), "utf8")).toContain('"/app-180.png"');
    expect(pngSize("app-180.png")).toBe("180x180");
  });

  it("Delen > VaultX opent een route die bestaat, met GET (geen service worker nodig)", () => {
    expect(manifest.share_target).toEqual({
      action: "/links/delen",
      method: "GET",
      enctype: "application/x-www-form-urlencoded",
      params: { title: "title", text: "text", url: "url" },
    });
    expect(readFileSync(join(FRONTEND, "src", "App.tsx"), "utf8")).toContain('path: "links/delen"');
    expect(existsSync(join(PUBLIC, "sw.js"))).toBe(false);
  });
});
