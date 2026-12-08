# Sync met media

VaultX zet af en toe een **versleutelde, alleen-lezen snapshot** van alle kluizen en notities
op **media** (Jonas' media-project). Is VaultX kapot, dan blijft media draaien: daar open je de
snapshot in de viewer (in je browser ontsleuteld), en een nieuwe VaultX kan hem terugzetten.
De Bitwarden-apps en -extensies werken niet met de snapshot; dat hoeft ook niet.

## Instellen

1. In media: een token voor VaultX aanmaken (zie de opdracht voor media).
2. VaultX > *Integraties* > **Sync met media**: URL van media, token en een **wachtzin** (minstens
   12 tekens). Bewaar de wachtzin ook buiten VaultX (bv. in je noodkit of op papier): zonder
   wachtzin kan niemand de snapshot openen, ook jij niet.
3. **Opslaan** stuurt meteen een eerste snapshot en toont het resultaat onder het formulier (gelukt,
   of mislukt met de fout van media); de kaart *Snapshots op media* eronder volgt zonder herladen.
   Daarna: *Nu naar media sturen* (op die kaart) of wachten: elke `VAULTX_MEDIA_SYNC_INTERVAL_HOURS`
   (standaard 6) gaat er een nieuwe snapshot heen, door één node tegelijk. `0` = enkel met de knop.
   Ook een mislukte poging met de knop staat in de status (*Laatste fout*).
4. De plugin *Sync met media* (Instellingen > Plugins) zet alles uit zonder iets te wissen.

## Wat zit erin, en wat niet

- Gebruikers, organisaties, teams, lidmaatschappen, kluisaccounts (met de **versleutelde** user
  key en KDF-instellingen), mappen, items met versies en bijlagen, gedeelde kluizen, notities met
  versies en bijlagen, de [Configs-kluis](configs-kluis.md) met versies, noodtoegang,
  beveiligingssleutels.
- Niet: Sends, aangemelde apparaten, sessies, NPM/Authentik-configuratie (daarvoor is er de
  config-back-up), audit.
- De kluisinhoud is al end-to-end versleuteld; daarbovenop gaat de hele snapshot door
  AES-256-GCM met een sleutel uit de wachtzin (PBKDF2-SHA256, 600 000 iteraties). Media ziet
  enkel de kop: tijdstip, instantie, VaultX-versie, schema en aantallen.

Formaat: `VXSNAP1\n<kop als JSON>\n<AES-GCM(gzip(JSON))>`, met de kop als additional data.

## Bewaking

- Mislukt een geplande snapshot, dan stuurt VaultX een ntfy-melding (plugin *Meldingen (ntfy)*,
  [ntfy.md](ntfy.md)) en toont het dashboard een waarschuwing tot de volgende snapshot lukt; dan
  volgt *Opgelost*.
- Ook als er langer dan twee intervallen (+1 uur) geen snapshot lukte, toont het dashboard een waarschuwing.
- `python -m app.cli doctor` (en `GET /api/v1/health/details`) geeft dan *LET OP* `media-sync`,
  nooit een fout: de node blijft gewoon verkeer krijgen.
- `/api/v1/metrics`: `vaultx_media_sync_ok` (1 gelukt, 0 mislukt, -1 nog geen poging) en
  `vaultx_media_sync_last_success_timestamp_seconds`.
- `GET /api/v1/media-sync/status?remote=false` geeft dezelfde stand zonder media te contacteren.
- Grootte: de Integraties-kaart toont de grootte van de laatste snapshot, de metrics
  `vaultx_media_sync_last_size_bytes`. Boven `VAULTX_MEDIA_SYNC_WARN_MB` (standaard 200, 0 = nooit)
  geven het dashboard en `doctor` een waarschuwing: meestal groeien de bijlagen. Een snapshot met
  5000 items duurt in de tests enkele seconden.

### Werkt de snapshot echt? `media-verify`

`python -m app.cli media-verify [--id <id>] [--json]` haalt de nieuwste (of gekozen) snapshot van
media, opent hem met de wachtzin van deze VaultX, controleert of kop en inhoud overeenkomen en legt
schema en aantallen (kluizen, items, notities) naast de live database. Er verandert niets; de uitkomst
komt in de audit (`media_sync.verify`) en daarmee in:

- `doctor`: *OK* "Snapshot gecontroleerd … geleden", *LET OP* als de controle mislukte of iets vond
  (ander schema, veel minder items dan live, te oud), *INFO* als er nog nooit gecontroleerd is;
- het dashboard (waarschuwing als de snapshot niet te openen was);
- de metrics `vaultx_media_sync_verify_ok` (1/0/-1) en `vaultx_media_sync_last_verify_timestamp_seconds`;
- *Integraties* > *Sync met media*: wanneer de laatste controle was en hoe ze afliep (*snapshot werkt*,
  *met opmerkingen*, *controle mislukt* met de fout, *controle te oud* na 2 dagen, *nooit
  gecontroleerd*). De knop **Nu controleren** doet hetzelfde als `media-verify` en toont elke
  bevinding (`POST /api/v1/media-sync/verify`, enkel beheerders, zelfde antwoord als `media-verify --json`).

Dagelijks met de timer (op één node volstaat):

```
cp /opt/vaultx/deploy/debian/vaultx-media-verify.service /opt/vaultx/deploy/debian/vaultx-media-verify.timer /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now vaultx-media-verify.timer
systemctl start vaultx-media-verify.service && journalctl -u vaultx-media-verify -n 20
```

Is de laatste gelukte controle ouder dan 2 dagen, dan zegt `doctor` *let op* (de timer is
stilgevallen of draait op geen enkele node).

## Bekijken als VaultX plat ligt

Open de viewer op media (bv. `https://media.jbogaert.be/vaultx/`), *Laatste snapshot van media
laden* (of een snapshotbestand kiezen), wachtzin, kies je account, master password. Je ziet je
items (wachtwoord tonen/kopiëren, TOTP-code), notities, configs (tekst kopiëren of downloaden) en
bijlagen (downloaden). Alles gebeurt in je browser; *Vergrendelen* wist de sleutels.

De viewer is één HTML-bestand dat VaultX bij elke push meestuurt; je kan hem ook downloaden bij
*Integraties* (*Viewer downloaden*) en lokaal openen met een snapshotbestand.
Notities toont hij met dezelfde opmaak als *Notities* in VaultX (callouts, taken, voetnoten,
links tussen notities, ```` ```tasks ```` en ```` ```dataview ````), alleen lezen; *Broncode* toont de
platte tekst. Afbeeldingen uit de bijlagen (`![[schema.png]]`) staan in de notitie (in je browser
ontsleuteld), een link naar een andere bijlage downloadt ze. Wiskunde en code-kleuren blijven
broncode (KaTeX en highlight.js zijn te groot voor elke snapshot).

**Zoeken** kijkt bij notities en configs ook in de inhoud: onder elke treffer staat de eerste regel
waar het woord voorkomt (*regel 12: …*, met *(+2)* als het op meer regels staat), en het geopende
bestand toont elke treffer gemarkeerd, de eerste in beeld. De renderer staat in `backend/app/static/vendor/vaultx-markdown.iife.js`, gebouwd
met `npm run viewer-md` in `frontend/`; CI controleert dat hij bij de code past.

## Terugzetten in een nieuwe VaultX

Het hele verhaal (cluster opnieuw, beheerder, terugzetten, apps opnieuw aanmelden) staat in
[runbook-herstel-media.md](runbook-herstel-media.md).

Enkel in een **lege** kluis (nog geen kluisaccounts): VaultX overschrijft nooit iets.
Gebruikers, organisaties en teams die er al zijn (zelfde e-mailadres of slug) worden hergebruikt.
De nieuwe VaultX moet hetzelfde databaseschema hebben als de snapshot (staat in de kop); zet dus
eerst die versie neer met ClusterForge.

- Webinterface (beheerder): *Integraties* > *Snapshots op media* > *Terugzetten in deze VaultX…*,
  kies een snapshot (VaultX toont de onversleutelde kop: datum, instantie, VaultX-versie, schema en
  aantallen; past het schema niet, dan kan je niet terugzetten) en typ `TERUGZETTEN`. Dat blok verschijnt enkel zolang er nog geen enkele kluis
  is. De kop apart: `GET /api/v1/media-sync/snapshots/<id>/header`. Of via de API: `POST /api/v1/media-sync/restore` met `{"snapshot": "<id>", "confirm": "TERUGZETTEN"}`.
- CLI op een node: `python -m app.cli media-restore` (nieuwste op media), `--id <id>`, of
  `--file snapshot.vxsnap` als media niet bereikbaar is.

Daarna log je in met hetzelfde e-mailadres en master password; de Bitwarden-apps synchroniseren
opnieuw. Tweestapsverificatie van de kluis werkt enkel als de nieuwe VaultX dezelfde
`VAULTX_SECRET_KEY` heeft; anders eerst `python -m app.cli reset-vault-2fa <e-mail>`.

De hele weg (snapshot van VaultX A, lege VaultX B, terugzetten in de webinterface, kluis weer open)
draait in CI als `e2e/media_restore_e2e.py`, met een nep-media die het protocol hieronder volgt.

Een snapshot als bestand bewaren zonder media: `python -m app.cli media-push --no-upload --out
/root/vaultx.vxsnap`.

## Protocol met media

Alles onder `<media>/api/vaultx-sync/v1`, met `Authorization: Bearer <token>`:

| Methode | Pad | Wat |
|---------|-----|-----|
| `PUT` | `/snapshots/{id}` | Snapshot opladen (`application/octet-stream`); `id` = `JJJJMMDDTHHMMSSZ`; headers `X-VaultX-Sha256`, `X-VaultX-Created-At`, `X-VaultX-Instance`. Antwoord `201` |
| `GET` | `/snapshots` | `{"snapshots": [{"id", "size", "sha256", "created_at", "instance"}]}`, nieuwste eerst |
| `GET` | `/snapshots/{id}` of `/snapshots/latest` | De blob |
| `PUT` | `/viewer` | De viewer (`text/html`); media serveert hem voor ingelogde gebruikers |
| `DELETE` | `/snapshots/{id}` | Oude snapshot weg (bewaarbeleid van VaultX, zie hieronder); `204`, `404` als hij al weg is, `409` voor de nieuwste. Kent media dit nog niet (`405`/`501`), dan slaat VaultX het opruimen over |

De volledige opdracht voor media staat in het projectbestand
`vaultx/media-sync/opdracht-voor-media.md`.

## Bewaren op media

Na elke gelukte push ruimt VaultX op media op (backlog 95): het houdt de laatste
`VAULTX_MEDIA_SYNC_KEEP_LAST` (14) snapshots, plus de nieuwste van elke week voor
`VAULTX_MEDIA_SYNC_KEEP_WEEKLY` (12) weken en van elke maand voor `VAULTX_MEDIA_SYNC_KEEP_MONTHLY`
(12) maanden, en verwijdert de rest met `DELETE /snapshots/{id}`. De nieuwste blijft altijd staan.
`KEEP_LAST=0` zet het opruimen uit. Een fout bij het opruimen laat de push gewoon slagen; de audit
(`media_sync.push`) zegt hoeveel er weg zijn (`pruned`, met de ids in `pruned_ids`) of dat media
`DELETE` nog niet kent (`prune_unsupported`).

*Integraties* > *Snapshots op media* toont wat de laatste push opruimde en, uitgeklapt, de nieuwste
20 snapshots met hun grootte en waarom elk blijft: **laatste** (bij de laatste `KEEP_LAST`),
**week** (de nieuwste van zijn week) en/of **maand** (de nieuwste van zijn maand). Een snapshot
zonder reden gaat weg bij de volgende push (bv. nadat je het beleid verkleinde). Dezelfde
informatie geeft `GET /api/v1/media-sync/status`: `retention`, `snapshot_count` en per snapshot
`kept`.
