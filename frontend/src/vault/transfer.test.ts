import { strToU8, strFromU8, unzipSync, zipSync } from "fflate";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { loadAll, setLocale } from "../i18n";
import { ExportPasswordError, decryptText, importSymmetricKey, type UserKey } from "./crypto";
import { decryptCipher, emptyItem, type AttachmentView, type ItemView, type RawCipher } from "./items";
import {
  ImportFileError,
  bitwardenFolder,
  buildExport,
  fromExportItem,
  openImport,
  planImport,
  readImportFile,
  runImport,
  safeName,
  type ImportApi,
  type ImportBody,
} from "./transfer";

let userKey: UserKey;
beforeAll(async () => {
  userKey = await importSymmetricKey(globalThis.crypto.getRandomValues(new Uint8Array(64)));
  // De teksten hieronder zijn Nederlands; het Engels staat in "in het Engels" onderaan.
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

const TODAY = "2026-12-09";

function att(id: string, fileName: string): AttachmentView {
  return { id, fileName, sizeName: "1 KB", url: `/api/ciphers/x/attachment/${id}/download?token=t`, key: null };
}

function login(id: string, name: string, extra: Partial<ItemView> = {}): ItemView {
  const v = emptyItem(1, null);
  return {
    ...v,
    id,
    name,
    login: { ...v.login, username: `${name}-user`, password: `${name}-geheim`, uris: [{ uri: "https://example.com", match: null }] },
    revisionDate: "2026-12-01T10:00:00.000Z",
    creationDate: "2026-12-01T10:00:00.000Z",
    ...extra,
  };
}

/** Bijlagen zoals de server ze teruggeeft na ontsleutelen: de inhoud is "inhoud van <id>". */
const fetchFile = async (_item: ItemView, a: AttachmentView) => {
  if (a.id === "kapot") throw new Error("Bijlage downloaden mislukt");
  return strToU8(`inhoud van ${a.id}`) as Uint8Array<ArrayBuffer>;
};

function vault(): { items: ItemView[]; folders: { id: string; name: string }[] } {
  return {
    folders: [{ id: "f-werk", name: "Werk" }],
    items: [
      login("i1", "GitHub", { folderId: "f-werk", attachments: [att("a1", "herstel codes.txt"), att("a2", "herstel codes.txt")] }),
      login("i2", "GitHub", { attachments: [att("a3", "sleutel.pem")] }),
      login("i3", "Bank: privé*", { attachments: [att("kapot", "pas.png")], archivedDate: "2026-11-30T08:00:00.000Z" }),
      { ...emptyItem(2, null), id: "i4", name: "Notitie", notes: "tekst" },
      login("i5", "Weg", { deletedDate: "2026-12-02T00:00:00.000Z", attachments: [att("a5", "x.txt")] }),
      login("i6", "Gedeeld", { organizationId: "org-1", attachments: [att("a6", "y.txt")] }),
      { ...login("i7", "(niet te ontsleutelen)"), broken: true },
    ],
  };
}

describe("namen in de zip", () => {
  it("maakt veilige map- en bestandsnamen", () => {
    expect(safeName("a/b:c*?", "item")).toBe("a_b_c_");
    expect(safeName("  ..geheim.. ", "item")).toBe("geheim");
    expect(safeName("CON", "item")).toBe("_CON");
    expect(safeName("con.txt", "bijlage")).toBe("_con.txt");
    expect(safeName("", "bijlage")).toBe("bijlage");
    expect(safeName("\u0000\u0007", "x")).toBe("_");
    const long = safeName(`${"a".repeat(100)}.pdf`, "x");
    expect(long).toBe(`${"a".repeat(56)}.pdf`);
    expect([...safeName("😀".repeat(70), "x")]).toHaveLength(60);
  });

  it("volgt Bitwarden voor de map van een item", () => {
    expect(bitwardenFolder('a/b\\c<d>e:f"g|h?i*j')).toBe("a_b_c_d_e_f_g_h_i_j");
    expect(bitwardenFolder("x//y")).toBe("x_y");
    expect(bitwardenFolder("  .. ")).toBe("  .. ");
  });
});

describe("exporteren", () => {
  it("zip zonder wachtwoord: indeling van Bitwarden, met de koppeling in data.json", async () => {
    const { items, folders } = vault();
    const progress: number[] = [];
    const res = await buildExport(items, folders, {
      format: "zip",
      password: "",
      today: TODAY,
      fetchFile,
      onProgress: (done) => progress.push(done),
    });
    expect(res).toMatchObject({ fileName: `vaultx-export-${TODAY}.zip`, type: "application/zip", items: 4, attachments: 3, encrypted: false });
    expect(res.failed).toEqual([{ item: "Bank: privé*", file: "pas.png", reason: "Bijlage downloaden mislukt" }]);
    expect(progress.at(-1)).toBe(4);
    const zip = unzipSync(res.data as Uint8Array);
    expect(Object.keys(zip)).toEqual([
      "data.json",
      "LEESMIJ.txt",
      "attachments/GitHub/herstel codes.txt",
      "attachments/GitHub/herstel codes_1.txt",
      "attachments/GitHub_1/sleutel.pem",
    ]);
    expect(strFromU8(zip["attachments/GitHub_1/sleutel.pem"])).toBe("inhoud van a3");
    expect(strFromU8(zip["LEESMIJ.txt"])).toContain("ZONDER WACHTWOORD");
    const data = JSON.parse(strFromU8(zip["data.json"]));
    expect(data.encrypted).toBe(false);
    expect(data.folders).toEqual([{ id: "f-werk", name: "Werk" }]);
    expect(data.items.map((i: { name: string }) => i.name)).toEqual(["GitHub", "GitHub", "Bank: privé*", "Notitie"]);
    expect(data.items[0].vaultxAttachments).toEqual([
      { path: "attachments/GitHub/herstel codes.txt", fileName: "herstel codes.txt" },
      { path: "attachments/GitHub/herstel codes_1.txt", fileName: "herstel codes.txt" },
    ]);
    expect(data.items[2].vaultxAttachments).toBeUndefined();
    expect(data.items[2].archivedDate).toBe("2026-11-30T08:00:00.000Z");
    expect(data.items[0].login.password).toBe("GitHub-geheim");
  });

  it("zip met wachtwoord: niets leesbaars in de zip, en terug te importeren met bijlagen", async () => {
    const { items, folders } = vault();
    const res = await buildExport(items, folders, { format: "zip", password: "export-ww", today: TODAY, fetchFile, iterations: 1000 });
    expect(res).toMatchObject({ items: 4, attachments: 3, encrypted: true });
    const raw = res.data as Uint8Array;
    const zip = unzipSync(raw);
    const paths = Object.keys(zip);
    expect(paths).toEqual(["data.json", "LEESMIJ.txt", "attachments/1/1.bin", "attachments/1/2.bin", "attachments/2/1.bin"]);
    const everything = new TextDecoder().decode(raw);
    for (const secret of ["GitHub", "herstel", "sleutel.pem", "inhoud van", "GitHub-geheim"]) expect(everything).not.toContain(secret);
    const data = JSON.parse(strFromU8(zip["data.json"]));
    expect(data).toMatchObject({ encrypted: true, passwordProtected: true, kdfType: 0, kdfIterations: 1000 });
    expect(strFromU8(zip["LEESMIJ.txt"])).toContain("met wachtwoord");

    const file = readImportFile(raw);
    expect(file.kind).toBe("password");
    await expect(openImport(file, "fout")).rejects.toBeInstanceOf(ExportPasswordError);
    const plan = planImport(await openImport(file, "export-ww"), file.files);
    expect(plan.entries.map((e) => e.files.map((f) => f.fileName))).toEqual([
      ["herstel codes.txt", "herstel codes.txt"],
      ["sleutel.pem"],
      [],
      [],
    ]);
    expect(plan.orphans).toEqual([]);
    expect(plan.uncertain).toEqual([]);

    const api = fakeApi();
    const report = await runImport(plan, { api, userKey, existingFolders: [], files: file.files, today: TODAY });
    expect(report).toEqual({ items: 4, folders: 1, attachments: 3, failed: [] });
    expect(api.uploads).toEqual([
      { item: "new-1", fileName: "herstel codes.txt", text: "inhoud van a1" },
      { item: "new-1", fileName: "herstel codes.txt", text: "inhoud van a2" },
      { item: "new-2", fileName: "sleutel.pem", text: "inhoud van a3" },
    ]);
    // Items zonder bijlagen in één keer, met hun map en archiefdatum.
    expect(api.imports).toHaveLength(1);
    const bank = await decryptCipher(asRaw(api.imports[0].ciphers[0]), userKey);
    expect(bank.name).toBe("Bank: privé*");
    expect(api.imports[0].ciphers[0].archivedDate).toBe("2026-11-30T08:00:00.000Z");
    const github = await decryptCipher(asRaw(api.created[0]), userKey);
    expect(github).toMatchObject({ name: "GitHub", folderId: "folder-1" });
    expect(github.login.password).toBe("GitHub-geheim");
    expect(api.folders).toEqual(["Werk"]);
  });

  it("json: enkel de items, met of zonder wachtwoord", async () => {
    const { items, folders } = vault();
    const plain = await buildExport(items, folders, { format: "json", password: "", today: TODAY, fetchFile });
    expect(plain).toMatchObject({ fileName: `vaultx-export-${TODAY}.json`, type: "application/json", items: 4, attachments: 0 });
    const data = JSON.parse(plain.data as string);
    expect(data.items[0].vaultxAttachments).toBeUndefined();
    const sealed = await buildExport(items, folders, { format: "json", password: "pw", today: TODAY, fetchFile, iterations: 1000 });
    const file = readImportFile(strToU8(sealed.data as string));
    expect(file.files).toBeNull();
    expect((await openImport(file, "pw")).items).toHaveLength(4);
  });
});

/** Een import-API die bijhoudt wat ze kreeg; bijlagen komen ontsleuteld binnen (de echte versleutelt ze zelf). */
function fakeApi(opts: { failCreate?: string; failUpload?: string } = {}) {
  const state = {
    folders: [] as string[],
    imports: [] as ImportBody[],
    created: [] as Record<string, unknown>[],
    uploads: [] as { item: string; fileName: string; text: string }[],
  };
  const api: ImportApi = {
    createFolder: async (enc) => {
      state.folders.push(await decryptText(enc, userKey));
      return `folder-${state.folders.length}`;
    },
    importItems: async (body) => {
      state.imports.push(body);
    },
    createItem: async (body) => {
      const name = await decryptText(body.name as string, userKey);
      if (name === opts.failCreate) throw new Error("Serverfout");
      state.created.push(body);
      return asRaw(body, `new-${state.created.length}`);
    },
    uploadFile: async (item, fileName, data) => {
      if (fileName === opts.failUpload) throw new Error("Bijlagen mogen maximaal 100 MB zijn");
      state.uploads.push({ item: item.id, fileName, text: strFromU8(data) });
    },
  };
  return Object.assign(api, state);
}

function asRaw(body: Record<string, unknown>, id = "x"): RawCipher {
  return {
    ...body,
    id,
    type: body.type as number,
    folderId: (body.folderId as string | null) ?? null,
    favorite: Boolean(body.favorite),
    revisionDate: "2026-12-09T00:00:00.000Z",
    creationDate: "2026-12-09T00:00:00.000Z",
    deletedDate: null,
  };
}

function bitwardenZip(items: Record<string, unknown>[], files: Record<string, string>, prefix = ""): Uint8Array {
  const data = { encrypted: false, folders: [{ id: "bw-f1", name: "Prive" }], items };
  const entries: Record<string, Uint8Array> = { [`${prefix}data.json`]: strToU8(JSON.stringify(data)) };
  for (const [p, text] of Object.entries(files)) entries[`${prefix}${p}`] = strToU8(text);
  return zipSync(entries);
}

const bw = (name: string, extra: Record<string, unknown> = {}) => ({
  id: crypto.randomUUID(),
  organizationId: null,
  folderId: null,
  type: 1,
  reprompt: 0,
  name,
  notes: null,
  favorite: false,
  login: { uris: [{ match: null, uri: "https://example.com" }], username: "u", password: "p", totp: null },
  collectionIds: null,
  ...extra,
});

describe("importeren van een zip van Bitwarden", () => {
  it("zoekt de bijlagen op naam, met het volgnummer van Bitwarden", () => {
    const zip = bitwardenZip(
      [bw("GitHub"), bw("GitHub"), bw("Bank/kaart", { folderId: "bw-f1" }), bw("Dubbel"), bw("Dubbel"), bw("Zonder")],
      {
        "attachments/GitHub/x.pdf": "x",
        "attachments/GitHub_1/y.pdf": "y",
        "attachments/Bank_kaart/z.png": "z",
        "attachments/Dubbel/d.txt": "d",
        "attachments/Onbekend/w.txt": "w",
        "attachments/los.txt": "los",
      },
    );
    const file = readImportFile(zip);
    expect(file.kind).toBe("plain");
    const plan = planImport(file.json, file.files);
    expect(plan.entries.map((e) => e.files.map((f) => f.path))).toEqual([
      ["attachments/GitHub/x.pdf"],
      ["attachments/GitHub_1/y.pdf"],
      ["attachments/Bank_kaart/z.png"],
      ["attachments/Dubbel/d.txt"],
      [],
      [],
    ]);
    expect(plan.entries[2].folder).toBe("bw-f1");
    // Twee items "Dubbel" en maar één map: welk van de twee is een gok.
    expect(plan.uncertain).toEqual(["Dubbel"]);
    expect(plan.orphans.map((o) => o.path)).toEqual(["attachments/Onbekend/w.txt", "attachments/los.txt"]);
  });

  it("leest een zip die opnieuw ingepakt werd (alles in één map)", () => {
    const file = readImportFile(bitwardenZip([bw("A")], { "attachments/A/f.txt": "f" }, "export/"));
    expect([...(file.files?.keys() ?? [])]).toEqual(["attachments/A/f.txt"]);
    expect(planImport(file.json, file.files).entries[0].files).toEqual([{ path: "attachments/A/f.txt", fileName: "f.txt", key: null }]);
  });

  it("weigert wat geen export is", async () => {
    expect(() => readImportFile(zipSync({ "iets.txt": strToU8("x") }))).toThrow(ImportFileError);
    expect(() => readImportFile(strToU8("geen json"))).toThrow(ImportFileError);
    expect(() => readImportFile(strToU8('{"hallo":1}'))).toThrow(/geen items/);
    expect(() => readImportFile(strToU8("PK\u0003\u0004kapot"))).toThrow(/geen geldige zip/);
    const account = readImportFile(strToU8(JSON.stringify({ encrypted: true, encKeyValidation_DO_NOT_EDIT: "2.x|y|z", items: [] })));
    expect(account.kind).toBe("account");
    await expect(openImport(account, "")).rejects.toThrow(/account/);
  });

  it("zet de bijlagen bij hun item en losse bijlagen in een notitie", async () => {
    const zip = bitwardenZip([bw("GitHub", { folderId: "bw-f1" }), bw("Mail"), bw("Mail")], {
      "attachments/GitHub/x.pdf": "x",
      "attachments/GitHub/te-groot.bin": "groot",
      "attachments/Weg/w.txt": "w",
    });
    const file = readImportFile(zip);
    const plan = planImport(file.json, file.files);
    const api = fakeApi({ failUpload: "te-groot.bin" });
    const report = await runImport(plan, {
      api,
      userKey,
      existingFolders: [{ id: "bestaand", name: "Prive" }],
      files: file.files,
      today: TODAY,
    });
    expect(report).toEqual({
      items: 4,
      folders: 0,
      attachments: 2,
      failed: [{ name: "GitHub: te-groot.bin", reason: "Bijlagen mogen maximaal 100 MB zijn" }],
    });
    expect(api.folders).toEqual([]);
    expect(api.uploads).toEqual([
      { item: "new-1", fileName: "x.pdf", text: "x" },
      { item: "new-2", fileName: "w.txt", text: "w" },
    ]);
    expect(api.created[0].folderId).toBe("bestaand");
    const orphans = await decryptCipher(asRaw(api.created[1]), userKey);
    expect(orphans).toMatchObject({ type: 2, name: `Bijlagen zonder item (import ${TODAY})` });
    expect(orphans.notes).toContain("- attachments/Weg/w.txt");
    expect(api.imports[0].ciphers).toHaveLength(2);
  });
});

describe("items uit een export", () => {
  it("leest alle soorten items van Bitwarden", () => {
    const card = fromExportItem({ type: 3, name: "Visa", card: { cardholderName: "J", brand: "Visa", number: "4111", expMonth: "1", expYear: 2030, code: "123" } });
    expect(card?.card).toEqual({ cardholderName: "J", brand: "Visa", number: "4111", expMonth: "1", expYear: "2030", code: "123" });
    const id = fromExportItem({ type: 4, name: "Ik", identity: { firstName: "Jo", city: "Gent", onbekend: "x" } });
    expect(id?.identity).toMatchObject({ firstName: "Jo", city: "Gent", lastName: "" });
    const ssh = fromExportItem({ type: 5, name: "Server", sshKey: { privateKey: "priv", publicKey: "pub", keyFingerprint: "SHA256:x" } });
    expect(ssh?.sshKey).toEqual({ privateKey: "priv", publicKey: "pub", keyFingerprint: "SHA256:x" });
    expect(fromExportItem({ type: 9, name: "Nieuw soort" })).toBeNull();
    expect(fromExportItem({ name: "zonder type" })).toBeNull();
    const l = fromExportItem({
      type: 1,
      name: "Site",
      reprompt: 1,
      favorite: true,
      fields: [{ name: "pin", value: "1234", type: 1 }, { name: "link", value: null, type: 3, linkedId: 100 }, { type: 42 }],
      passwordHistory: [{ password: "oud", lastUsedDate: "2026-01-01T00:00:00Z" }, { password: null }],
      login: {
        username: "jo",
        password: "pw",
        totp: "otpauth://totp/x?secret=ABC",
        uris: [{ uri: "https://a.example", match: 0 }, { uri: "   " }],
        fido2Credentials: [
          { credentialId: "c1", keyType: "public-key", keyAlgorithm: "ECDSA", keyCurve: "P-256", keyValue: "k", rpId: "a.example", creationDate: "2026-02-02T00:00:00Z" },
          { credentialId: "zonder sleutel" },
        ],
      },
    });
    expect(l).toMatchObject({ name: "Site", reprompt: true, favorite: true });
    expect(l?.fields).toEqual([
      { name: "pin", value: "1234", type: 1, linkedId: null },
      { name: "link", value: "", type: 3, linkedId: 100 },
      { name: "", value: "", type: 0, linkedId: null },
    ]);
    expect(l?.passwordHistory).toEqual([{ password: "oud", lastUsedDate: "2026-01-01T00:00:00.000Z" }]);
    expect(l?.login.uris).toEqual([{ uri: "https://a.example", match: 0 }]);
    expect(l?.login.passkeys).toEqual([
      expect.objectContaining({ credentialId: "c1", rpId: "a.example", counter: "0", discoverable: "false", creationDate: "2026-02-02T00:00:00.000Z" }),
    ]);
  });

  it("hergebruikt een map met hetzelfde id of dezelfde naam en splitst grote imports", async () => {
    const items = Array.from({ length: 5 }, (_, i) => bw(`Item ${i}`, { folderId: i % 2 ? "f-a" : "f-b" }));
    const plan = planImport(
      {
        encrypted: false,
        folders: [
          { id: "f-a", name: "Zelfde id" },
          { id: "f-b", name: "Nieuw" },
          { id: "f-c", name: "Werk" },
        ],
        items,
      },
      null,
    );
    const api = fakeApi();
    const report = await runImport(plan, {
      api,
      userKey,
      existingFolders: [
        { id: "f-a", name: "Hernoemd" },
        { id: "w", name: "Werk" },
      ],
      files: null,
      today: TODAY,
      chunk: 2,
    });
    expect(report).toEqual({ items: 5, folders: 1, attachments: 0, failed: [] });
    expect(api.folders).toEqual(["Nieuw"]);
    expect(api.imports.map((b) => b.ciphers.length)).toEqual([2, 2, 1]);
    expect(api.imports[0].folders.map((f) => f.id)).toEqual(["folder-1", "f-a"]);
    expect(api.imports[0].folderRelationships).toEqual([
      { key: 0, value: 0 },
      { key: 1, value: 1 },
    ]);
    expect(await decryptText(api.imports[0].folders[0].name, userKey)).toBe("Nieuw");
  });

  it("meldt een item dat te groot is en een item dat de server weigert", async () => {
    const plan = planImport({ items: [bw("Groot", { notes: "x".repeat(300 * 1024) }), bw("Ok")] }, null);
    const api = fakeApi();
    const report = await runImport(plan, { api, userKey, existingFolders: [], files: null, today: TODAY });
    expect(report.items).toBe(1);
    expect(report.failed).toEqual([{ name: "Groot", reason: "Item is te groot (max. 256 KiB)" }]);

    const zip = bitwardenZip([bw("Kapot"), bw("Goed")], { "attachments/Kapot/a.txt": "a", "attachments/Goed/b.txt": "b" });
    const file = readImportFile(zip);
    const api2 = fakeApi({ failCreate: "Kapot" });
    const report2 = await runImport(planImport(file.json, file.files), { api: api2, userKey, existingFolders: [], files: file.files, today: TODAY });
    expect(report2).toEqual({ items: 1, folders: 1, attachments: 1, failed: [{ name: "Kapot", reason: "Serverfout" }] });
  });
});

describe("in het Engels", () => {
  beforeAll(() => setLocale("en"));
  afterAll(() => setLocale("nl"));

  it("zet README.txt in het Engels in de zip", async () => {
    const { items, folders } = vault();
    const res = await buildExport(items, folders, { format: "zip", password: "", today: TODAY, fetchFile });
    const zip = unzipSync(res.data as Uint8Array);
    expect(Object.keys(zip)).toContain("README.txt");
    expect(Object.keys(zip)).not.toContain("LEESMIJ.txt");
    const text = strFromU8(zip["README.txt"]);
    expect(text).toContain(`VaultX export of ${TODAY}`);
    expect(text).toContain("data.json      4 items in Bitwarden's JSON format");
    expect(text).toContain("attachments/   3 attachments, one folder per item");
    expect(text).toContain("NO PASSWORD: everything in this zip is readable");
    expect(text).toContain("- In VaultX: My vault > Import..., choose this zip.");
    expect(text).not.toMatch(/bijlage|wachtwoord/i);
  });

  it("meldt fouten in het Engels", async () => {
    expect(() => readImportFile(strToU8('{"hallo":1}'))).toThrow("This is not an export from VaultX or Bitwarden: it contains no items.");
    expect(() => readImportFile(strToU8("PK\u0003\u0004kapot"))).toThrow("This is not a valid zip.");
    const account = readImportFile(strToU8(JSON.stringify({ encrypted: true, encKeyValidation_DO_NOT_EDIT: "2.x|y|z", items: [] })));
    await expect(openImport(account, "")).rejects.toThrow(/only opens with the account that made it/);
  });

  it("geeft de notitie met losse bijlagen een Engelse naam", async () => {
    const zip = bitwardenZip([bw("Mail")], { "attachments/Weg/w.txt": "w" });
    const file = readImportFile(zip);
    const api = fakeApi({});
    await runImport(planImport(file.json, file.files), { api, userKey, existingFolders: [], files: file.files, today: TODAY });
    const orphans = await decryptCipher(asRaw(api.created[0]), userKey);
    expect(orphans.name).toBe(`Attachments without an item (import ${TODAY})`);
    expect(orphans.notes).toContain("These attachments were in the import");
  });
});
