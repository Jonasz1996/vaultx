/// <reference types="node" />
// Wachtzinnen in vaultx-ssh-agent (client-apps 14/12, punt 4): vragen, onthouden, vergeten.
import { generateKeyPairSync } from "node:crypto";
import { describe, expect, it } from "vitest";
import { encodeOpenSsh, publicBlobOf } from "../../frontend/src/vault/sshkeys";
import { MAX_ATTEMPTS, Passphrases, noTerminal, restart } from "./sshvault";

const jwk = generateKeyPairSync("ed25519").privateKey.export({ format: "jwk" }) as JsonWebKey;
const { type, blob } = publicBlobOf(jwk);
const PLAIN = encodeOpenSsh({ type, publicBlob: blob, comment: "", jwk });
// Een PEM-sleutel met wachtzin: node:crypto maakt hem, de agent opent hem met dezelfde wachtzin.
const LOCKED = String(
  generateKeyPairSync("ec", { namedCurve: "P-256" }).privateKey.export({
    type: "pkcs8",
    format: "pem",
    cipher: "aes-256-cbc",
    passphrase: "geheim",
  }),
);

function asker(answers: (string | null)[]) {
  const calls: [string, number][] = [];
  const ask = async (name: string, attempt: number) => {
    calls.push([name, attempt]);
    return answers.shift() ?? null;
  };
  return { ask, calls };
}

describe("Passphrases", () => {
  it("een sleutel zonder wachtzin opent zonder vragen", async () => {
    const a = asker([]);
    const k = await new Passphrases(a.ask).open(PLAIN, "Gewoon");
    expect(k.type).toBe("ssh-ed25519");
    expect(a.calls).toEqual([]);
  });

  it("vraagt opnieuw na een foute wachtzin en onthoudt de geopende sleutel", async () => {
    const a = asker(["fout", "geheim"]);
    const p = new Passphrases(a.ask);
    const k = await p.open(LOCKED, "Server");
    expect(k.type).toBe("ecdsa-sha2-nistp256");
    expect(a.calls).toEqual([
      ["Server", 1],
      ["Server", 2],
    ]);
    // Bij het volgende ophalen niet opnieuw vragen, ook niet als er niet meer gevraagd mag worden.
    p.stopAsking(restart());
    expect((await p.open(LOCKED, "Server")).publicBlob).toEqual(k.publicBlob);
    expect(a.calls).toHaveLength(2);
  });

  it(`Enter slaat over; ${MAX_ATTEMPTS} keer fout ook; die reden blijft bij het volgende ophalen`, async () => {
    const skip = asker([""]);
    const p = new Passphrases(skip.ask);
    await expect(p.open(LOCKED, "A")).rejects.toThrow(/niet ingetypt, dus overgeslagen/);
    await expect(p.open(LOCKED, "A")).rejects.toThrow(/niet ingetypt/);
    expect(skip.calls).toHaveLength(1);

    const bad = asker(["x", "y", "z", "geheim"]);
    await expect(new Passphrases(bad.ask).open(LOCKED, "B")).rejects.toThrow(`de wachtzin klopte ${MAX_ATTEMPTS} keer niet`);
    expect(bad.calls.map((c) => c[1])).toEqual([1, 2, 3]);
  });

  it("zonder terminal of na het starten: niet vragen, met een reden die zegt wat te doen", async () => {
    await expect(new Passphrases().open(LOCKED, "A")).rejects.toThrow(noTerminal());
    const a = asker(["geheim"]);
    const p = new Passphrases(a.ask);
    p.stopAsking(restart());
    await expect(p.open(LOCKED, "A")).rejects.toThrow(restart());
    expect(a.calls).toEqual([]);
  });

  it("vergeet sleutels die niet meer in de kluis staan, en alles bij clear()", async () => {
    const a = asker(["geheim", "geheim"]);
    const p = new Passphrases(a.ask);
    await p.open(LOCKED, "A");
    p.keepOnly([LOCKED, PLAIN]);
    await p.open(LOCKED, "A");
    expect(a.calls).toHaveLength(1);
    p.keepOnly([PLAIN]);
    await p.open(LOCKED, "A");
    expect(a.calls).toHaveLength(2);
    p.clear();
    p.stopAsking(noTerminal());
    await expect(p.open(LOCKED, "A")).rejects.toThrow(noTerminal());
  });
});
