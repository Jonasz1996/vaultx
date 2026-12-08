import { describe, expect, it } from "vitest";
import { decryptText, encryptText, importSymmetricKey } from "./crypto";
import { parseSendHash, sendKey, sendPasswordProof } from "./send";

// Testvectoren berekend met Python (cryptography HKDF, hashlib.pbkdf2_hmac).
const SEED_B64URL = "AAECAwQFBgcICQoLDA0ODw";
const DERIVED =
  "063a955a1c01b4e1aacb7cd359c919b2cb61041c0c05c94c0eb76fb9a9e144b3fbeca074de1437a1a2330ad2833138abf3be2561a3a30ae1f33e15e1a2f7ca04";

function hex(s: string): Uint8Array<ArrayBuffer> {
  return new Uint8Array(s.match(/../g)!.map((b) => parseInt(b, 16)));
}

describe("Send-link", () => {
  it("leest id en sleutel uit het #-deel", () => {
    const link = parseSendHash(`#/send/AbCdEfGhIjKlMnOpQrStUv/${SEED_B64URL}`)!;
    expect(link.id).toBe("AbCdEfGhIjKlMnOpQrStUv");
    expect(Array.from(link.seed)).toEqual(Array.from({ length: 16 }, (_, i) => i));
    expect(parseSendHash("#/send/")).toBeNull();
    expect(parseSendHash("#/send/kort/x")).toBeNull();
    expect(parseSendHash("#/send/AbCdEfGhIjKlMnOpQrStUv/<script>alert(1)</script>")).toBeNull();
  });

  it("leidt de sleutel af zoals de Bitwarden-clients (HKDF)", async () => {
    const seed = parseSendHash(`#/send/AbCdEfGhIjKlMnOpQrStUv/${SEED_B64URL}`)!.seed;
    const ours = await sendKey(seed);
    const reference = await importSymmetricKey(hex(DERIVED));
    expect(await decryptText(await encryptText("geheime tekst", reference), ours)).toBe("geheime tekst");
  });

  it("maakt het wachtwoordbewijs zoals de CLI (PBKDF2, 100 000 rondes)", async () => {
    const seed = parseSendHash(`#/send/AbCdEfGhIjKlMnOpQrStUv/${SEED_B64URL}`)!.seed;
    expect(await sendPasswordProof("geheim", seed)).toBe("nBr2FSqwZ4Isht7GtfyrzSYod/Vs1hc5n+cyDRF7gCo=");
  });
});

describe("Sends maken in de webkluis", () => {
  it("versleutelt zoals de clients en geeft een werkende link terug", async () => {
    const { decryptSend, encryptNewSend } = await import("./send");
    const { importSymmetricKey } = await import("./crypto");
    const userKey = await importSymmetricKey(globalThis.crypto.getRandomValues(new Uint8Array(64)));
    const body = await encryptNewSend(
      { name: "Wifi", text: "geheim", hidden: true, password: "pw", maxAccessCount: 2, deleteInDays: 7, hideEmail: false },
      userKey,
      new Date("2026-12-01T00:00:00Z"),
    );
    expect(body.deletionDate).toBe("2026-12-08T00:00:00.000Z");
    expect(body.authType).toBe(1);
    const raw = {
      id: "s1",
      accessId: "AbCdEfGhIjKlMnOpQrStUv",
      type: 0,
      name: body.name as string,
      notes: null,
      text: body.text as { text: string; hidden: boolean },
      key: body.key as string,
      maxAccessCount: 2,
      accessCount: 0,
      password: "x",
      disabled: false,
      hideEmail: false,
      revisionDate: "",
      expirationDate: null,
      deletionDate: body.deletionDate as string,
    };
    const view = await decryptSend(raw, userKey, "https://vaultx.example");
    expect(view.name).toBe("Wifi");
    expect(view.text).toBe("geheim");
    const link = parseSendHash(new URL(view.link).hash)!;
    expect(link.id).toBe("AbCdEfGhIjKlMnOpQrStUv");
    expect(await sendPasswordProof("pw", link.seed)).toBe(body.password);
  });

  it("eenmalig: hoogstens één keer en het VaultX-veld; een uur geldig kan ook", async () => {
    const { encryptNewSend } = await import("./send");
    const { importSymmetricKey } = await import("./crypto");
    const userKey = await importSymmetricKey(globalThis.crypto.getRandomValues(new Uint8Array(64)));
    const input = { name: "Router", text: "x", hidden: true, password: "", maxAccessCount: 5, deleteInDays: 1 / 24, hideEmail: false };
    const body = await encryptNewSend({ ...input, once: true }, userKey, new Date("2026-12-01T00:00:00Z"));
    expect(body.maxAccessCount).toBe(1);
    expect(body.vaultxOnce).toBe(true);
    expect(body.deletionDate).toBe("2026-12-01T01:00:00.000Z");
    const plain = await encryptNewSend(input, userKey);
    expect(plain.maxAccessCount).toBe(5);
    expect("vaultxOnce" in plain).toBe(false);
  });

  it("versleutelt een bestand zodat de ontvanger het met de link kan openen", async () => {
    const { decryptSend, encryptNewSend, encryptSendFile } = await import("./send");
    const { decryptBytes } = await import("./crypto");
    const userKey = await importSymmetricKey(globalThis.crypto.getRandomValues(new Uint8Array(64)));
    const data = new TextEncoder().encode("inhoud van het bestand");
    const body = await encryptNewSend(
      { name: "Rapport", text: "", file: { name: "rapport.pdf", data }, hidden: false, password: "", maxAccessCount: null, deleteInDays: 1, hideEmail: false },
      userKey,
    );
    expect(body.type).toBe(1);
    expect(body.text).toBeNull();
    const enc = await encryptSendFile(body, userKey, data);
    expect(new TextDecoder().decode(enc)).not.toContain("inhoud");
    const raw = {
      id: "s2",
      accessId: "AbCdEfGhIjKlMnOpQrStUv",
      type: 1,
      name: body.name as string,
      notes: null,
      text: null,
      file: { id: "f1", fileName: (body.file as { fileName: string }).fileName, size: String(enc.length), sizeName: "1 KB" },
      key: body.key as string,
      maxAccessCount: null,
      accessCount: 0,
      password: null,
      disabled: false,
      hideEmail: false,
      revisionDate: "",
      expirationDate: null,
      deletionDate: body.deletionDate as string,
    };
    const view = await decryptSend(raw, userKey, "https://vaultx.example");
    expect(view.file).toEqual({ name: "rapport.pdf", sizeName: "1 KB" });
    const link = parseSendHash(new URL(view.link).hash)!;
    const plain = await decryptBytes(enc, await sendKey(link.seed));
    expect(new TextDecoder().decode(plain)).toBe("inhoud van het bestand");
  });
});
