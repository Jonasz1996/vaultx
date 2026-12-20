// VaultX Invuller: waarschuwen als je een wachtwoord uit je kluis intypt op een andere site
// (grote update 18/12, punt 6), zoals Password Alert van Google. Op een nagemaakte site (een
// phishingpagina die er net zo uitziet) vult de Invuller niets in, want de host klopt niet. Typ je
// het wachtwoord dan zelf, dan waarschuwt de Invuller meteen, nog voor je verstuurt als je het veld
// verlaat: "Je typte het wachtwoord van GitHub op githuh-login.com".
//
// - Enkel wat je zelf typte: een wachtwoord dat de Invuller invulde, hoort bij een item voor deze site.
// - Enkel als geen item voor deze site (of een equivalent domein, of ESSO) dat wachtwoord heeft.
// - Niet op VaultX zelf, en niet voor een site die je eerder bevestigde (*Dit is de juiste site*,
//   per site en item onthouden, gaat mee met het VaultX-profiel niet).
// - Vergelijken gebeurt in de achtergrond met de ontgrendelde kluis; niets gaat naar VaultX. Is de
//   kluis vergrendeld, dan geen waarschuwing.
// - Instelling phishWarnings (standaard aan).
//
// Geladen na background.js en bg/gezondheid.js, in dezelfde globale scope.

/* global ext, local, settings, items, candidatesFor, serverUrl, VXMatch, VXHealth, t, handlers,
   showPageNotice, openChangePassword */

/** Dezelfde waarschuwing (site en item) hoogstens eens per 10 minuten. */
const PHISH_REPEAT_MS = 10 * 60 * 1000;
const PHISH_OK_MAX = 500;
const phishShown = new Map(); // "origin|itemId" -> tijd

/** Hoort dit getypte wachtwoord bij een item van een andere site? Geeft het item, of null. */
async function phishMatch(password, url) {
  const pw = String(password || "");
  if (pw.length < 4) return null;
  const all = await items();
  if (!all) return null;
  const { candidates } = await candidatesFor(all, url, "password");
  if (candidates.some((i) => i.password === pw)) return null;
  const others = all.filter((i) => i.password === pw && !candidates.some((c) => c.id === i.id));
  if (!others.length) return null;
  const origin = VXMatch.originOf(url);
  const ok = (await local.get("phishOk")) || [];
  const left = others.filter((i) => !ok.includes(`${origin}|${i.id}`));
  return left[0] || null;
}

/** Het eerste webadres van een item (om er het wachtwoord te wijzigen). */
function firstSite(item) {
  for (const u of item?.uris || []) {
    const uri = typeof u === "string" ? u : u?.uri;
    if (VXHealth.changePasswordUrl(uri)) return uri;
  }
  return null;
}

async function phishCheck(password, sender) {
  try {
    if (!sender?.tab || (await settings()).phishWarnings === false) return;
    // Ook in een iframe (een nagemaakt loginformulier zit vaak in een frame): de waarschuwing komt bovenaan.
    const url = String(sender.url || "");
    if (!/^https?:/i.test(url)) return;
    const server = await serverUrl().catch(() => null);
    if (server && new URL(server).origin === new URL(url).origin) return;
    const item = await phishMatch(password, url);
    if (!item) return;
    const origin = VXMatch.originOf(url);
    const key = `${origin}|${item.id}`;
    if (Date.now() - (phishShown.get(key) || 0) < PHISH_REPEAT_MS) return;
    phishShown.set(key, Date.now());
    const host = new URL(url).host;
    const site = firstSite(item);
    const buttons = [{ action: "trust", label: t("Dit is de juiste site") }];
    if (site) buttons.unshift({ action: "change", label: t("Wachtwoord wijzigen"), primary: true });
    await showPageNotice(sender.tab.id, {
      tone: "danger",
      title: t("Let op: ander adres"),
      text: t("Je typte het wachtwoord van {name} op {host}. Is dit wel de echte site? Op een nagemaakte site is je wachtwoord nu misschien gestolen: wijzig het dan meteen op de echte site.", { name: item.name || t("(zonder naam)"), host }),
      buttons,
    }, {
      change: (s) => openChangePassword(s, site),
      trust: async () => {
        const ok = (await local.get("phishOk")) || [];
        if (!ok.includes(key)) await local.set("phishOk", [...ok, key].slice(-PHISH_OK_MAX));
      },
    });
  } catch {
    /* een waarschuwing mag nooit iets anders breken */
  }
}

Object.assign(handlers, {
  // content script: een zelf getypt wachtwoord (bij het verlaten van het veld)
  "vx-typed-password": (m, sender) => {
    phishCheck(String(m.password || "").slice(0, 2048), sender);
    return { ok: true };
  },
});
