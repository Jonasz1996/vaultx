import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { loadAll, setLocale } from "../i18n";
import {
  CSV_LABELS,
  CsvImportError,
  FOLDER_NAMES,
  decodeCsv,
  detectFormat,
  duplicateEntries,
  fixUri,
  hostOf,
  parseCsv,
  readCsv,
  withoutDuplicates,
} from "./csvImport";
import { emptyItem, type ItemView } from "./items";
import { planImport } from "./transfer";

beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

type Json = Record<string, unknown>;

const items = (text: string, folder = "") => readCsv(text, folder).json.items as Json[];
const login = (item: Json) => item.login as { username: string; password: string; totp: string; uris: { uri: string }[] };

function existing(uri: string, username: string, password: string): ItemView {
  const v = emptyItem(1);
  v.name = "Bestaand";
  v.login.uris = [{ uri, match: null }];
  v.login.username = username;
  v.login.password = password;
  return v;
}

describe("CSV lezen (backlog 256)", () => {
  it("volgt RFC 4180: aanhalingstekens, komma's en regeleinden in een veld, CRLF en lege regels", () => {
    const text = 'a,b,c\r\n"x, y","met ""quote""","twee\nregels"\r\n\r\n1,,3\n';
    expect(parseCsv(text)).toEqual([
      ["a", "b", "c"],
      ["x, y", 'met "quote"', "twee\nregels"],
      ["1", "", "3"],
    ]);
    // Puntkomma (Excel in het Nederlands) en tab herkent het aan de eerste regel.
    expect(parseCsv("name;url\nA;https://a.example\n")).toEqual([
      ["name", "url"],
      ["A", "https://a.example"],
    ]);
    expect(parseCsv("name\turl\nA\tb\n")[1]).toEqual(["A", "b"]);
    // Laatste regel zonder regeleinde, en een aanhalingsteken midden in een veld blijft gewoon staan.
    expect(parseCsv('a,b\n1,2"3')).toEqual([
      ["a", "b"],
      ["1", '2"3'],
    ]);
  });

  it("leest UTF-8 met BOM, en Windows-1252 als het geen UTF-8 is", () => {
    const utf8 = new TextEncoder().encode("﻿name,url\nCafé,x");
    expect(decodeCsv(utf8)).toBe("name,url\nCafé,x");
    const cp1252 = new Uint8Array([0x43, 0x61, 0x66, 0xe9]); // "Café" uit Excel
    expect(decodeCsv(cp1252)).toBe("Café");
  });

  it("herkent het programma aan de kolommen", () => {
    expect(detectFormat(["name", "url", "username", "password", "note"])).toBe("chromium");
    expect(detectFormat(["name", "url", "username", "password"])).toBe("chromium");
    expect(
      detectFormat(["url", "username", "password", "httpRealm", "formActionOrigin", "guid", "timeCreated"]),
    ).toBe("firefox");
    expect(detectFormat(["Title", "URL", "Username", "Password", "Notes", "OTPAuth"])).toBe("safari");
    expect(
      detectFormat(["folder", "favorite", "type", "name", "notes", "fields", "reprompt", "login_uri", "login_username", "login_password", "login_totp"]),
    ).toBe("bitwarden");
    expect(detectFormat(["Group", "Title", "Username", "Password", "URL", "Notes", "TOTP", "Icon"])).toBe("keepassxc");
    expect(detectFormat(["Account", "Login Name", "Password", "Web Site", "Comments"])).toBe("keepass");
    expect(
      detectFormat(["Title", "Url", "Username", "Password", "OTPAuth", "Favorite", "Archived", "Tags", "Notes"]),
    ).toBe("onepassword");
    expect(detectFormat(["url", "username", "password", "totp", "extra", "name", "grouping", "fav"])).toBe("lastpass");
    expect(
      detectFormat(["type", "name", "url", "email", "username", "password", "note", "totp", "createTime", "modifyTime", "vault"]),
    ).toBe("protonpass");
    expect(detectFormat(["iets", "anders"])).toBeNull();
    expect(() => readCsv("iets,anders\n1,2")).toThrow(CsvImportError);
    expect(() => readCsv("\n\n")).toThrow("leeg");
  });

  it("maakt adressen zoals Bitwarden en haalt er een naam uit", () => {
    expect(fixUri(" nas.lan ")).toBe("https://nas.lan");
    expect(fixUri("android://Zm9v@com.example.app/")).toBe("androidapp://com.example.app");
    expect(fixUri("localhost")).toBe("localhost");
    expect(hostOf("https://www.Example.com/login")).toBe("example.com");
    expect(hostOf("androidapp://com.example.app")).toBe("com.example.app");
    expect(hostOf("geen adres")).toBe("");
  });

  it("Edge en Chrome: naam, adres, notitie; android-apps; desgewenst in één map", () => {
    const text = [
      "name,url,username,password,note",
      'Router,https://router.example/login,beheer,"ge,heim""1","twee\nregels"',
      ",android://abc@com.example.app/,app-user,app-ww,",
      ",,,,",
    ].join("\n");
    const read = readCsv(text);
    expect(read.format).toBe("chromium");
    // Een lege regel telt niet eens als overgeslagen.
    expect(read.skipped).toBe(0);
    expect(read.json.items).toHaveLength(2);
    const [router, app] = read.json.items as Json[];
    expect(router.name).toBe("Router");
    expect(router.notes).toBe("twee\nregels");
    expect(login(router)).toEqual({
      username: "beheer",
      password: 'ge,heim"1',
      totp: "",
      uris: [{ uri: "https://router.example/login", match: null }],
    });
    expect(app.name).toBe("com.example.app");
    expect(login(app).uris[0].uri).toBe("androidapp://com.example.app");
    expect(router.folderId).toBeNull();

    const inFolder = readCsv(text, "Uit Edge of Chrome");
    expect(inFolder.json.folders).toEqual([{ id: "csv-1", name: "Uit Edge of Chrome" }]);
    expect((inFolder.json.items as Json[]).every((i) => i.folderId === "csv-1")).toBe(true);
  });

  it("Firefox: naam uit de host, zonder de Firefox-account", () => {
    const read = readCsv(
      [
        '"url","username","password","httpRealm","formActionOrigin","guid","timeCreated"',
        '"https://www.example.com","jan","pw1",,"https://www.example.com","{1}","1700000000000"',
        '"chrome://FirefoxAccounts","x","y",,,"{2}","1"',
      ].join("\r\n"),
    );
    expect(read.format).toBe("firefox");
    expect(read.skipped).toBe(1);
    const [item] = read.json.items as Json[];
    expect(item.name).toBe("example.com");
    expect(login(item).username).toBe("jan");
  });

  it("Safari, 1Password en KeePassXC: verificatiecode, favoriet, archief en mappen", () => {
    const [safari] = items("Title,URL,Username,Password,Notes,OTPAuth\nMail,mail.example,ik,pw,notitje,otpauth://totp/x?secret=ABC");
    expect(login(safari).totp).toBe("otpauth://totp/x?secret=ABC");
    expect(login(safari).uris[0].uri).toBe("https://mail.example");
    expect(safari.notes).toBe("notitje");

    const [op, archived] = items(
      [
        "Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes",
        "Bank,https://bank.example,ik,pw,,true,false,geld,",
        "Oud,https://oud.example,ik,pw,,false,true,,",
      ].join("\n"),
    );
    expect(op.favorite).toBe(true);
    expect(op.archivedDate).toBeUndefined();
    expect(typeof archived.archivedDate).toBe("string");

    const read = readCsv(
      [
        '"Group","Title","Username","Password","URL","Notes","TOTP","Icon","Last Modified","Created"',
        '"Root/Internet/Mail","Mail","ik","pw","https://mail.example","","otpauth://totp/m?secret=X","0","",""',
        '"Root","Thuis","ik","pw2","","","","0","",""',
      ].join("\n"),
    );
    expect(read.format).toBe("keepassxc");
    expect(read.json.folders).toEqual([{ id: "csv-1", name: "Internet/Mail" }]);
    const [mail, thuis] = read.json.items as Json[];
    expect(mail.folderId).toBe("csv-1");
    expect(thuis.folderId).toBeNull();
    expect(login(mail).totp).toBe("otpauth://totp/m?secret=X");

    const [kp] = items('"Account","Login Name","Password","Web Site","Comments"\n"NAS","root","pw","nas.lan","oud"');
    expect(kp.name).toBe("NAS");
    expect(login(kp)).toMatchObject({ username: "root", password: "pw" });
    expect(kp.notes).toBe("oud");
  });

  it("Bitwarden: map, favoriet, opnieuw vragen, eigen velden, notities en meerdere adressen", () => {
    const read = readCsv(
      [
        "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp",
        'Werk,1,login,Portaal,,"PIN: 1234\nKlant: a: b",1,"https://a.example,https://b.example",jan,pw,JBSWY3DP',
        ",,note,Notitie,geheime tekst,,0,,,,",
      ].join("\n"),
    );
    expect(read.format).toBe("bitwarden");
    const [portaal, note] = read.json.items as Json[];
    expect(portaal).toMatchObject({ type: 1, favorite: true, reprompt: 1, folderId: "csv-1" });
    expect(portaal.fields).toEqual([
      { name: "PIN", value: "1234", type: 0 },
      { name: "Klant: a", value: "b", type: 0 },
    ]);
    expect(login(portaal).uris.map((u) => u.uri)).toEqual(["https://a.example", "https://b.example"]);
    expect(login(portaal).totp).toBe("JBSWY3DP");
    expect(note).toMatchObject({ type: 2, name: "Notitie", notes: "geheime tekst", secureNote: { type: 0 } });
    expect(note.login).toBeUndefined();
  });

  it("LastPass en Proton Pass: groepen, notities, favorieten; enkel logins en notities", () => {
    const lp = readCsv(
      [
        "url,username,password,totp,extra,name,grouping,fav",
        "https://shop.example,ik,pw,,nota,Shop,Persoonlijk\\Winkels,1",
        'http://sn,,,,"NoteType:Generic\ntekst",Brief,(none),0',
      ].join("\n"),
    );
    expect(lp.format).toBe("lastpass");
    expect(lp.json.folders).toEqual([{ id: "csv-1", name: "Persoonlijk/Winkels" }]);
    const [shop, brief] = lp.json.items as Json[];
    expect(shop).toMatchObject({ type: 1, favorite: true, notes: "nota", folderId: "csv-1" });
    expect(brief).toMatchObject({ type: 2, name: "Brief", folderId: null });

    const pp = readCsv(
      [
        "type,name,url,email,username,password,note,totp,createTime,modifyTime,vault",
        "login,Forum,https://forum.example,ik@example.com,,pw,,,1,2,Personal",
        "alias,Alias,,alias@example.com,,,,,1,2,Personal",
        "note,Idee,,,,,iets,,1,2,Werk",
      ].join("\n"),
    );
    expect(pp.format).toBe("protonpass");
    expect(pp.skipped).toBe(1);
    const [forum, idee] = pp.json.items as Json[];
    expect(login(forum).username).toBe("ik@example.com");
    expect(idee).toMatchObject({ type: 2, notes: "iets" });
    expect(pp.json.folders).toEqual([
      { id: "csv-1", name: "Personal" },
      { id: "csv-2", name: "Werk" },
    ]);
  });

  it("slaat over wat al in de kluis staat of twee keer in het bestand, en houdt enkel gebruikte mappen", () => {
    const read = readCsv(
      [
        "name,url,username,password",
        "NAS,https://nas.lan/,root,nas-geheim",
        "Router,https://router.example,beheer,pw",
        "Router (kopie),http://www.router.example/login,beheer,pw",
        "Router,https://router.example,beheer,ander-pw",
      ].join("\n"),
      "Uit Edge of Chrome",
    );
    const plan = planImport(read.json, null);
    const dupes = duplicateEntries(plan, [existing("nas.lan", "root", "nas-geheim")]);
    expect([...dupes]).toEqual([0, 2]);
    const kept = withoutDuplicates(plan, dupes);
    expect(kept.entries.map((e) => e.view.name)).toEqual(["Router", "Router"]);
    expect(kept.folders).toHaveLength(1);
    // Alles dubbel: de map valt mee weg.
    expect(withoutDuplicates(plan, new Set([0, 1, 2, 3])).folders).toEqual([]);
    // Een item in de prullenbak telt niet.
    const trashed = existing("nas.lan", "root", "nas-geheim");
    trashed.deletedDate = "2026-12-01T00:00:00Z";
    expect([...duplicateEntries(plan, [trashed])]).toEqual([2]);
  });
});

describe("CSV in het Engels", () => {
  beforeAll(() => setLocale("en"));
  afterAll(() => setLocale("nl"));

  it("geeft de bron, de map en de fouten in het Engels", () => {
    expect(CSV_LABELS.chromium).toBe("Edge, Chrome or another Chromium browser");
    expect(CSV_LABELS.safari).toBe("Safari or Passwords (Apple)");
    expect(FOLDER_NAMES.firefox).toBe("From Firefox");
    expect(Object.keys(FOLDER_NAMES)).toHaveLength(9);
    expect(() => readCsv("\n\n")).toThrow("This CSV is empty.");
    expect(() => readCsv("a,b\n1,2")).toThrow("VaultX does not know the columns of this CSV (a, b).");
  });
});
