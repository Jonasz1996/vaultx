import { strFromU8, strToU8, unzipSync, zipSync } from "fflate";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import {
  buildTree,
  cleanPath,
  diffHunks,
  fileSwitcherItems,
  fillTemplate,
  fromTemplatePath,
  indentUnit,
  isJinja,
  isTemplate,
  languageOf,
  lineCount,
  lineDiff,
  movePath,
  parseConfigDoc,
  PathError,
  search,
  sizeLabel,
  templateFields,
  textOf,
  uniquePath,
  type ConfigFile,
} from "./model";
import { batches } from "./store";
import { exportable, exportZip, planImport, readZip } from "./transfer";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const file = (path: string, body = "", extra: Partial<ConfigFile> = {}): ConfigFile => ({
  v: 1,
  id: path,
  kind: "file",
  path,
  lang: "",
  body,
  revision: 1,
  created_at: "2026-12-08T10:00:00Z",
  updated_at: "2026-12-08T10:00:00Z",
  deleted_at: null,
  ...extra,
});

const ids = () => {
  let n = 0;
  return () => `id-${++n}`;
};

describe("paden", () => {
  it("maakt een pad netjes", () => {
    expect(cleanPath(" /nginx\\sites//./vaultx.conf ")).toBe("nginx/sites/vaultx.conf");
    expect(() => cleanPath("a/../b")).toThrow(PathError);
    expect(() => cleanPath("  / ")).toThrow(PathError);
    expect(() => cleanPath("a\u0007b")).toThrow(PathError);
    expect(() => cleanPath("x".repeat(513))).toThrow(PathError);
  });

  it("verplaatst enkel wat in de map zit", () => {
    expect(movePath("nginx/a.conf", "nginx", "proxy/nginx")).toBe("proxy/nginx/a.conf");
    expect(movePath("nginx", "nginx", "web")).toBe("web");
    expect(movePath("nginx-oud/a.conf", "nginx", "web")).toBe("nginx-oud/a.conf");
  });

  it("zoekt een vrije naam", () => {
    const taken = new Set(["a.conf", "a (2).conf", "map/run.sh"]);
    expect(uniquePath(taken, "a.conf")).toBe("a (3).conf");
    expect(uniquePath(taken, "map/run.sh")).toBe("map/run (2).sh");
    expect(uniquePath(taken, "map/.env")).toBe("map/.env");
    expect(uniquePath(new Set(["Makefile"]), "Makefile")).toBe("Makefile (2)");
  });
});

describe("talen", () => {
  it("raadt de taal uit naam, map en eerste regel", () => {
    expect(languageOf("nginx/sites/vaultx.conf", "")).toBe("nginx");
    expect(languageOf("proxy/site.conf", "server {\n  listen 80;\n}")).toBe("nginx");
    expect(languageOf("etc/sysctl.conf", "net.ipv4.ip_forward = 1")).toBe("ini");
    expect(languageOf("docker/compose.yml", "")).toBe("yaml");
    expect(languageOf("docker/Dockerfile", "")).toBe("dockerfile");
    expect(languageOf("app/.env.production", "")).toBe("ini");
    expect(languageOf("systemd/vaultx.service", "")).toBe("ini");
    expect(languageOf("scripts/backup", "#!/usr/bin/env bash\necho")).toBe("bash");
    expect(languageOf("scripts/sync", "#!/usr/bin/python3\nprint()")).toBe("python");
    expect(languageOf("notities.txt", "")).toBe("");
    expect(languageOf("a.yml", "", "json")).toBe("json");
    expect(languageOf("a.yml", "", "plaintext")).toBe("");
  });
});

describe("tellen en inspringen", () => {
  it("telt regels en grootte", () => {
    expect(lineCount("")).toBe(1);
    expect(lineCount("a\nb\n")).toBe(3);
    expect(sizeLabel(900)).toBe("900 B");
    expect(sizeLabel(1536)).toBe("1,5 KiB");
    expect(sizeLabel(3 * 1024 * 1024)).toBe("3,0 MiB");
  });

  it("springt in zoals het bestand", () => {
    expect(indentUnit("a:\n    b: 1\n      c: 2")).toBe("    ");
    expect(indentUnit("server {\n\tlisten 80;\n}")).toBe("\t");
    expect(indentUnit("geen inspringing")).toBe("  ");
  });
});

describe("boom en zoeken", () => {
  const files = [
    file("nginx/sites/vaultx.conf", "server {\n  server_name vaultx.example;\n}"),
    file("nginx/nginx.conf", "worker_processes auto;"),
    file("scripts/backup.sh", "#!/bin/sh\npg_dump vaultx > /backup/vaultx.sql"),
    file("leeg", "", { kind: "folder", id: "map-leeg" }),
    file("oud.txt", "vaultx", { deleted_at: "2026-12-08T11:00:00Z" }),
  ];

  it("bouwt mappen uit paden en lege mappen", () => {
    const tree = buildTree(files);
    expect(tree.folders.map((f) => f.name)).toEqual(["leeg", "nginx", "scripts"]);
    expect(tree.folders[0].id).toBe("map-leeg");
    expect(tree.folders[1].folders[0].files.map((f) => f.path)).toEqual(["nginx/sites/vaultx.conf"]);
    expect(tree.files).toEqual([]);
  });

  it("zoekt in namen en inhoud, niet in de prullenbak", () => {
    const hits = search(files, "VAULTX");
    expect(hits.map((h) => h.file.path)).toEqual(["nginx/sites/vaultx.conf", "scripts/backup.sh"]);
    expect(hits[0].inPath).toBe(true);
    expect(hits[1].lines).toEqual([{ line: 2, text: "pg_dump vaultx > /backup/vaultx.sql" }]);
    expect(search(files, "  ")).toEqual([]);
  });
});

describe("vergelijken", () => {
  it("toont toegevoegde en verwijderde regels", () => {
    const diff = lineDiff("a\nb\nc\nd", "a\nB\nc\nd\ne")!;
    expect(diff.map((l) => `${l.kind}:${l.text}`)).toEqual(["same:a", "del:b", "add:B", "same:c", "same:d", "add:e"]);
    expect(diff.find((l) => l.text === "e")).toMatchObject({ new: 5 });
  });

  it("telt een leeg bestand als nul regels", () => {
    expect(lineDiff("", "a\n\nb")!.map((l) => l.kind)).toEqual(["add", "add", "add"]);
    expect(lineDiff("a", "")!.map((l) => `${l.kind}:${l.old}`)).toEqual(["del:1"]);
    expect(lineDiff("", "")).toEqual([]);
  });

  it("vat lange ongewijzigde stukken samen", () => {
    const before = Array.from({ length: 30 }, (_, i) => `regel ${i}`).join("\n");
    const after = before.replace("regel 15", "REGEL 15");
    const hunks = diffHunks(lineDiff(before, after)!, 2);
    expect(hunks[0]).toEqual({ kind: "gap", count: 13 });
    expect(hunks.filter((h) => h.kind !== "gap")).toHaveLength(6);
    expect(hunks.at(-1)).toEqual({ kind: "gap", count: 12 });
  });

  it("weigert wat te groot is voor de browser", () => {
    const big = (p: string) => Array.from({ length: 2500 }, (_, i) => `${p}${i}`).join("\n");
    expect(lineDiff(big("a"), big("b"))).toBeNull();
  });
});

describe("importeren en exporteren", () => {
  it("herkent tekst", () => {
    expect(textOf(strToU8("héllo"))).toBe("héllo");
    expect(textOf(new Uint8Array([0xef, 0xbb, 0xbf, 0x61]))).toBe("a");
    expect(textOf(new Uint8Array([0x89, 0x50, 0x00, 0x01]))).toBeNull();
    expect(textOf(new Uint8Array([0xff, 0xfe, 0xfd]))).toBeNull();
  });

  it("plant nieuw, bijwerken, gelijk en overslaan", () => {
    const existing = [file("etc/nginx/a.conf", "oud"), file("etc/nginx/b.conf", "zelfde"), file("etc/nginx/c.conf", "weg", { deleted_at: "x" })];
    const plan = planImport(
      [
        { path: "nginx/a.conf", size: 5, bytes: strToU8("nieuw") },
        { path: "nginx/b.conf", size: 6, bytes: strToU8("zelfde") },
        { path: "nginx/c.conf", size: 4, bytes: strToU8("weer") },
        { path: "nginx/logo.png", size: 4, bytes: new Uint8Array([0x89, 0, 1, 2]) },
        { path: "nginx/groot.log", size: 600 * 1024, bytes: null },
        { path: "nginx/.git/config", size: 3, bytes: strToU8("git") },
        { path: "nginx/../x", size: 1, bytes: strToU8("x") },
        { path: "nginx/a.conf", size: 5, bytes: strToU8("dubbel") },
      ],
      existing,
      "etc",
      ids(),
    );
    expect(plan.create.map((d) => [d.id, d.path, d.body])).toEqual([["id-1", "etc/nginx/c.conf", "weer"]]);
    expect(plan.update.map((u) => [u.file.path, u.body])).toEqual([["etc/nginx/a.conf", "nieuw"]]);
    expect(plan.same).toBe(1);
    expect(plan.ignored).toBe(1);
    expect(plan.skipped.map((s) => s.reason)).toEqual([
      "geen tekstbestand",
      "groter dan 512 KiB",
      "Een pad mag geen .. bevatten",
      "staat twee keer in de import",
    ]);
  });

  it("pakt een zip uit zonder mappen en te grote bestanden", () => {
    const zip = zipSync({
      "configs/": new Uint8Array(0),
      "configs/a.yml": strToU8("a: 1"),
      "configs/groot.txt": new Uint8Array(600 * 1024),
    });
    const files = readZip(zip);
    expect(files.map((f) => [f.path, f.bytes === null])).toEqual([
      ["configs/groot.txt", true],
      ["configs/a.yml", false],
    ]);
    expect(() => readZip(strToU8("geen zip"))).toThrow("geen geldige zip");
  });

  it("exporteert een map met uitvoerbare scripts en lege mappen", () => {
    const files = [
      file("ops/scripts/backup.sh", "#!/bin/sh\necho"),
      file("ops/nginx/a.conf", "server {}"),
      file("ops/leeg", "", { kind: "folder", id: "leeg" }),
      file("ops/oud.conf", "x", { deleted_at: "2026-12-08T11:00:00Z" }),
      file("anders/b.conf", "y"),
    ];
    const zip = exportZip(files, "ops");
    const out = unzipSync(zip);
    expect(Object.keys(out).sort()).toEqual(["ops/leeg/", "ops/nginx/a.conf", "ops/scripts/backup.sh"]);
    expect(strFromU8(out["ops/scripts/backup.sh"])).toBe("#!/bin/sh\necho");
    // Centrale map van de zip: extern attribuut (unix-rechten) per bestand.
    const view = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
    const modes: Record<string, number> = {};
    for (let i = 0; i < zip.length - 4; i++) {
      if (view.getUint32(i, true) !== 0x02014b50) continue;
      const nameLen = view.getUint16(i + 28, true);
      const name = strFromU8(zip.subarray(i + 46, i + 46 + nameLen));
      modes[name] = view.getUint32(i + 38, true) >>> 16;
    }
    expect(modes["ops/scripts/backup.sh"]).toBe(0o100755);
    expect(modes["ops/nginx/a.conf"]).toBe(0o100644);
    expect(Object.keys(unzipSync(exportZip(files)))).toContain("anders/b.conf");
    // Wat de auditlog telt (backlog 130): dezelfde bestanden als de zip, zonder mappen.
    expect(exportable(files, "ops").filter((f) => f.kind !== "folder").map((f) => f.path)).toEqual([
      "ops/nginx/a.conf",
      "ops/scripts/backup.sh",
    ]);
  });
});

describe("opslag", () => {
  it("leest een blob met ontbrekende velden", () => {
    expect(parseConfigDoc('{"id":"x","path":"a.conf","extra":1}')).toEqual({ v: 1, id: "x", kind: "file", path: "a.conf", lang: "", body: "" });
  });

  it("verdeelt een import in pakjes onder de grens van nginx", () => {
    const items = Array.from({ length: 450 }, (_, i) => ({ id: `${i}`, content: "x".repeat(i < 5 ? 300_000 : 10) }));
    const parts = batches(items);
    expect(parts.flat()).toHaveLength(450);
    for (const p of parts) {
      expect(p.length).toBeLessThanOrEqual(200);
      expect(p.reduce((n, x) => n + x.content.length, 0)).toBeLessThanOrEqual(900_000);
    }
  });
});

describe("invulvelden in templates (backlog 129)", () => {
  const tpl = [
    "server {",
    "    server_name {{ domein }};",
    "    listen {{poort|443}} ssl;",
    "    proxy_pass {{ upstream | http://192.168.1.10:8080 }};",
    "    # {{domein}} nog eens, {{ poort|80 }} met een andere standaard",
    "    set $x ${{ github.token }} {{ .Values.naam }} {{ item.name }} {{#each}} {{ include \"x\" . }};",
    "}",
  ].join("\n");

  it("vindt elk veld één keer, met de eerste standaardwaarde", () => {
    expect(templateFields(tpl)).toEqual([
      { name: "domein", def: "" },
      { name: "poort", def: "443" },
      { name: "upstream", def: "http://192.168.1.10:8080" },
    ]);
    expect(templateFields("{{a}} {{a|later}} {{ b_2-x }} {{ één }}")).toEqual([
      { name: "a", def: "later" },
      { name: "b_2-x", def: "" },
      { name: "één", def: "" },
    ]);
    expect(templateFields("geen velden {{}} {{ }} { {x} }")).toEqual([]);
  });

  it("vult in, laat lege velden staan en neemt $-tekens letterlijk", () => {
    const values = new Map([
      ["domein", "wiki.example.org"],
      ["poort", "8443"],
      ["upstream", ""],
    ]);
    const out = fillTemplate(tpl, values);
    expect(out).toContain("server_name wiki.example.org;");
    expect(out).toContain("listen 8443 ssl;");
    expect(out).toContain("# wiki.example.org nog eens, 8443 met");
    expect(out).toContain("proxy_pass {{ upstream | http://192.168.1.10:8080 }};");
    expect(out).toContain("${{ github.token }} {{ .Values.naam }} {{ item.name }} {{#each}}");
    expect(fillTemplate("pw={{w}}", new Map([["w", "a$&b$1"]]))).toBe("pw=a$&b$1");
    // Geen veld uit het prototype van een object.
    expect(fillTemplate("{{constructor}} {{__proto__}}", new Map())).toBe("{{constructor}} {{__proto__}}");
  });

  it("herkent Jinja-bestanden", () => {
    expect(isJinja("ansible/templates/nginx.conf.j2")).toBe(true);
    expect(isJinja("x.JINJA2")).toBe(true);
    expect(isJinja("templates/nginx-site.conf")).toBe(false);
  });
});

describe("templates (backlog 139)", () => {
  it("herkent templates aan map of naam", () => {
    expect(isTemplate("templates/nginx-site.conf")).toBe(true);
    expect(isTemplate("ansible/roles/web/templates/nginx.conf.j2")).toBe(true);
    expect(isTemplate("nginx/site.conf.tpl")).toBe(true);
    expect(isTemplate("docker/compose-template.yml")).toBe(true);
    expect(isTemplate("nginx/site.conf")).toBe(false);
  });

  it("stelt een pad voor zonder de map templates en zonder template in de naam", () => {
    expect(fromTemplatePath("templates/nginx-site.conf")).toBe("nginx-site.conf");
    expect(fromTemplatePath("templates/nginx/site.conf.tpl")).toBe("nginx/site.conf");
    expect(fromTemplatePath("docker/compose-template.yml")).toBe("docker/compose.yml");
    expect(fromTemplatePath("docker/template-compose.yml")).toBe("docker/compose.yml");
    expect(fromTemplatePath("docker/compose.template.yml")).toBe("docker/compose.yml");
    expect(fromTemplatePath("my_template_v2.yaml")).toBe("my_v2.yaml");
    expect(fromTemplatePath("nginx/template.conf")).toBe("nginx/nieuw.conf");
    expect(fromTemplatePath("Templates/template")).toBe("nieuw");
    // Jinja blijft Jinja: dat vult VaultX standaard niet in.
    expect(fromTemplatePath("roles/web/templates/nginx.conf.j2")).toBe("roles/web/nginx.conf.j2");
  });
});

describe("fileSwitcherItems (backlog 144)", () => {
  const file = (id: string, path: string, updated: string, extra: Partial<ConfigFile> = {}): ConfigFile => ({
    v: 1,
    id,
    kind: "file",
    path,
    lang: "",
    body: "",
    revision: 1,
    created_at: updated,
    updated_at: updated,
    deleted_at: null,
    ...extra,
  });
  const files = [
    file("a", "nginx/sites/vaultx.conf", "2026-12-01T10:00:00Z"),
    file("b", "server/.env", "2026-12-03T10:00:00Z"),
    file("c", "scripts/backup.sh", "2026-12-02T10:00:00Z"),
    file("d", "oud.txt", "2026-12-04T10:00:00Z", { deleted_at: "2026-12-05T10:00:00Z" }),
    file("e", "leeg", "2026-12-06T10:00:00Z", { kind: "folder" }),
  ];

  it("zonder zoekterm: recent eerst, dan laatst gewijzigd, zonder het open bestand", () => {
    const out = fileSwitcherItems(files, "", ["c", "a"], "a");
    // a is open, d staat in de prullenbak, e is een map.
    expect(out.map((x) => [x.file.id, x.recent])).toEqual([
      ["c", true],
      ["b", false],
    ]);
  });

  it("met zoekterm: op naam of pad, ook het open bestand", () => {
    expect(fileSwitcherItems(files, "vaultx", [], "a").map((x) => x.file.id)).toEqual(["a"]);
    expect(fileSwitcherItems(files, "sites", [], null).map((x) => x.file.id)).toEqual(["a"]);
    expect(fileSwitcherItems(files, "zzz", ["a"], null)).toEqual([]);
  });
});
