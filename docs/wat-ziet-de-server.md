# Wat ziet de server?

VaultX bewaart drie soorten gegevens:

1. **End-to-end versleuteld**: enkel je browser of app kan het lezen, met je master password. De
   server bewaart versleutelde tekst en kan er niet in kijken of zoeken.
2. **Versleuteld met de sleutel van de server** (`VAULTX_SECRET_KEY`): geheimen die VaultX zelf
   nodig heeft, zoals het token van Authentik. VaultX opent ze wanneer het ze gebruikt.
3. **Gewoon leesbaar**: wat VaultX zelf moet tonen, doorzoeken of nakijken, zoals Links en de
   auditlog.

Daaronder staat per onderdeel wat in welke soort valt, wat er in ntfy-meldingen, logs en back-ups
terechtkomt en wat andere diensten van VaultX te zien krijgen. Wat er gebeurt als iemand de server
overneemt, staat in [runbook-server-overgenomen.md](runbook-server-overgenomen.md#wat-je-dan-nog-beschermt).

## In het kort

| Onderdeel | Hoe bewaard | Wat VaultX wel ziet |
|-----------|-------------|---------------------|
| Kluis: items, mappen, bijlagen, versies (Bitwarden-apps, webkluis, Invuller) | end-to-end | soort item, map, favoriet, prullenbak, archief, datums, grootte van bijlagen en de vorm van een item ([meer](#de-kluis)) |
| SSH-kluis | end-to-end (het zijn kluisitems) | zoals de kluis |
| Gedeelde kluizen | end-to-end, met de sleutel van de organisatie | de naam van de organisatie, wie lid is, wie welke collectie ziet en welk item in welke collectie staat |
| Sends | end-to-end; de sleutel staat enkel in het `#`-deel van de link | soort, grootte, datums, hoe vaak geopend, of er een wachtwoord op staat |
| Noodtoegang | je user key, versleuteld met de publieke sleutel van de vertrouwde persoon | wie wie vertrouwt, de wachttijd, aanvragen |
| Notities (ook Kanban, Excalidraw, bijlagen en versies) | end-to-end: titel, map, tekst, vastgepind, bestandsnamen | aantal, grootte, datums |
| **Gepubliceerde notities** (plugin `notities-publiceren`, standaard uit) | **leesbaar**: de pagina die je browser ervan maakte | titel en tekst van die pagina, hoe vaak geopend |
| Configs-kluis | end-to-end: pad, taal en inhoud samen | aantal, grootte, datums |
| VaultX-profiel (bladwijzers en instellingen van de Invuller) | end-to-end | welk onderdeel, wanneer, welk toestel |
| Ontgrendelen met Authentik (Invuller) | je user key, versleuteld met een sleutel die enkel in de extensie staat | welk toestel |
| **Links**: links, collecties, tags, leesbare kopieën, markeringen, feeds, kapotte links | **leesbaar** | alles: zo kan VaultX erin zoeken en ze nakijken |
| **Auditlog** | **leesbaar** | wie, wat, wanneer, met IP-adres en browser |
| Accounts, teams, apps, NPM, Authentik, SSO | leesbaar | alles behalve de geheimen hieronder |
| Geheimen van de integraties, tweede stap, NPM-wachtwoord | versleuteld met `VAULTX_SECRET_KEY` | VaultX opent ze zelf als het ze nodig heeft |

## End-to-end versleuteld

Je browser of app versleutelt alles met je **user key**, en die user key is zelf versleuteld met een
sleutel uit je master password. Het master password komt nooit op de server: die krijgt een afgeleide
hash en hasht die nog eens (PBKDF2-SHA256, 600.000 iteraties, eigen salt). Versleuteld wordt met
EncString type 2 (AES-256-CBC met HMAC-SHA256), zoals Bitwarden. Daarom zoeken de webkluis, *Notities*
en de *Configs-kluis* in je browser: de server kan dat niet.

### De kluis

Leesbaar voor VaultX:

- per item de soort (login, notitie, kaart, identiteit, SSH-sleutel), de map (enkel het id: de naam is
  versleuteld), favoriet, prullenbak, archief en wanneer het gemaakt en gewijzigd werd. Die heeft
  VaultX nodig om te synchroniseren;
- de **vorm** van een item zoals de Bitwarden-apps het sturen: hoeveel adressen, velden en oude
  wachtwoorden er zijn, hoe een adres vergeleken wordt, of er een TOTP-sleutel of passkey in zit, of
  het master password opnieuw gevraagd wordt, en enkele datums (zoals wanneer het wachtwoord
  veranderde). Nooit een waarde: bij Bitwarden zelf is dat net zo;
- van een bijlage de grootte (naam en inhoud zijn versleuteld);
- in de versiegeschiedenis (50 per item) dezelfde versleutelde gegevens, plus wie het item verving.

Wat je browser of de Invuller VaultX bewust vertelt, altijd met enkel het **id** van een item:

- dat het wachtwoord gelekt is (plugin *Wachtwoordgezondheid*: geen wachtwoord, hash of aantal);
- de vervaldatum (plugin *Verloopoverzicht*);
- op welke host de Invuller het invulde, en of de login daarna mislukte (30 dagen bewaard);
- op *SSO-beheer*: welk item de Invuller voor een app gebruikt.

Zo kan VaultX een item-id aan een site koppelen, maar niet aan een naam, gebruikersnaam of
wachtwoord. Ook leesbaar: je **equivalente domeinen** (plugin *domeinen*, zoals bij Bitwarden) en de
domeinen waarvan de apps een **pictogram** vragen (`/icons/<domein>/icon.png`, zie
[Andere diensten](#wat-andere-diensten-zien)).

### Gedeelde kluizen, Sends en noodtoegang

- **Gedeelde kluizen**: de sleutel van de organisatie is per lid versleuteld met diens publieke
  sleutel; ook de namen van collecties zijn versleuteld. Leesbaar: de naam van de organisatie, de leden
  en teams, wie welke collectie ziet en welk item in welke collectie staat. Bij het bevestigen van een
  lid versleutelt je browser voor een publieke sleutel van de server: vergelijk de
  [vingerafdrukzin](bitwarden.md#gedeelde-kluizen-organisaties-en-collecties).
- **Sends**: naam, notitie, tekst, bestandsnaam en bestand zijn versleuteld. De sleutel staat enkel
  in het `#`-deel van de link, en dat stuurt een browser nooit naar een server (ook niet naar NPM).
  Van een wachtwoord bewaart VaultX enkel een HMAC van het bewijs dat de app ervan afleidt. Leesbaar:
  soort, grootte, verval- en verwijderdatum, hoe vaak geopend (en het maximum), of hij eenmalig of
  uitgeschakeld is en of je e-mailadres verborgen is. Van een eenmalige Send wist VaultX de inhoud
  zodra hij geopend is.
- **Noodtoegang**: je user key, versleuteld met de publieke sleutel van de vertrouwde persoon.
  VaultX geeft die blob pas vrij na de wachttijd of jouw goedkeuring, en kan hem zelf niet openen.

### Notities, Configs-kluis en de rest

- **Notities**: per notitie één EncString met titel, map, tekst en vastgepind; bijlagen met een
  versleutelde naam; versies even versleuteld. Kanban-borden en Excalidraw-tekeningen zijn gewone
  notities (of bijlagen). VaultX Sync voor Obsidian versleutelt op dezelfde manier. Leesbaar:
  revisie, datums en grootte, en 90 dagen lang het id en tijdstip van een definitief verwijderde
  notitie (zodat VaultX Sync die op je andere toestellen ook weghaalt).
  Een notitie die je publiceert (plugin `notities-publiceren`, standaard uit), staat daarnaast als
  leesbare pagina op de server: titel, tekst en afbeeldingen zoals je browser ze klaarmaakte, zonder
  bijlagen, geheimen, eigenschappen of links naar andere notities. Van de link bewaart VaultX enkel een
  hash. Zie [notes.md](notes.md#publiceren).
- **Configs-kluis**: pad, taal en inhoud samen in één EncString, met het id van het bestand erin (de
  server kan twee bestanden dus niet ongemerkt omwisselen). Paden komen nooit in de adresbalk. Zie
  [configs-kluis.md](configs-kluis.md#wat-de-server-ziet).
- **VaultX-profiel**: één versleutelde blob per onderdeel (bladwijzers, instellingen), met de naam
  van het toestel dat hem schreef.
- **Ontgrendelen met Authentik** (Invuller): de user key, versleuteld met een willekeurige sleutel die
  enkel in de extensie staat. Zonder die sleutel is de rij in de database waardeloos.
- **Ontgrendelen met een passkey** (plugin `kluis-passkey`, standaard uit): de user key, versleuteld met
  een sleutel die enkel de passkey kan maken (PRF). VaultX ziet die sleutel nooit, ook niet bij het
  ontgrendelen. Zie [bitwarden.md](bitwarden.md#ontgrendelen-met-een-passkey-plugin-kluis-passkey).
- **Sleutelrotatie**: 7 dagen lang de oude versleutelde waarden, om ongedaan te maken
  ([sleutelrotatie.md](sleutelrotatie.md)). Ook die zijn end-to-end versleuteld.

## Wat VaultX gewoon leest

### Links

Links is een bladwijzerbeheerder zoals Linkwarden, **niet** end-to-end versleuteld: adres, titel,
beschrijving, tags, collecties, de leesbare kopie van een pagina, je markeringen erin (met hun
notities), feeds en de uitkomst van de controle op kapotte links staan leesbaar in de database. Zo zoekt VaultX in de tekst van duizenden
pagina's en haalt het pagina's en feeds zelf op. *Bewaren in Links* in de Invuller stuurt het adres,
de titel en de geselecteerde tekst. Een adres met een token of wachtwoord erin hoort dus in de kluis,
niet in Links. Een collectie die je deelt (plugin `links-delen`, standaard uit), lezen ook de mensen
met de link: titels, adressen, beschrijvingen en tags. Van die link bewaart VaultX enkel een hash. Zie
[links.md](links.md#een-collectie-delen-plugin-links-delen).

### Auditlog

Per regel: tijd, wie (e-mailadres of gebruikersnaam, of *system*), actie, uitkomst, doel (meestal een
id), IP-adres, browser (user-agent), request-ID en details. Details zijn ids, aantallen en hosts:
nooit inhoud, titels, paden of wachtwoorden. Exports en imports staan er met enkel aantallen in.
Standaard bewaart VaultX alles; met `VAULTX_AUDIT_RETENTION_DAYS` (minstens 90) ruimt het oudere regels
op ([audit.md](audit.md#bewaartermijn)).

### Accounts, sessies en toestellen

- **Gebruikers**: naam, e-mailadres, gebruikersnaam en groepen uit Authentik.
- **VaultX-wachtwoord** (inloggen zonder Authentik): het gaat bij het aanmelden door VaultX en wordt
  enkel als Argon2id-hash bewaard. Bij een LDAP-login geeft VaultX het wachtwoord door aan LDAP (een
  bind) en bewaart het niet.
- **Sessies** van de webinterface: een hash van het token, het IP-adres, de browser en of Authentik
  een tweede stap zag.
- **Bitwarden-apps en de Invuller**: naam van het toestel, soort, versie en laatst gezien; refresh
  tokens enkel als SHA-256.
- **Inloggen met apparaat** (plugin): het IP-adres van de aanvraag, om het te tonen aan het toestel
  dat goedkeurt. De user key gaat versleuteld voor het nieuwe toestel.
- **Beveiligingssleutels en passkeys**: de publieke sleutel, de naam en wanneer ze laatst gebruikt
  werden (bij een passkey om te ontgrendelen ook de ingepakte user key hierboven). **API-sleutels**:
  enkel een hash, met het IP-adres van het laatste gebruik.

### Homelab

Catalogus, NPM-koppelingen en hosts (met hun Advanced-config), het journaal van wijzigingen in NPM,
de nachtelijke config-export van NPM en Authentik, SSO-migratie, SSO-beheer, teams en
toegangsaanvragen staan leesbaar in de database, steeds **zonder** wachtwoorden, client secrets of
tokens. Van een SSO-plugin bewaart VaultX het adres, de SSH-gebruiker en de bevestigde host key;
het SSH-wachtwoord of de private key van een uitrol nooit ([sso-plugins.md](sso-plugins.md#het-ssh-wachtwoord-of-de-private-key)).

## Met de sleutel van de server versleuteld

Wat VaultX zelf moet gebruiken, kan het ook lezen. Deze gegevens versleutelt het met AES-256-GCM,
met een sleutel uit `VAULTX_SECRET_KEY` en per waarde een eigen context:

- alle instellingen van *Integraties*: Authentik-API, ntfy, HIBP, Sync met media (ook het token en
  de wachtzin), pushrelay, ...;
- het wachtwoord van het NPM-account, de client secrets van automatische login en het bind-wachtwoord
  voor LDAP;
- de geheimen van je authenticator-app (de tweede stap van de kluis en van de VaultX-login) en de
  API-sleutel van de Bitwarden-CLI.

Zonder `VAULTX_SECRET_KEY` is een dump van deze gegevens waardeloos; met de sleutel zijn ze leesbaar.
Wat ClusterForge in de omgeving zet (`/etc/vaultx/vaultx.env`, zoals `NTFY_TOKEN`), staat daar
leesbaar voor root en de dienst. Met een andere sleutel gaan precies deze gegevens (en wachtwoorden
van Sends) niet meer open; de rest werkt gewoon: zie
[backup.md](backup.md#een-andere-vaultx_secret_key) en de controle `geheime-sleutel` van `doctor`.

Nooit leesbaar, enkel als hash: het VaultX-wachtwoord, de hash van je master password, tokens van
sessies en apps, API-sleutels, herstelcodes en het wachtwoord van een Send. **Nooit bewaard**: je
master password, de sleutel van een Send en het SSH-wachtwoord van een uitrol.

## ntfy-meldingen

Een melding zegt **wat** er gebeurde, met aantallen, een probleem-ID en een link naar de juiste pagina
in VaultX. Nooit wie, vanaf welk IP-adres of met welke browser (dat staat in de auditlog achter de
link), en geen namen van items of notities. VaultX haalt e-mailadressen en tokens er voor de
zekerheid nog eens uit. Meldingen blijven 72 uur in de cache van ntfy. Zie
[ntfy.md](ntfy.md#regels).

## Logs

- VaultX schrijft naar het journaal van de node (`journalctl -u cf-vaultx`, op een Debian-container
  `-u vaultx`). Per verzoek een regel met IP-adres, methode, pad met query en status. De inhoud van
  een verzoek staat er niet in: geen wachtwoorden, kluisinhoud of e-mailadres bij het aanmelden. Wel
  ids (van items, links, notities) en welke pagina's en functies je gebruikt. Codes en tokens in een
  adres worden `***` (`access_token`, `code`, `token`, `state` en `ssoToken`, zoals bij inloggen met
  apparaat of terug van Authentik; vanaf #349), net als wat je zoekt (`q`, `tag` en `search`: Links,
  gebruikers, catalogus, herstellink) en het domein in `/icons/<domein>/icon.png` (vanaf backlog 231).
- Fouten en waarschuwingen staan erbij met de request-ID (`X-Request-ID`). VaultX logt daarin ids,
  aantallen en hosts, geen e-mailadressen, wachtwoorden of tokens. Bij een databasefout laat het de
  waarden van de query weg (vanaf #348), en ook de waarde die PostgreSQL zelf in zijn melding zet: bij
  een conflict (`Key (email)=(***) already exists`), een verwijzing die niet bestaat, een rij die een
  regel breekt of invoer van het verkeerde type (vanaf backlog 232). Tabel, kolom en regel blijven.
- De nginx op de nodes en NPM loggen elk verzoek ook (IP-adres, pad met query, browser), zonder iets
  te maskeren. Die codes zijn eenmalig en kort geldig, maar hoe lang zo'n log blijft staan, regel je
  daar.

## Back-ups

- **De nachtelijke `pg_dump`** bevat de hele database. Wat end-to-end versleuteld is, blijft dat
  (`verify-backup` controleert het); Links, de auditlog (met IP-adressen), accounts en de
  homelab-config staan er leesbaar in; de geheimen van hierboven enkel met `VAULTX_SECRET_KEY`.
  `deploy/debian/backup.sh` zet de env-file in dezelfde map als de dump: wie die map heeft, heeft
  ook het NPM-wachtwoord, de tokens en de geheimen van de tweede stap, al blijft je kluis dicht.
  Behandel ze als geheim ([backup.md](backup.md)).
- **De config-export** van NPM en Authentik (elke nacht, in de database) laat elk veld met een geheim
  weg ([config-export.md](config-export.md)).
- **Sync met media**: kluizen, notities en de Configs-kluis (end-to-end versleuteld), samen met wat
  op de server leesbaar is over gebruikers, organisaties en teams (namen, e-mailadressen,
  KDF-instellingen), alles samen nog eens versleuteld met AES-256-GCM en de wachtzin. Media ziet enkel de kop: tijdstip, instantie, versie,
  schema en aantallen. Links, Sends, sessies, toestellen en de auditlog gaan niet mee. De wachtzin
  staat versleuteld in VaultX (nodig om te sturen): wie de server heeft, opent de buitenste laag, niet
  je kluis ([media-sync.md](media-sync.md#wat-zit-erin-en-wat-niet)).
- **Wat je zelf exporteert** (kluis, notities, Configs-kluis, noodkit) maakt je browser. VaultX krijgt
  enkel de aantallen, voor de auditlog en een ntfy-melding. Een export zonder wachtwoord staat
  onversleuteld op je toestel.

## Wat andere diensten zien

| Dienst | Wat ze zien | Wanneer |
|--------|-------------|---------|
| Websites in je kluis | het IP-adres van VaultX dat hun pictogram ophaalt, niet jouw browser | als een app of de webkluis een pictogram toont; `VAULTX_VAULT_ICONS=false` zet het ophalen uit (de apps vragen het pictogram dan nog wel aan VaultX, zet het ook in de app uit) |
| Websites in Links | het IP-adres van VaultX, zonder cookies | plugins `links-archief`, `links-controle` en `links-rss` (standaard uit) |
| Have I Been Pwned | de eerste 5 tekens van de SHA-1 van een wachtwoord, vanaf het IP-adres van VaultX | plugin `wachtwoordgezondheid`; uit met *Integraties* > HIBP of `VAULTX_HIBP_ENABLED=false` |
| Wie een gedeelde collectie opent | de titels, adressen, beschrijvingen, tags en datums van de links in die collectie, niet wie deelde | plugin `links-delen` (standaard uit), enkel met een geheime link die je zelf maakte |
| 2FA Directory | enkel het IP-adres van VaultX dat hoogstens eens per week de lijst met sites ophaalt; niet welke sites in je kluis staan (je browser vergelijkt) | plugin `tweestap-mogelijk` (standaard uit) |
| Pushrelay van Bitwarden | willekeurige id's, het pushtoken van de app, het soort wijziging en het id van het item | plugin `push` (standaard uit), [bitwarden-gsm.md](bitwarden-gsm.md) |
| media | de versleutelde snapshot en de kop | plugin `media-sync` |
| ntfy | de tekst van de meldingen | plugin `ntfy` |
| GitHub | dat VaultX naar een nieuwere versie vraagt (van VaultX, en de laatste release van Authentik en NPM) | plugin `updates` (standaard uit), enkel als een beheerder kijkt |
| Authentik | elke aanmelding via Authentik, en wat VaultX met zijn token opvraagt of wijzigt | met de Authentik-koppeling |
| NPM | wat VaultX met het serviceaccount opvraagt of wijzigt | met een NPM-koppeling |

## Wat je zelf kan doen

- Een **lang, uniek master password**: wie de server heeft, moet het raden om iets te lezen.
- Geen geheimen in **Links** (adres, titel of beschrijving): dat hoort in de kluis.
- Een **bewaartermijn** voor de auditlog als je niet jaren aan IP-adressen wil bewaren.
- **Plugins uit** die je niet gebruikt (*Instellingen > Plugins*): wat uit staat, contacteert niemand.
- **Back-ups en de env-file** niet samen op een plaats die anderen kunnen lezen.
- Ontgrendel niets in de browser als je vermoedt dat de server overgenomen is: de code van de webkluis
  komt van de server ([runbook-server-overgenomen.md](runbook-server-overgenomen.md)).
