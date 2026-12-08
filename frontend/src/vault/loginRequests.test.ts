import { describe, expect, it } from "vitest";
import { minutesLeft, openRequests, requestPhrase, type LoginRequest } from "./loginRequests";

// Dezelfde publieke sleutel als de testvector van Bitwarden in fingerprint.test.ts. Bij een aanmeldaanvraag
// is het e-mailadres (kleine letters) de "fingerprint material" in plaats van het gebruikers-id; de
// verwachte zin komt van de onafhankelijke Python-berekening in backend/tests/bw_crypto.py.
const BW_KEY =
  "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAuyYs8W7NWf0Zv35Ueco93730dtRKi4Jhc6Snar+86drE+ruSfaCWMcbgsAoAj2Pm6KAz" +
  "aJrTIVCqBERQ23OncpzjfcGAeyf+v3w/gSw/EjihMJ4AG5ICY4hLFYcGdgwa+7is+TVO0i6PEWjKQa3l2+mQo2XY7pg2ngHDMssV4gxSqq+qoBX3" +
  "+FBhewCYdOV+3cebwsAzz7HwoFTxKViwNW8crbHonhZPhZgfIAzEkzo5MvzQg5azhLKW6vuPfaOQFC5HqPykVnh8OPzO0uzUi3+97CguAu4N2Cgw" +
  "VYXltZuw2fGamdVw3kjbxQPbOE1tL0j7gyTwYKkfUl2m8gMh1QIDAQAB";

const req = (id: string, minutesAgo: number, now: number): LoginRequest => ({
  id,
  publicKey: BW_KEY,
  requestDeviceType: "Android",
  requestIpAddress: "192.168.1.20",
  creationDate: new Date(now - minutesAgo * 60_000).toISOString(),
});

describe("inloggen met apparaat in de webkluis (backlog 195)", () => {
  it("toont dezelfde vingerafdrukzin als het nieuwe toestel", async () => {
    expect(await requestPhrase("Jonas@Example.com ", BW_KEY)).toBe("countless-clutch-vowel-engaging-saturday");
    expect(await requestPhrase("piet@example.com", BW_KEY)).not.toBe("countless-clutch-vowel-engaging-saturday");
  });

  it("telt de 15 minuten af en laat verlopen aanvragen weg, nieuwste eerst", () => {
    const now = Date.UTC(2026, 11, 9, 10, 0, 0);
    expect(minutesLeft(req("a", 0, now).creationDate, now)).toBe(15);
    expect(minutesLeft(req("a", 14.5, now).creationDate, now)).toBe(1);
    expect(minutesLeft(req("a", 15, now).creationDate, now)).toBe(0);
    const list = [req("oud", 10, now), req("verlopen", 16, now), req("nieuw", 1, now)];
    expect(openRequests(list, now).map((r) => r.id)).toEqual(["nieuw", "oud"]);
  });
});
