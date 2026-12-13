# Meldingen via ntfy

VaultX stuurt meldingen naar je gsm via [ntfy](https://ntfy.sh): naar de server die je instelt
(onder ClusterForge zet die `NTFY_URL` naar zijn centrale ntfy, bv. `http://ntfy.lan`, op de gsm
`https://ntfy.example.com`), topic `vaultx`. Het is een plugin (`ntfy`, *Instellingen > Plugins*):
uit = VaultX stuurt niets en het blok verdwijnt van *Integraties*.

## Instellen

VaultX leest, de eerste die gezet is wint:

| Wat | Integraties > Meldingen (ntfy) | Omgeving (ClusterForge) | Leeg |
|-----|-------------------------------|--------------------------|------|
| Server | *Server* | `NTFY_URL` of `VAULTX_NTFY_URL` | **melden uit** |
| Token | *Access token* (verborgen) | `NTFY_TOKEN` of `VAULTX_NTFY_TOKEN` | **melden uit** |
| Topic | *Topic* | `NTFY_TOPIC` of `VAULTX_NTFY_TOPIC` | `vaultx` |
| Minimale prioriteit | *Minimale prioriteit* | `VAULTX_NTFY_MIN_PRIORITY` | 2 (info) |
| Melding bij een volledige export | *Melding bij een volledige export* | `VAULTX_NTFY_EXPORTS` | aan |
| Ook infra melden | *Ook infra melden (zonder ClusterForge)* | `VAULTX_NTFY_INFRA` | uit: infra meldt ClusterForge |

- **Token**: het schrijf-token van het app-account `app-vaultx` op de centrale ntfy. Dat mag enkel
  schrijven op `vaultx` en `vaultx-*` (de server weigert al de rest). Het token komt via
  ClusterForge in de omgeving, nooit in chat, git of een log. Zonder token stuurt VaultX niets.
- **Oude stijl**: een volledige topic-URL zoals `https://ntfy.sh/mijn-geheim-topic` (zonder topic
  ernaast) werkt nog, ook zonder token.
- **Voorrang**: een waarde in *Integraties* wint van de omgeving. Staat daar nog een oude waarde
  (bv. de vroegere ntfy op `192.168.1.172:8093`), klik dan *Wissen*: `doctor` waarschuwt
  daarvoor (*Integraties overschrijft NTFY_URL*).
- **Testen**: *Testmelding sturen* op *Integraties* (met wat in het formulier staat, of anders de
  bewaarde waarden), of op een node: `python -m app.cli ntfy-test`.

## Het centrale meldingsysteem (afspraken 8/12)

Alle eigen applicaties melden via de centrale ntfy op het Mailrelay-cluster, één kanaal (topic) per
applicatie; media toont alles samen, zodat in één oogopslag te zien is of er ergens iets brandt.

1. **Rolverdeling, niets overlappend.** ClusterForge meldt **alle infra** (dienst up/down, schijf,
   back-ups, certificaten, updates, databasereplica's) naar het kanaal van de betreffende app (VaultX
   plat gaat dus naar `vaultx`, maar komt van ClusterForge). Een app meldt **enkel eigen functionele
   zaken**.
2. **Problemen in plaats van een berichtenstroom.** Elke melding heeft een vaste **probleem-ID**;
   een *Opgelost* met dezelfde ID sluit hem. Herhalingen worden gebundeld.
3. **Vaste prioriteitentabel**, voor alle apps dezelfde:

   | Prioriteit | Betekenis | Op de gsm |
   |-----------:|-----------|-----------|
   | 5 | dienst plat / dataverlies | ook 's nachts geluid |
   | 4 | degraded / back-up mislukt | hoog |
   | 3 | waarschuwing | standaard |
   | 2 | info | stil |
   | 1 | gelukt / ruis (bv. "back-up gelukt") | enkel in de lijst |

4. **Vangnet**: ligt media plat, dan stuurt ClusterForge dat ook via mail (relay); ClusterForge
   bewaakt ook ntfy zelf.

### Hoe VaultX dat doet

- **Probleem-ID** = het ntfy-veld `sequence_id`: `vaultx-<soort>-<hash>` (bv.
  `vaultx-sso-plugin-3f9a0c1b2d4e`), letters, cijfers en `-`, hoogstens 64 tekens. Dezelfde zaak geeft
  altijd dezelfde ID, op elke node en na een herstart; er staat geen naam of e-mailadres in. Hij
  staat ook onderaan de tekst (*Probleem-ID: ...*). ntfy 2.16 of nieuwer vervangt op de gsm de
  vorige melding met dezelfde ID; een oudere ntfy negeert het veld gewoon.
- **Tags** voor het centrale overzicht: `probleem` (opent of verergert een probleem), `opgelost`
  (sluit het, zelfde ID) of `melding` (een gebeurtenis zonder einde, zoals een login van buitenaf).
- **Opgelost**: titel *Opgelost: <titel van het probleem>*, prioriteit 2 (zichtbaar, zonder geluid),
  zelfde ID en Click-link. Komt enkel als het probleem zelf gemeld werd, ook onder de minimale
  prioriteit.
- **Bundelen**: een probleem meldt VaultX één keer, opnieuw enkel als het erger wordt (hogere
  prioriteit) of bij een volgende stap (verloopoverzicht), en nooit vaker dan één keer per uur.
  Dezelfde gebeurtenis hoogstens één keer per uur; de volgende zegt hoe vaak het intussen nog
  gebeurde. Gebeurtenissen van dezelfde soort delen één ID (bv. `vaultx-login-ip-limiet`), zodat
  geblokkeerde pogingen vanaf verschillende adressen elkaar vervangen in plaats van op te stapelen.
- **Infra uit**: wat bij ClusterForge hoort, stuurt VaultX niet (tenzij `VAULTX_NTFY_INFRA` aan
  staat, voor een VaultX zonder ClusterForge). Stond er van vroeger nog zo'n probleem open, dan
  sluit VaultX het één keer met *Opgelost* en "dat meldt ClusterForge", met dezelfde ID.

## Regels

- **Standalone**: ligt ntfy plat of ontbreekt het token, dan werkt VaultX gewoon verder. Een melding
  wacht hoogstens 5 seconden en laat nooit een request of achtergrondtaak falen. Wat niet weg kon,
  gaat in een wachtrij en wordt opnieuw geprobeerd (na 1, 2, 5, 15, 30 minuten en dan elk uur),
  hoogstens een dag lang; zo'n melding krijgt *(Vertraagd: eigenlijk van ...)* erbij en houdt haar
  probleem-ID.
- **Click**: elke melding opent de juiste pagina in VaultX (`VAULTX_PUBLIC_URL`).
- **Geen geheimen of persoonsgegevens**: meldingen staan 72 uur in de cache van ntfy en gaan via de
  gsm. Er staat in wat er gebeurde, nooit wie, vanaf welk IP-adres of met welke browser; dat staat
  in de auditlog achter de Click-link. VaultX haalt e-mailadressen en tokens er voor de zekerheid
  nog eens uit.

## Wat VaultX meldt (kanaal `vaultx`)

Enkel eigen functionele zaken:

| Melding | Prioriteit | Soort | Wanneer | Click |
|---------|-----------:|-------|---------|-------|
| Login zonder Authentik van buitenaf | 3 | melding | een geslaagde login met VaultX-wachtwoord + tweede stap van buitenaf; per account en toestel 1× per uur | Auditlog (`auth.login`) |
| Aanmeldpogingen van buitenaf geblokkeerd | 3 | melding | te veel mislukte logins vanaf één adres van buitenaf | Auditlog (mislukt) |
| Aanmeldpogingen op de kluis geblokkeerd | 3 | melding | te veel mislukte aanmeldingen van Bitwarden-apps vanaf één adres | Auditlog (mislukt) |
| Account vergrendeld / Kluis vergrendeld | 3 | melding | te veel foute wachtwoorden of codes na elkaar | Auditlog (mislukt) |
| Nieuw toestel bij een kluis | 3 | melding | een app, extensie of CLI meldt zich voor het eerst aan (enkel het soort toestel) | Mijn kluis > Apps, apparaten en beveiliging |
| Passkey om een kluis te ontgrendelen gekoppeld | 3 | melding | plugin *Kluis ontgrendelen met een passkey*: iemand koppelt een passkey die een kluis opent zonder master password (niet wie, niet de naam van de passkey) | Mijn kluis > Apps, apparaten en beveiliging |
| Noodtoegang aangevraagd | 3 | melding | iemand vraagt noodtoegang; zonder weigeren krijgt die na de wachttijd toegang | Webkluis |
| Noodtoegang gaat open / is open (+ Opgelost) | 3, dan 4 (5 bij overnemen) | probleem | plugin *Verloopoverzicht*: 1 dag voor de wachttijd om is en als ze om is; enkel voor de kluis van een instantiebeheerder | Webkluis |
| Gelekt wachtwoord in je kluis (+ Opgelost) | 3 | probleem | plugin *Wachtwoordgezondheid*: de (dagelijkse) controle in de webkluis vindt een nieuw gelekt item; enkel aantallen, geen namen; enkel voor de kluis van een instantiebeheerder | Webkluis |
| Sync met media mislukt / let op (+ Opgelost) | 4 | probleem | een snapshot van kluis en notities naar media mislukt, loopt achter, is te groot of de controle mislukt | Integraties |
| SSO-plugin werkt niet (+ Opgelost) | 4 | probleem | de dagelijkse controle van een uitgerolde SSO-plugin | SSO > SSO-plugins |
| SSO-plugin gewijzigd op het toestel (+ Opgelost) | 3 | probleem | bestanden van een SSO-plugin wijken af van de geïnstalleerde bundel (*Nakijken op het toestel*, een uitrol of het rapport van `deploy/sso-plugin-install.sh`); enkel paden | SSO > SSO-plugins |
| Auditlog: keten gebroken (+ Opgelost) | 4 | probleem | de dagelijkse controle van de auditketen vindt een regel die buiten VaultX om gewijzigd of gewist werd; enkel het regelnummer, geen organisatie | Auditlog |
| App niet meer achter Authentik / bereikbaar zonder Authentik (+ Opgelost) | 4 | probleem | VaultX zette Authentik voor een app en die bescherming is weg | Catalogus |
| Toegangsaanvraag wacht (+ Opgelost) | 3 | probleem | iemand vraagt toegang tot een app | Dashboard |
| ... verloopt / ... verlopen (+ Opgelost) | 2, 3, 4 | probleem | plugin *Verloopoverzicht*: 30, 7 en 1 dag vooraf en als het verlopen is (Authentik-token van VaultX, API-sleutels, kluisitems); zie [verloopoverzicht.md](verloopoverzicht.md) | de pagina van wat verloopt |
| Nieuwe versie van een SSO-plugin | 2 | melding | een nieuwere versie is klaar om uit te rollen | SSO > SSO-plugins |
| Hele Configs-kluis geëxporteerd / Alle notities geëxporteerd / Noodkit gemaakt / Kluis geëxporteerd | 3 | melding | iemand exporteert de hele Configs-kluis, alle notities (onversleutelde zip) of de kluis (*Exporteren…*, met *ONVERSLEUTELD* erbij zonder wachtwoord), of maakt een noodkit; enkel aantallen, per account en soort 1× per uur; uit te zetten met *Melding bij een volledige export* | Auditlog (de export) |
| Eenmalige link geopend | 2 | melding | een eenmalige Send werd geopend (de inhoud is nu van de server gewist); geen naam of inhoud | Webkluis |

De problemen uit het dashboard (apps achter Authentik, toegangsaanvragen, sync met media) bekijkt
één node elke 5 minuten; waarschuwingen van een plugin die uit staat, tellen niet.

## Wat ClusterForge meldt (niet VaultX)

Dit stuurt VaultX **niet** (enkel met `VAULTX_NTFY_INFRA`, voor een VaultX zonder ClusterForge):

| Infra | Waarom ClusterForge | In VaultX zichtbaar |
|-------|---------------------|---------------------|
| VaultX zelf plat / een node weg / database of replica | ClusterForge bewaakt de dienst en de nodes | `doctor`, `/api/v1/health` |
| Klok van een node wijkt af (tijdsynchronisatie) | de klok komt van de host | Dashboard, *Systeemstatus* (`doctor` controle `klok`) |
| Back-up (nachtelijke `pg_dump`, `verify-backup`) | de back-upjob draait in ClusterForge | `python -m app.cli verify-backup` |
| Nachtelijke config-export mislukt | back-upjob | Dashboard, *Config-exports* |
| Certificaten van hosts (NPM) en van Authentik | certificaten zijn infra | *Verloopoverzicht* (met "meldt ClusterForge") en Dashboard |
| App niet bereikbaar of geeft fouten | dienst up/down van die app, naar het kanaal van die app | Dashboard, Catalogus |
| LDAP-outpost antwoordt niet | dienst up/down (Authentik) | Dashboard, SSO |
| Schijf, updates | infra | - |

Voor andere projecten die dit overnemen: dezelfde tabel, eigen kanaal, probleem-ID in `sequence_id`
met de naam van de app vooraan, *Opgelost* met dezelfde ID, en de tags `probleem` / `opgelost` /
`melding`.

## Controleren

- `python -m app.cli doctor` (en `GET /api/v1/health/details`) toont `ntfy`: waarheen (topic,
  server, met of zonder token), of ntfy bereikbaar is (`/v1/health`), of *Integraties* de omgeving
  overschrijft en hoeveel meldingen in de wachtrij staan. Enkel *INFO*, *OK* of *LET OP*, nooit een
  fout.
- `python -m app.cli ntfy-test`: een testmelding vanaf de node zelf.
- In de database: `ntfy_states` (welke melding wanneer, welke problemen open staan; geen
  persoonsgegevens, enkel soort plus id of hash) en `ntfy_outbox` (de wachtrij).
