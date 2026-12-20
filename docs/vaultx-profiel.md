# VaultX-profiel: bladwijzers en instellingen syncen (plugin `vaultx-profiel`)

Met het VaultX-profiel houdt VaultX Invuller (vanaf 0.5.0) je **bladwijzers** en de
**instellingen van de extensie** gelijk tussen al je browsers: Chrome, Edge, Chromium en
Firefox (ook LibreWolf en Zen). VaultX is de bron; je wachtwoorden zaten er al in.

Geen eigen Chromium-versie nodig: het is gewoon de extensie.

## Aanzetten

1. In VaultX: **Instellingen > Plugins > VaultX-profiel** staat standaard aan.
2. Per browser: klik op het VaultX-icoon → **VaultX-profiel** → vink
   **Bladwijzers en instellingen syncen met VaultX** aan.

De eerste keer voegt de extensie samen wat er al in VaultX staat en wat in deze browser staat
(niets gaat verloren, dubbele bladwijzers komen er maar één keer in). Daarna synct ze om de vijf
minuten en een halve minuut na elke wijziging aan je bladwijzers.

## Wat er meegaat

| Wat | Hoe |
|-----|-----|
| Bladwijzerbalk, andere bladwijzers, mobiele bladwijzers, met alle mappen en de volgorde | Drieweg samengevoegd (zie hieronder) |
| Bladwijzermenu van Firefox | Gaat mee tussen Firefox-browsers; Chrome heeft geen menu en laat het ongemoeid |
| Scheidingslijnen en slimme mappen (`place:`) van Firefox | Chrome kan ze niet tonen; ze blijven in VaultX staan voor je Firefox-browsers |
| Instellingen van de extensie (automatisch invullen, Enter, meldingen) | Per instelling wint de laatste wijziging |
| Je keuze per site (welk item de extensie invult als er meerdere passen) | Idem |

Niet: geschiedenis, open tabbladen, andere extensies, wachtwoorden die de browser zelf bewaart
of instellingen van de browser zelf (startpagina, zoekmachine). Extensies mogen die niet lezen
of schrijven; voor een vooraf ingerichte browser doe je dat met policies (zie onderaan).

Chrome kan sinds 2025 twee bladwijzerbalken hebben: in je Google-account en enkel op dit toestel.
De extensie synct de map waar Chrome nieuwe bladwijzers in zet (die van je account als je
aangemeld bent) en laat de andere staan.

Wil je de bladwijzerbalk ook in **Links** zien en bewerken, zet dan per browser *Bladwijzerbalk in Links*
aan (plugin `links-bladwijzerbalk`, zie [links.md](links.md#bladwijzerbalk-in-links-plugin-links-bladwijzerbalk-experimenteel)).
Het profiel synct de balk dan niet meer; de rest blijft versleuteld in het profiel.

## Versleuteling

De extensie maakt van je bladwijzers JSON, comprimeert die (gzip) en versleutelt het met de
**user key van je kluis**, net als een kluisitem (AES-256-CBC + HMAC-SHA256, EncString type 2).
VaultX bewaart enkel die blob, het versienummer, de grootte en welk apparaat ze schreef. Wie de
database of een back-up heeft, ziet je bladwijzers niet.

## Samenvoegen

Elke browser onthoudt wat hij de vorige keer met VaultX afsprak (de basis). Per map:

- een bladwijzer of map blijft als beide kanten hem hebben, of als één kant hem toevoegde;
- wat één kant weghaalde en de andere niet aanraakte, verdwijnt overal;
- de volgorde komt van VaultX, behalve als VaultX in die map niets veranderde: dan wint de
  volgorde van deze browser. Een nieuwe bladwijzer komt na zijn buur.

Een hernoemde bladwijzer of een bladwijzer naar een andere map is "weg + nieuw". Schrijven twee
browsers tegelijk, dan weigert VaultX de tweede (409) en voegt die opnieuw samen met de nieuwste
versie: er gaat geen wijziging verloren.

**Grote verwijderingen** wachten op jou: zou deze browser minstens 20 bladwijzers en meer dan de
helft weghalen in VaultX (bv. een leeg of nieuw profiel), dan vraagt het popupvenster eerst
**Toch doorvoeren** of **Terughalen uit VaultX**.

## Vorige versies

VaultX bewaart de laatste 20 versies (`VAULTX_PROFILE_KEEP`). In het popupvenster →
**Vorige versies** → **Terugzetten** maakt van een oude versie de nieuwste, in deze browser
meteen en in je andere browsers bij hun volgende ronde.

## Instellingen in VaultX

| Env | Standaard | Wat |
|-----|-----------|-----|
| `VAULTX_PROFILE_KEEP` | 20 | Zoveel versies per onderdeel blijven bewaard |
| `VAULTX_PROFILE_MAX_KB` | 900 | Maximale grootte van één versleutelde versie; hou ze onder `client_max_body_size` van nginx (1 MB). Gecomprimeerd past daar ruim 10.000 bladwijzers in |

API (met het kluistoken van de extensie, zoals de Bitwarden-API): `GET /api/vaultx/profile`,
`PUT /api/vaultx/profile/{bladwijzers|instellingen}` met `{ data, base_revision }`,
`GET /api/vaultx/profile/{onderdeel}/versions[/{revisie}]`. Met de plugin uit: 404, en de
extensie toont dat in het popupvenster.

## Een vooraf ingerichte browser (policies)

Voor een browser die je zelf uitrolt (zoals de latere media-plugin **Browser**, een Chromium in
een container) kan een beheerder de extensie vooraf instellen. De sleutels staan in
`extension/managed_schema.json`: `server`, `email`, `autofill`, `autoEnter`, `notices`,
`profileSync`, en vanaf 0.6.0 `language`, `theme`, `lockAfter`, `lockAction`, `clearClipboard`,
`showIcons`, `showCardsOnTab`, `showIdentitiesOnTab`, vanaf 0.7.0 `askAdd`, `askUpdate`,
`badgeCount`, `contextMenu`, vanaf 0.8.0 `passkeys` en vanaf 0.9.0 `askInPage`. Wat een policy zet, ligt vast in het
popupvenster.

Chromium/Chrome/Edge op Linux, bv. `/etc/chromium/policies/managed/vaultx.json`
(Chrome: `/etc/opt/chrome/policies/managed/`, Edge: `/etc/opt/edge/policies/managed/`):

```json
{
  "3rdparty": {
    "extensions": {
      "<id van de extensie>": {
        "server": "https://vaultx.example.be",
        "email": "jij@example.be",
        "profileSync": true
      }
    }
  }
}
```

Het id staat op `chrome://extensions` (Ontwikkelaarsmodus). Een uitgepakte extensie houdt
hetzelfde id zolang ze uit dezelfde map laadt; in een container is dat een vaste map
(`chromium --load-extension=/opt/vaultx-invuller`).

Firefox, LibreWolf en Zen: `policies.json` (bv. `/etc/firefox/policies/policies.json`):

```json
{
  "policies": {
    "3rdparty": {
      "Extensions": {
        "vaultx-invuller@vaultx.local": {
          "server": "https://vaultx.example.be",
          "profileSync": true
        }
      }
    }
  }
}
```

Aanmelden blijft een mens: de eerste keer met je master password, daarna ontgrendelt de
extensie met Authentik (zie [invuller.md](invuller.md)). Er staat nergens een master password
of sleutel in een policy. Hou het profiel van de browser in de container op een volume, dan
blijft de aanmelding staan.
