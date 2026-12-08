# Meldingen via ntfy

VaultX stuurt meldingen naar je gsm via [ntfy](https://ntfy.sh): standaard naar de centrale ntfy
die ClusterForge draait (cluster *Mailrelay*, `http://192.168.109.10`, op de gsm
`https://ntfy.jbogaert.be`), topic `vaultx`. Het is een plugin (`ntfy`, *Instellingen > Plugins*):
uit = VaultX stuurt niets en het blok verdwijnt van *Integraties*.

## Instellen

VaultX leest, de eerste die gezet is wint:

| Wat | Integraties > Meldingen (ntfy) | Omgeving (ClusterForge) | Leeg |
|-----|-------------------------------|--------------------------|------|
| Server | *Server* | `NTFY_URL` of `VAULTX_NTFY_URL` | `http://192.168.109.10` |
| Token | *Access token* (verborgen) | `NTFY_TOKEN` of `VAULTX_NTFY_TOKEN` | **melden uit** |
| Topic | *Topic* | `NTFY_TOPIC` of `VAULTX_NTFY_TOPIC` | `vaultx` |
| Minimale prioriteit | *Minimale prioriteit* | `VAULTX_NTFY_MIN_PRIORITY` | 3 (standaard) |

- **Token**: het schrijf-token van het app-account `app-vaultx` op de centrale ntfy. Dat mag enkel
  schrijven op `vaultx` en `vaultx-*` (de server weigert al de rest). Het token komt via
  ClusterForge in de omgeving, nooit in chat, git of een log. Zonder token stuurt VaultX niets.
- **Oude stijl**: een volledige topic-URL zoals `https://ntfy.sh/mijn-geheim-topic` (zonder topic
  ernaast) werkt nog, ook zonder token.
- **Voorrang**: een waarde in *Integraties* wint van de omgeving. Staat daar nog een oude waarde
  (bv. de vroegere ntfy op `192.168.105.172:8093`), klik dan *Wissen*: `doctor` waarschuwt
  daarvoor (*Integraties overschrijft NTFY_URL*).
- **Testen**: *Testmelding sturen* op *Integraties* (met wat in het formulier staat, of anders de
  bewaarde waarden), of op een node: `python -m app.cli ntfy-test`.

## Regels

- **Standalone**: ligt ntfy plat of ontbreekt het token, dan werkt VaultX gewoon verder. Een melding
  wacht hoogstens 5 seconden en laat nooit een request of achtergrondtaak falen. Wat niet weg kon,
  gaat in een wachtrij en wordt opnieuw geprobeerd (na 1, 2, 5, 15, 30 minuten en dan elk uur),
  hoogstens een dag lang; zo'n melding krijgt *(Vertraagd: eigenlijk van ...)* erbij.
- **Geen ruis**: dezelfde melding hoogstens één keer per uur, over alle nodes heen. De volgende zegt
  hoe vaak het intussen nog gebeurde. Een probleem meldt VaultX één keer (opnieuw als het erger
  wordt) en daarna één keer **Opgelost** als het weg is.
- **Prioriteiten**: 5 dringend (dienst plat, dataverlies, beveiliging; mag 's nachts lawaai maken),
  4 hoog (vandaag bekijken), 3 standaard (info), 2 en 1 laag. Lager dan de minimale prioriteit gaat
  niet weg; *Opgelost* wel als het probleem zelf gemeld werd.
- **Click**: elke melding opent de juiste pagina in VaultX (`VAULTX_PUBLIC_URL`).
- **Geen geheimen of persoonsgegevens**: meldingen staan 72 uur in de cache van ntfy en gaan via de
  gsm. Er staat in wat er gebeurde, nooit wie, vanaf welk IP-adres of met welke browser; dat staat
  in de auditlog achter de Click-link. VaultX haalt e-mailadressen en tokens er voor de zekerheid
  nog eens uit.

## Wat VaultX meldt

| Melding | Prioriteit | Wanneer | Click |
|---------|------------|---------|-------|
| Login zonder Authentik van buitenaf | 4 | een geslaagde login met VaultX-wachtwoord + tweede stap van buitenaf; per account en toestel 1× per uur | Auditlog (`auth.login`) |
| Aanmeldpogingen van buitenaf geblokkeerd | 4 | te veel mislukte logins vanaf één adres van buitenaf | Auditlog (mislukt) |
| Aanmeldpogingen op de kluis geblokkeerd | 4 | te veel mislukte aanmeldingen van Bitwarden-apps vanaf één adres | Auditlog (mislukt) |
| Account vergrendeld / Kluis vergrendeld | 4 | te veel foute wachtwoorden of codes na elkaar | Auditlog (mislukt) |
| Nieuw toestel bij een kluis | 4 | een app, extensie of CLI meldt zich voor het eerst aan (enkel het soort toestel) | Mijn kluis > Apps, apparaten en beveiliging |
| Noodtoegang aangevraagd | 4 | iemand vraagt noodtoegang; zonder weigeren krijgt die na de wachttijd toegang | Webkluis |
| Noodtoegang gaat open / is open (+ Opgelost) | 4, of 5 bij overnemen | plugin *Verloopoverzicht*: 1 dag voor de wachttijd om is en als ze om is; enkel voor de kluis van een instantiebeheerder | Webkluis |
| Gelekt wachtwoord in je kluis (+ Opgelost) | 4 | plugin *Wachtwoordgezondheid*: de (dagelijkse) controle in de webkluis vindt een item dat de vorige keer nog niet gelekt was; enkel aantallen, geen namen; enkel voor de kluis van een instantiebeheerder | Webkluis |
| Eenmalige link geopend | 3 | een eenmalige Send werd geopend (de inhoud is nu van de server gewist); geen naam of inhoud | Webkluis |
| Back-up niet terug te zetten (+ Opgelost) | 4 | `verify-backup` (de dagelijkse timer) vindt een fout | Dashboard |
| Sync met media mislukt (+ Opgelost) | 4 | een geplande snapshot naar media mislukt | Integraties |
| SSO-plugin werkt niet (+ Opgelost) | 4 | de dagelijkse controle van een uitgerolde SSO-plugin | SSO > SSO-plugins |
| Nieuwe versie van een SSO-plugin | 3 | een nieuwere versie is klaar om uit te rollen | SSO > SSO-plugins |
| ... verloopt / ... verlopen (+ Opgelost) | 3, 4 of 5 | plugin *Verloopoverzicht*: 30, 7 en 1 dag vooraf en als het verlopen is (certificaten, Authentik-token, API-sleutels, kluisitems); zie [verloopoverzicht.md](verloopoverzicht.md) | de pagina van wat verloopt |

**Het dashboard bewaken**: elke 5 minuten bekijkt één node de waarschuwingen van het dashboard en
meldt een nieuwe als probleem, met *Opgelost* zodra ze weg is. Waarschuwingen van een plugin die
uit staat, tellen niet.

| Waarschuwing | Prioriteit |
|--------------|------------|
| App niet meer achter Authentik / bereikbaar zonder Authentik | 5 |
| LDAP-outpost antwoordt niet | 4 |
| App niet bereikbaar of geeft fouten | 4 |
| Certificaat verloopt (niet als de plugin *Verloopoverzicht* aan staat: die meldt het met 30/14, 7 en 1 dag vooraf) | 4 |
| Sync met media: let op (mislukt, achter, te groot, controle mislukt) | 4 |
| Nachtelijke config-export mislukt | 4 |
| Toegangsaanvraag wacht | 3 |

## Controleren

- `python -m app.cli doctor` (en `GET /api/v1/health/details`) toont `ntfy`: waarheen (topic,
  server, met of zonder token), of ntfy bereikbaar is (`/v1/health`), of *Integraties* de omgeving
  overschrijft en hoeveel meldingen in de wachtrij staan. Enkel *INFO*, *OK* of *LET OP*, nooit een
  fout.
- `python -m app.cli ntfy-test`: een testmelding vanaf de node zelf.
- In de database: `ntfy_states` (welke melding wanneer, welke problemen open staan; geen
  persoonsgegevens, enkel soort plus id of hash) en `ntfy_outbox` (de wachtrij).
