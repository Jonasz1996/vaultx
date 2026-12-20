# Kluis voor Bitwarden®-clients

VaultX heeft een persoonlijke wachtwoordkluis die werkt met de officiële
Bitwarden-apps, -browserextensies en -CLI. VaultX is niet verbonden met
Bitwarden, Inc.; het spreekt alleen hetzelfde protocol.

Wat werkt: inloggen, synchroniseren, items en mappen, importeren, bijlagen,
websitepictogrammen, tweestapsverificatie met een authenticator-app en het master
password (of de sleutelafleiding) wijzigen. Organisaties, delen, Sends, live sync
en noodtoegang komen later (zie onderaan).

## Hoe het werkt

1. Je logt in op VaultX via Authentik en opent **Mijn kluis**.
2. Je kiest daar een master password. Je **browser** leidt daar de sleutels uit
   af (PBKDF2-SHA256, 600.000 iteraties, salt = je e-mailadres) en stuurt alleen
   versleutelde sleutels en een afgeleide hash naar VaultX. Het master password
   zelf verlaat je browser nooit.
3. In een Bitwarden-app kies je *Self-hosted*, vult de VaultX-URL in en logt in
   met je e-mailadres en master password, of via Authentik (zie
   [Inloggen via Authentik](#inloggen-via-authentik-plugin-bitwarden-sso)).

Een kluis hoort altijd bij een VaultX-gebruiker, en dus bij een Authentik-
identiteit. Een kluis aanmaken vanuit de Bitwarden-apps ("Account aanmaken")
kan niet; de server verwijst dan naar VaultX.

De kluis hangt aan je e-mailadres. Daarom moet Authentik dat adres als
geverifieerd melden (`email_verified` in het ID-token), of moet je account door
een beheerder aangemaakt zijn (`create-user`), of ben je instantiebeheerder.
Anders zou wie in Authentik zijn eigen adres mag wijzigen, het adres van een
ander kunnen bezetten. Bestaande kluizen merken hier niets van. Uitzetten:
`VAULTX_VAULT_REQUIRE_VERIFIED_EMAIL=false`.

### Authentik blijft de baas

Bij elk access token en elke verversing controleert VaultX of de gebruiker nog
actief is. Wordt iemand in VaultX gedeactiveerd, dan werken zijn apps meteen
niet meer: sync faalt, verversen faalt en opnieuw inloggen wordt geweigerd. Dat
staat ook in de auditlog (`vault.login` met uitkomst `denied`).

## Webkluis in VaultX

Op **Mijn kluis → Items** bekijk en bewerk je je kluis in de browser, zoals in de
webkluis van Vaultwarden: zoeken, favorieten, soorten en mappen, items aanmaken
(login, notitie, kaart, identiteit), bewerken met wachtwoordgenerator, live
TOTP-codes, eigen velden, bijlagen, wachtwoordgeschiedenis en de prullenbak.
SSH-sleutels uit de apps kan je bekijken en bewerken; met de plugin *SSH-kluis* maak je er ook nieuwe
(zie [ssh-kluis.md](ssh-kluis.md)). Met **Selecteren** boven de lijst vink je
meerdere items aan en zet je ze in één keer in een map, in de prullenbak of in een gedeelde kluis;
in de prullenbak zet je ze samen terug of verwijder je ze definitief. **Apps controleren…** toont
welke apps uit ClusterForge en de catalogus nog geen item hebben, en maakt er een aan (zie
[clusterforge.md](clusterforge.md#apps-uit-clusterforge-in-je-kluis)). De apps en apparaten,
tweestapsverificatie en het master password staan op het tabblad
**Apps, apparaten en beveiliging**.
**Klonen** bij een item opent een nieuw item met dezelfde inhoud en de naam *… - kopie*, zoals in
Bitwarden. Passkeys, bijlagen en de wachtwoordgeschiedenis gaan niet mee: die horen bij het
origineel, en de editor zegt wat achterbleef. Een kopie van een item in een gedeelde kluis blijft in
die kluis (in de verzamelingen waar je mag bewerken); mag je daar niets bewerken, dan komt ze in je
eigen kluis. Verbergt de beheerder het wachtwoord van het item, dan kan je het niet klonen.
**Generatorgeschiedenis…** onderaan links toont de laatste 100 wachtwoorden en wachtzinnen die je hier met de
generator maakte (ook bij *Roteren…*), nieuwste eerst, om te kopiëren, zoals in Bitwarden. Ze staan versleuteld
met de sleutel van je kluis en enkel in deze browser: niet op de server en niet in de apps. *Wissen* haalt ze
weg. In de editor zet ⚙ > *Geschiedenis…* > *Gebruiken* een vorig wachtwoord terug in het veld, handig als je
het al op de site zette maar het item niet bewaard werd. Na een wijziging van de instellingen van de generator
telt enkel het wachtwoord dat een seconde bleef staan.
**Gebruikersnaam genereren** (plugin `gebruikersnamen`, standaard aan): naast *Gebruikersnaam* in de editor maakt
*Genereren* een gebruikersnaam zoals de gebruikersnaamgenerator van Bitwarden en VaultX Invuller. Met ⚙ kies je de
soort: een *willekeurig woord* uit de EFF-lijst (met *Cijfers toevoegen* vier cijfers erachter), een *e-mail met
plus-adres* (`jij+k3x9q2ma@example.com`: de mail komt gewoon in je inbox, als je maildienst plus-adressen kent) of
een *catch-all e-mail* (`k3x9q2ma@jouwdomein.example`, voor een eigen domein dat alle mail naar jou stuurt). In een
adres komen 8 willekeurige tekens of de website van het item (`jij+github.com@example.com`), zodat je later ziet
welke site je adres doorgaf. Een leeg e-mailadres is dat van je kluis. Alles gebeurt in de browser: VaultX stuurt
niets naar buiten, en enkel je keuze blijft in deze browser bewaard, nooit een gegenereerde naam.
De apparatenlijst toont per app de versie die ze meldt (`Bitwarden-Client-Version`). Een app die
ouder is dan de Bitwarden-versie die VaultX bij elke wijziging test (de vaste `@bitwarden/cli` in
CI, nu 2026.11.1), krijgt de melding **ouder dan getest**: werk ze bij als er iets niet werkt.

De webkluis logt in zoals een Bitwarden-client (`/identity/connect/token`, client
`web`): je browser leidt de login-hash af uit je master password, krijgt de
versleutelde user key en ont- en versleutelt alle items zelf, in hetzelfde formaat
als de apps (ook items met een eigen itemsleutel; velden die de webkluis niet toont blijven bij
opslaan staan). Daardoor gelden ook hier:

- de grens op foute master passwords en de tweestapsverificatie van de kluis
  (met "Deze browser 30 dagen onthouden");
- de apparatenlijst: de browser staat erin als *VaultX-webkluis (Chrome)* en kan
  je daar afmelden;
- live sync naar de apps, en de auditlog.

Tokens en sleutels blijven enkel in het geheugen van het tabblad. Herladen,
**Vergrendelen** of een tijd niets doen vergrendelt de kluis. De webkluis heeft
HTTPS nodig (WebCrypto), net als de notities.

**Vergrendelen na inactiviteit.** Standaard na 15 minuten zonder activiteit (toetsen, klikken,
scrollen). Kies het per browser op *Mijn kluis* > *Apps, apparaten en beveiliging* > kaart
**Vergrendelen na inactiviteit**: 1, 5, 15 of 30 minuten, 1 uur of 4 uur. Het geldt meteen, voor de
webkluis, Notities en de Configs-kluis, ook in andere tabbladen van die browser. Zoals de time-out
van de kluis bij Bitwarden, maar zonder *Nooit*: een andere waarde in de browseropslag valt terug op
15 minuten. Kies een korte tijd op een gedeelde computer.

### Passkeys (plugin `passkeys`)

Passkeys die de Bitwarden-apps of -extensie bij een login bewaren, staan bij het item onder
**Passkeys**: welk account op welk domein en wanneer aangemaakt (nooit de sleutel zelf). Bij
**Bewerken** kan je er een **verwijderen**; na *Opslaan* is ze weg uit de kluis (de site kent ze nog:
verwijder ze daar ook bij je beveiligingsinstellingen). Bij opslaan, delen met een gedeelde kluis en
in de noodkit gaan passkeys mee: de webkluis versleutelt ze opnieuw met de sleutel van het item,
zoals de Bitwarden-apps (vroeger bleven ze bij delen met de oude sleutel staan en gingen ze in de
gedeelde kluis niet meer open). Aanmelden met een passkey uit de kluis kan met de Bitwarden-apps en
met VaultX Invuller (zie [invuller.md](invuller.md#aanmelden-met-een-passkey-uit-de-kluis-080-plugin-passkeys)).
Met de plugin uit toont de webkluis ze niet, maar ze blijven bij opslaan gewoon staan.

### Sneltoetsen en kopiëren vanuit de lijst

Naast elk login-item in de lijst staan knoppen: 👤 kopieert de gebruikersnaam, 🔑 het wachtwoord en
⏱️ de verificatiecode (TOTP) van nu, zonder het item te openen. ⏱️ staat er enkel bij een item met
een leesbare TOTP-sleutel. Het klembord wordt na 30 seconden leeggemaakt. Bij een item met *Master
password opnieuw vragen* is er geen 🔑 en geen ⏱️: die kopieer je vanuit het item zelf.

| Toets | Doet |
|---|---|
| `/` | zoeken |
| `Ctrl+O` (`⌘O` op Mac) | item openen op naam, gebruikersnaam of website (snelkiezer, ook vanuit het zoekveld) |
| `n` | nieuw login-item |
| `j` of ↓, `k` of ↑ | volgende of vorige item in de lijst |
| `e` | geselecteerd item bewerken |
| `u` / `p` / `t` | gebruikersnaam / wachtwoord / verificatiecode (TOTP) van het geselecteerde item kopiëren |
| `Esc` | zoekveld verlaten of selectie sluiten |

Terwijl je in een veld typt of een item bewerkt, doen de letters niets; ook Ctrl- en
Cmd-combinaties van de browser blijven werken (behalve Ctrl+O buiten de editor).

Met `j`/`k` gaat ook de focus naar het gekozen item, zodat `Enter`, `u`, `p` en `t` erop werken.

**Grote kluis.** Vanaf 150 items in de lijst rendert de webkluis enkel de rijen in beeld (plus wat
marge); de scrollbalk, `j`/`k`, de snelkiezer en de selectie werken zoals altijd, en een schermlezer
hoort de plaats in de hele lijst ("item 2500 van 5000"). Een ander filter of een nieuwe zoekterm
begint bovenaan. Zoeken in de pagina met `Ctrl+F` vindt dan enkel wat in beeld staat: gebruik het
zoekveld (`/`). Met 5000 items (CI meet het, `e2e/web_vault_perf_e2e.py`) staat de lijst er ruim een
seconde na het ontgrendelen en reageren zoeken, een andere map en scrollen in minder dan 0,1 s.

Ook de server blijft vlot met een grote kluis: `/api/sync` (wat elke Bitwarden-app vraagt bij het
openen en na elke push) en `/api/ciphers` met 5000 items in 200 mappen antwoorden in een vast
aantal query's, lokaal in 0,3 tot 0,5 s, met ongeveer 450 bytes per item bovenop de versleutelde
inhoud, en gecomprimeerd (gzip) in minder dan de helft. De test `tests/test_sync_large_vault.py`
bewaakt dat in CI (hoogstens 4 s, 20 query's en 600 bytes per item).

**Snelkiezer (Ctrl+O)**, zoals in Notities en de Configs-kluis: typ een stuk van de naam (letters in
volgorde volstaan), de gebruikersnaam of de website en druk Enter. Zonder zoekterm staan de recent
geopende items bovenaan (per toestel, nieuwste eerst, het open item niet), dan je favorieten, dan de
rest op naam. Een item telt als recent geopend als het een seconde open blijft, zodat `j`/`k` door de
lijst niet elk item meetelt. De browser bewaart enkel de id's van de laatste 30, nooit namen,
gebruikersnamen of adressen. Staat het item niet in de lijst die je bekijkt (andere map, zoekterm,
archief), dan toont de lijst *Alle items* (of het *Archief*) zonder zoekterm. De focus staat daarna op
het item: `u`, `p` en `t` kopiëren meteen. De prullenbak doet niet mee.

### Verificatiecodes (plugin `verificatiecodes`)

Links bij *Alle items* en *Favorieten* staat **Verificatiecodes** zodra een item een leesbare
TOTP-sleutel heeft, zoals het tabblad in de Bitwarden-app op gsm. De lijst toont dan per item de code
van nu en de seconden die nog resten (de laatste 5 in een andere kleur); een klik op de code kopieert
ze, net als `t` op het geselecteerde item. Zoeken werkt zoals altijd. Een item met *Master password
opnieuw vragen* toont geen code in de lijst: open het item. Staat de plugin uit, dan verdwijnt enkel
dit overzicht; de code staat nog gewoon bij elk item.

### Wachtwoord of wachtzin genereren

Bij een wachtwoord klik je *Genereren*; met ⚙ kies je de soort. Een **wachtwoord** (standaard 20
tekens, met hoofdletters, kleine letters, cijfers en tekens) of een **wachtzin**: woorden uit de
EFF-lijst (7776 woorden, zoals Bitwarden), met scheidingsteken, hoofdletter en een cijfer. Vijf
woorden geven ongeveer 69 bits, zes ongeveer 82. Alles gebeurt in de browser; je laatste keuze
blijft bewaard in die browser (enkel de instellingen, nooit een wachtwoord).

## Equivalente domeinen

Met de plugin `domeinen` (standaard aan) stel je op *Mijn kluis* > **Equivalente domeinen** groepen
in van domeinen of IP-adressen die bij het invullen als één site gelden, zoals de domeinregels van
Bitwarden. Met de groep `example.com, 192.168.1.10` stellen de Bitwarden-apps een login van
`https://vault.example.com` ook voor op `https://192.168.1.10`, en omgekeerd.

- De **Bitwarden-apps** vergelijken het hoofddomein (`example.com`, niet `vault.example.com`) of het
  IP-adres, en enkel bij items met het standaardtype *Domein*. De poort telt daar niet mee. Een
  volledige hostnaam in een groep doet in de apps dus niets.
- **VaultX Invuller** (0.9.3) blijft strenger: dezelfde poort, nooit een https-login op een
  http-pagina, en twee hosts onder hetzelfde domein van een groep blijven verschillende sites. Daar
  mag een groep ook een volledige hostnaam hebben (`vault.example.com`) voor een nauwere koppeling.
  Zie de [veiligheidsregels van de Invuller](invuller.md#veiligheidsregels).
- De groepen gaan mee met de sync (`domains` in `/api/sync`, niet met `excludeDomains=true`). Een
  wijziging stuurt *SyncSettings* naar je apparaten; de apps halen ze op bij hun volgende sync. Een
  app die domeinregels zelf kan wijzigen, doet dat via `PUT /api/settings/domains`.
- Bitwarden heeft ook een vaste lijst van grote sites (google.com = youtube.com, ...). Die levert
  VaultX niet mee: `globalEquivalentDomains` is altijd leeg, en wat een app daarover terugstuurt,
  wordt genegeerd.
- Minstens twee domeinen per groep, hoogstens 50 per groep en 100 groepen. VaultX schoont op: kleine
  letters, zonder `https://`, pad of poort, internationale namen als punycode. Een onvolledig
  IP-adres (`192.168.1`) weigert hij met een duidelijke fout.
- Staat de plugin uit, dan blijven je groepen bewaard, maar de sync stuurt een lege lijst en wijzigen
  kan niet (404).

## Beveiligingsmeldingen

Bovenaan *Mijn kluis* toont VaultX wat je moet weten, in plaats van een e-mail zoals Bitwarden:

- **Nieuw apparaat aangemeld**: een app, extensie, CLI of browser die voor het eerst inlogt (met
  type, naam en IP). Het allereerste apparaat van je kluis telt niet.
- **Mislukte aanmeldingen**: vanaf 3 mislukte pogingen met je master password, met de IP-adressen.
- **Noodtoegang**: je vertrouwde persoon vroeg toegang aan, bekeek je kluis of nam hem over.
- **Passkey om te ontgrendelen gekoppeld** (plugin `kluis-passkey`): met naam en IP. Die passkey opent
  je kluis zonder master password, dus de melding verschijnt ook als de plugin intussen uit staat. Is
  hij al weer weg, dan zegt de melding dat.

Meldingen van de laatste 30 dagen blijven staan tot je op **Gezien** klikt; daarna verschijnt enkel
wat nieuw is. Alles komt uit de auditlog en de lijst met apparaten, er wordt niets extra bewaard
behalve het moment van *Gezien*. API: `GET /api/v1/me/vault/notices`,
`POST /api/v1/me/vault/notices/dismiss`.

## Wachtwoordgezondheid

In de webkluis staat links onder **Gezondheid**:

- **Zwakke wachtwoorden**: kort, voorspelbaar (`qwerty`, `1234`, een jaartal) of een bekend
  woord. Een ruwe schatting in de browser; VaultX weigert nooit een wachtwoord bij het opslaan.
- **Dubbele wachtwoorden**: hetzelfde wachtwoord bij meer dan één item.
- **Gelekte wachtwoorden**: de browser berekent de SHA-1 van elk wachtwoord en stuurt enkel de
  eerste 5 tekens naar VaultX (`GET /api/v1/password-health/pwned/<5 tekens>`). VaultX haalt bij
  Have I Been Pwned alle hashes met dat begin op (met opvulling) en de browser zoekt zelf of de
  rest erin staat (k-anonimiteit). VaultX en HIBP zien dus nooit het wachtwoord of de volledige
  hash. VaultX onthoudt antwoorden een uur.
- **Onveilige websites** (backlog 238), zoals *Unsecured websites* van Bitwarden: logins met een
  adres op `http://`, waar het wachtwoord leesbaar over het netwerk gaat. De lijst toont het adres
  (met *(LAN)* voor je eigen netwerk: privé-IP's, `localhost`, namen zonder punt of op `.lan`,
  `.local`, `.home.arpa`, `.internal`); het item zelf een link om het adres met `https://` te proberen.
  Werkt dat, pas dan het adres aan (*Bewerken > Website*). Op het LAN geeft NPM https met een eigen
  certificaat. Alles in de browser, de server ziet niets.

Bij elk item in die lijsten staat 🔁 **Wachtwoord wijzigen**: dat opent
`/.well-known/change-password` van de site, die de meeste grote sites doorsturen naar hun
wijzigpagina. De Invuller toont dezelfde knop in een melding na het invullen (zie
[invuller.md](invuller.md#wat-0916-toevoegt)).

### Dubbele items samenvoegen

Onder **Gezondheid > Dubbele items** zoekt de webkluis logins die over hetzelfde gaan: dezelfde
gebruikersnaam op dezelfde site (of, zonder adres, dezelfde naam en hetzelfde wachtwoord), per
kluis. **Samenvoegen** houdt het item met bijlagen, anders het jongste, en neemt van de andere de
adressen, extra velden, notities, passkeys, TOTP en wachtwoordgeschiedenis over; de andere gaan naar
de prullenbak (terug te zetten). Items met bijlagen gaan nooit naar de prullenbak. Alles in de
browser: de server ziet enkel gewone wijzigingen.

### Vanzelf controleren, onthouden en melden

- De webkluis controleert **vanzelf hoogstens één keer per dag**, op de achtergrond nadat je de
  kluis ontgrendelt (de server zegt of de laatste controle ouder is dan 24 uur).
  *Opnieuw controleren* kan altijd.
- Na een volledige controle krijgt de server enkel **welke items** gelekt zijn (ids) en hoeveel
  wachtwoorden gecontroleerd werden: geen wachtwoord, geen hash en geen aantal keer gelekt
  (`PUT /api/v1/password-health/leaks`, tabellen `vault_leak_marks` en `vault_leak_checks`).
  Zo blijft *Gelekte wachtwoorden* gevuld na herladen (zonder aantal: *gelekt*), en weet
  SSO > Overzicht het ook als de kluis dicht is.
- Een item waarvan je het wachtwoord na de controle wijzigt of dat in de prullenbak staat, telt
  meteen niet meer mee; de volgende controle ruimt het ook bij de server op.
- **Melding**: vindt een controle een item dat de vorige keer nog niet gelekt was, dan stuurt
  VaultX *Gelekt wachtwoord in je kluis* via ntfy (prioriteit 3, enkel het aantal, geen namen),
  en *Opgelost* als er geen gelekte wachtwoorden meer zijn. Enkel voor de kluis van een
  instantiebeheerder, zoals de andere meldingen over je eigen kluis
  ([ntfy.md](ntfy.md)).
- **Per app**: *Apps controleren…* zet apps met een zwak, hergebruikt of gelekt wachtwoord
  bovenaan, met een badge per probleem. SSO > Overzicht toont dezelfde badges bij het
  autofill-account en de noodlogin van elke app (gelekt ook met de kluis dicht; zwak en
  hergebruikt enkel met een ontgrendelde kluis).

Uitzetten: `VAULTX_HIBP_ENABLED=false` of Integraties > *Have I Been Pwned* (de knop geeft dan
een melding en de webkluis controleert niet meer vanzelf). De server moet
`api.pwnedpasswords.com` over https kunnen bereiken. Lukt dat niet (node zonder internet,
firewall), dan toont *Gelekte wachtwoorden* **Lekcheck niet bereikbaar** met de reden (bv.
`ConnectError`) in plaats van een fout; de API geeft dan 503 met `error: leakcheck_unreachable`.
VaultX onthoudt dat twee minuten: zolang faalt elke vraag meteen en controleert de webkluis niet
vanzelf; daarna probeert ze het opnieuw. Wat gelekt was, blijft gemarkeerd. De e2e-tests zetten het
uit (`e2e/run.sh`) of praten met een nep-HIBP in de browser.

### Waar kan tweestapsverificatie aan? (plugin `tweestap-mogelijk`)

Zoals het rapport *Inactive two-step login* van Bitwarden. Standaard uit: zet het aan bij
*Instellingen > Plugins*. Dan staat onder **Gezondheid** ook **Tweestap mogelijk**: logins zonder
TOTP-sleutel waarvan een adres bij een site hoort die tweestapsverificatie met een authenticator-app
aanbiedt (ook een subdomein: `login.example.com` hoort bij `example.com`). Het item toont dan
*Tweestapsverificatie* met een link naar de handleiding van die site. Zet het aan op de site en bewaar
de sleutel in het item (*Bewerken > TOTP-sleutel*): dan vult VaultX ook de code in.

- De lijst komt van [2FA Directory](https://2fa.directory) (MIT-licentie), enkel de sites met TOTP
  (`https://api.2fa.directory/v4/totp.json`). VaultX haalt ze **hoogstens eens per week** op, en enkel als
  iemand *Tweestap mogelijk* opent; een beheerder kan ook *Lijst nu ophalen*. De lijst staat in de
  database (`twofa_directory`): alle nodes tonen dezelfde, en lukt het ophalen niet, dan blijft de vorige
  staan en zegt de webkluis waarom. Een mislukte poging wordt een uur onthouden.
- **Je browser vergelijkt**: de webkluis haalt de hele lijst bij VaultX
  (`GET /api/v1/tweestap/sites`, met ETag) en vergelijkt ze met de adressen in je ontgrendelde kluis.
  VaultX ziet dus niet welke sites in je kluis staan; 2FA Directory ziet enkel het IP-adres van VaultX.
- Adressen op je thuisnetwerk (IP-adressen, namen zonder punt) staan nooit in de lijst. Enkel
  handleidingen met `https://` worden een link.
- Lijst nu ophalen (beheerders): `POST /api/v1/tweestap/vernieuwen`, met een regel in de auditlog.
  De server moet `api.2fa.directory` over https kunnen bereiken.

## Noodkit

*Noodkit…* onderaan links in de webkluis maakt na je master password twee bestanden:

- `vaultx-noodkit-<datum>.json`: je hele kluis (zonder prullenbak en bijlagen, met passkeys) in het formaat
  van Bitwarden *JSON, met wachtwoord beveiligd*, versleuteld met een apart exportwachtwoord
  (AES-256, PBKDF2-SHA256 600.000 iteraties). De browser opent het bestand meteen nog eens
  ter controle. Zet het op een USB-stick.
  Met *Ook mijn notities* (standaard aan als de plugin *Notities* aan staat) gaan ook je
  notities mee: elke notitie als beveiligde notitie `map/titel.md` in de map *Notities (VaultX)*,
  lange notities in delen van maximaal 5.000 tekens (`… (deel 1/3)`), zodat Bitwarden ze
  aanvaardt. Zo lees je ze ook zonder VaultX.
- `vaultx-noodkit-blad-<datum>.html`: een blad om af te drukken met de stappen om terug te
  zetten, de SHA-256 van het bestand en lege regels voor het exportwachtwoord (met de hand).
  Er staan geen geheimen op.

Terugzetten kan in VaultX (Bitwarden-extensie of -desktopapp: *Importeren*, of
`bw import bitwardenjson <bestand> --passwordenv VAR`) en ook zonder VaultX in Bitwarden of
Vaultwarden. De e2e-test importeert zo'n bestand met de echte Bitwarden-CLI. VaultX zelf ziet
de export niet: alles gebeurt in de browser. Wel komt er een regel `vault.export` in de auditlog
met enkel het aantal items en notities (zie [Auditlog](audit.md#exports-en-imports-van-je-gegevens)).

## Exporteren en importeren met bijlagen

Plugin `kluis-export` (standaard aan). Onderaan links in de webkluis:

- **Exporteren…** maakt na je master password een export van je persoonlijke items (zonder
  prullenbak en gedeelde kluizen, met passkeys) in het formaat van Bitwarden:
  - `.zip` met bijlagen, zoals de zip-export van Bitwarden: `data.json` en
    `attachments/<naam van het item>/<bestand>`, plus `LEESMIJ.txt`. Bij elk item staat in
    `data.json` welke bestanden erbij horen (`vaultxAttachments`; Bitwarden negeert dat veld),
    zodat een import niets hoeft te raden.
  - `.json`: enkel de items, zoals de noodkit.

  **Met een wachtwoord** (standaard) is `data.json` de export *JSON, met wachtwoord beveiligd*
  (PBKDF2-SHA256, 600.000 iteraties) en is elke bijlage versleuteld met een eigen sleutel die enkel
  in die versleutelde `data.json` staat, onder een neutrale naam (`attachments/1/1.bin`): wie de
  zip zonder wachtwoord opent, ziet geen namen van items of bestanden. Bitwarden en Vaultwarden
  importeren `data.json` met hetzelfde wachtwoord; de bijlagen opent enkel VaultX. **Zonder
  wachtwoord** staat alles leesbaar in het bestand, en de webkluis waarschuwt daarvoor. Een bijlage
  die niet lukt, houdt de export niet tegen: ze staat in het overzicht na afloop.
- **Importeren…** leest een export van VaultX of Bitwarden: `.json` (met of zonder wachtwoord, ook
  met Argon2id) of `.zip` met bijlagen. De items komen erbij in je persoonlijke kluis; bestaande
  items blijven staan (dezelfde export twee keer importeren geeft alles twee keer). Een map die er
  al is, wordt hergebruikt (dezelfde map uit dezelfde kluis, anders dezelfde naam). Items zonder
  bijlagen gaan in grote stukken naar de server, zoals bij `bw import`; items met bijlagen één voor
  één, met elke bijlage opnieuw versleuteld met een eigen sleutel. Bij een zip van Bitwarden zoekt
  VaultX de bijlagen op de naam van het item, want Bitwarden zet daar niets over in `data.json`;
  hebben twee items dezelfde naam, dan zegt de webkluis welke je moet nakijken. Bijlagen die bij
  geen item horen, komen samen in de notitie *Bijlagen zonder item (import `<datum>`)*. Een export
  die enkel met het eigen account opengaat (*account beperkt* in Bitwarden) importeer je met een
  Bitwarden-app.
- **Importeren…** leest ook een **CSV** met wachtwoorden (backlog 256), zoals Bitwarden. VaultX herkent
  het programma aan de kolommen:

  | Uit | Waar je de CSV maakt | Wat meekomt |
  |-----|----------------------|-------------|
  | Edge, Chrome (en andere Chromium-browsers) | Edge: menu ... > *Wachtwoorden* > ... > *Wachtwoorden exporteren* (niet op een gsm); Chrome: Google Wachtwoordmanager > Instellingen > *Wachtwoorden exporteren* | naam, adres, gebruikersnaam, wachtwoord, notitie; `android://`-adressen worden `androidapp://` |
  | Firefox | `about:logins` > ... > *Wachtwoorden exporteren* | adres (de naam wordt de host), gebruikersnaam, wachtwoord |
  | Safari, Wachtwoorden (Apple) | Bestand > *Wachtwoorden exporteren* | naam, adres, gebruikersnaam, wachtwoord, notitie, verificatiecode |
  | Bitwarden (CSV) | *Exporteren* > `.csv` | map, favoriet, logins en notities, eigen velden, meerdere adressen, verificatiecode |
  | KeePassXC, KeePass 1 | Database > *Exporteren* > CSV | groep als map (zonder `Root/`), verificatiecode (KeePassXC) |
  | 1Password | *Exporteren* > CSV | favoriet, gearchiveerd, verificatiecode, notitie |
  | LastPass | *Geavanceerd* > *Exporteren* | groep als map, favoriet, beveiligde notities als notitie |
  | Proton Pass | Instellingen > *Exporteren* > CSV | kluis als map, logins en notities (geen aliassen of kaarten) |

  Een CSV van een browser heeft geen mappen: standaard komt alles in een eigen map (bv. *Uit Edge of
  Chrome*), om na te kijken. Wat al in je kluis staat (zelfde site, gebruikersnaam en wachtwoord) of
  twee keer in het bestand, slaat VaultX standaard over; het venster zegt hoeveel. Een CSV in UTF-8
  (zoals de browsers hem maken) of uit Excel (Windows-1252, puntkomma) gaat allebei. **Verwijder de
  CSV na de import**: alle wachtwoorden staan er leesbaar in. Haal ze daarna ook uit je browser weg en
  zet het opslaan van wachtwoorden daar uit, zodat [VaultX Invuller](invuller.md) of de
  Bitwarden-extensie invult.

Alles gebeurt in de browser; de server ziet niets onversleuteld. In de auditlog staat
`vault.export` met het formaat, de aantallen en of het versleuteld was; een import zet er
`vault.import` en `vault.item.create` in. Een export geeft ook de ntfy-melding *Kluis geëxporteerd*,
met *ONVERSLEUTELD* erbij als er geen wachtwoord op stond (zie [ntfy.md](ntfy.md)).

## Wachtwoorden roteren (NPM, Proxmox, OPNsense)

Bij een login-item staat *Roteren…* (enkel voor beheerders). VaultX:

1. meldt zich aan in de app met het huidige wachtwoord (lukt dat niet, dan stopt het hier);
2. maakt in de browser een nieuw wachtwoord van 24 tekens en bewaart het in het item; het oude
   gaat naar de wachtwoordgeschiedenis;
3. zet het nieuwe wachtwoord via de API in de app en meldt zich ermee aan ter controle;
4. weigert de app, dan gaat het kluisitem terug naar het oude wachtwoord. Bij NPM zet VaultX ook
   de app terug als aanmelden met het nieuwe niet lukt.

| App | Hoe | Voorwaarden |
|---|---|---|
| NPM | `POST /api/tokens`, `PUT /api/users/<id>/auth` | het eigen account van het item |
| Proxmox VE/PBS | ticket, `PUT /access/password` | realm `pve` of `pbs`; `root@pam` (break-glass) nooit |
| OPNsense | `GET /api/auth/user/search`, `POST /api/auth/user/set/<uuid>` | velden `vx:opnsense-key` en `vx:opnsense-secret` (API-sleutel van een beheerder); `root` nooit; aanmelden test je zelf |

Gebruikt een NPM-koppeling van VaultX hetzelfde NPM-account (zelfde adres en gebruiker), dan krijgt
ze het nieuwe wachtwoord mee.

Velden in het item: `vx:rotate` (npm, proxmox of opnsense; VaultX zet het na de eerste keer),
`vx:tls = skip` voor een zelfondertekend certificaat. Het adres komt uit de websites van het item.

De browser mag de apps niet rechtstreeks aanspreken (CSP, en ze staan op het LAN), dus het oude
en nieuwe wachtwoord gaan één keer door het geheugen van de VaultX-server. Ze worden niet bewaard
en niet gelogd; de audit (`vault.rotate`) bevat enkel app, gebruiker en resultaat.

## Gedeelde kluizen (organisaties en collecties)

Een gedeelde kluis hoort bij een organisatie in VaultX en is voor de Bitwarden-apps een gewone
Bitwarden-organisatie: de extensie, de desktop-app, de CLI en de mobiele apps tonen de gedeelde
items naast je persoonlijke kluis.

**Wie erin mag, komt uit Authentik.** Lid van de organisatie ben je via de groep `vaultx:<org>`,
beheerder via `vaultx:<org>:admin` of `:owner`, lid van een team via `vaultx:<org>/<team>`.
Haal je iemand uit een groep, dan verdwijnt zijn toegang bij de volgende login. Zijn bewaarde
organisatiesleutel blijft dan staan: komt hij terug in de groep, dan heeft hij meteen weer
toegang, zodat een hapering bij het inloggen niemand opnieuw laat bevestigen.

**Iemand uit de organisatie halen.** Haalt een beheerder een (handmatig toegevoegd) lid uit de
organisatie in VaultX zelf, dan verdwijnen ook zijn bewaarde organisatiesleutel en de toegang tot
collecties die hij persoonlijk kreeg, en synchroniseren zijn apps meteen. Komt hij later terug,
dan moet een beheerder hem opnieuw bevestigen, zoals bij Bitwarden (backlog 156). De activiteit
van de gedeelde kluis toont wie de sleutel introk.

**Aanzetten (beheerder, eenmalig).** Mijn kluis > Items > ontgrendel de webkluis > in de zijbalk
bij *Gedeelde kluizen* op **beheren** > *Gedeelde kluis aanzetten*. Je browser maakt de
organisatiesleutel; VaultX krijgt hem enkel versleuteld met de publieke sleutel van elk lid.

**Leden bevestigen.** Een nieuw lid ziet niets tot een beheerder hem bevestigt (knop
*Bevestigen…* in hetzelfde venster). Dat kan pas als het lid zijn kluis heeft geactiveerd. Bij
bevestigen versleutelt jouw browser de organisatiesleutel voor dat lid. Wachten er leden, dan
meldt de webkluis dat bovenaan na het ontgrendelen, met één knop om ze allemaal te bevestigen
(*Synchroniseren* kijkt opnieuw).

**Vingerafdrukzin.** Voor het bevestigen toont de webkluis per lid vijf woorden, zoals Bitwarden.
Het lid ziet dezelfde woorden in de eigen Bitwarden-app (*Accountbeveiliging* > *Vingerafdrukzin*)
of in de webkluis bij *Gedeelde kluizen* zolang het op bevestiging wacht. Vergelijk ze samen,
bijvoorbeeld aan de telefoon, en bevestig enkel als ze overeenkomen. Zo weet je dat de publieke
sleutel die VaultX gaf echt van dat lid is: wie de server in handen heeft, kan er anders een eigen
sleutel tussen schuiven en meelezen (backlog 187). Je browser rekent de zin zelf uit, uit de
sleutel waarvoor hij zo meteen versleutelt; je eigen zin komt uit je eigen private key.

**Collecties en rechten.** Per collectie kies je per team of per persoon: alleen lezen, lezen
met verborgen wachtwoorden, bewerken of beheren. Beheerders van de organisatie zien altijd
alles. Heeft iemand via meerdere teams toegang, dan geldt het ruimste recht.

**Items.** Bij een nieuw item kies je *Bewaren in* een gedeelde kluis en de collecties. Een
persoonlijk item verplaats je met *Delen…*; de vorige (persoonlijke) versie blijft bewaard.
Bijlagen gaan mee: je browser (of de Bitwarden-app) versleutelt hun naam en sleutel opnieuw met
de organisatiesleutel, de inhoud blijft dezelfde versleutelde blob. Wie een gedeeld item mag
bewerken, mag er bijlagen aan toevoegen of verwijderen; alleen lezen = enkel downloaden. Het
quotum voor bijlagen (`VAULTX_VAULT_ATTACHMENT_STORAGE_MB`) geldt per gedeelde kluis. In de apps
werkt dit zoals bij Bitwarden (`bw move`, `bw create item --organizationid`,
`bw create attachment`).

**Exporteren.** Eigenaars en beheerders exporteren de hele gedeelde kluis vanuit de Bitwarden-apps
(*Exporteren*, kies de organisatie) of met `bw export --organizationid <id>`. Een gewoon lid kan
dat niet, zoals bij Bitwarden. De export staat in de activiteit.

**Activiteit.** Beheerders zien onderaan in *beheren* wie wat deed in de gedeelde kluis: items
maken, wijzigen, delen, in de prullenbak zetten of verwijderen, bijlagen, collecties en
bevestigde leden. Het auditlog van VaultX bewaart enkel ids; je browser zet er de ontsleutelde
namen bij. Dezelfde regels staan ook op de pagina *Audit* (keten van de organisatie).

## Een app verbinden

HTTPS is verplicht: de Bitwarden-clients weigeren een `http://`-server. Achter
Nginx Proxy Manager is dat al zo.

| Client | Instelling |
|---|---|
| Browserextensie, desktop, mobiel | Bij inloggen: *Ingelogd op* → **Self-hosted** → server-URL `https://vaultx.jouwdomein.be` (op je gsm: zie [bitwarden-gsm.md](bitwarden-gsm.md)) |
| CLI | `bw config server https://vaultx.jouwdomein.be` en `bw login jij@jouwdomein.be` |

Naast `/api` moet ook `/identity` naar de backend gaan. De meegeleverde
nginx-configuraties (`docker/nginx/default.conf.template` en
`deploy/debian/nginx-vaultx.conf`) doen dat. Wie al een eigen nginx-site heeft,
moet de regel `location ~ ^/(api|auth|health|identity)(/|$)` overnemen.

Getest met: **Bitwarden CLI 2026.11.1** (volledige flow in `e2e/bitwarden_e2e.py`,
draait ook in CI). De browserextensies en apps gebruiken dezelfde clientcode
en hetzelfde protocol, maar zijn nog niet automatisch getest.

## Inloggen via Authentik (plugin `bitwarden-sso`)

Met de plugin **Bitwarden-apps via Authentik** (*Instellingen > Plugins*, standaard uit) werkt de knop
*Eenmalige aanmelding gebruiken* (*Use single sign-on*, op de gsm *Eenmalige aanmelding voor
bedrijven*) in de Bitwarden-apps, zoals bij Bitwarden en Vaultwarden. Inloggen met je e-mailadres en
master password blijft daarnaast altijd werken.

**Vooraf**

- Je VaultX-account hangt aan je Authentik-account: wie zich in VaultX via Authentik aanmeldt, is dat
  al. Anders koppel je het via het gebruikersmenu > *Authentik-accounts*. Een onbekend
  Authentik-account krijgt nooit een nieuw account of een kluis.
- Je hebt een kluis op *Mijn kluis*.
- De app gebruikt als server-URL het adres van VaultX met de domeinnaam (`VAULTX_PUBLIC_URL`, of een
  adres uit `VAULTX_EXTRA_ORIGINS`), niet het IP-adres: Authentik werkt enkel daar.
- In Authentik verandert niets: VaultX gebruikt dezelfde callback als de webinterface
  (`<adres>/auth/callback`).

**Zo meld je aan**

| App | Stappen |
|---|---|
| Browserextensie, desktop-app | E-mailadres invullen, *Eenmalige aanmelding gebruiken*. Je browser opent VaultX en meteen Authentik (ben je daar al aangemeld, dan zie je niets). Daarna gaat de aanmelding terug naar de app; de extensie sluit het tabblad zelf. |
| Gsm (Android, iPhone) | *Eenmalige aanmelding voor bedrijven*. De SSO-identificatie vult de app zelf in (`vaultx`); vraagt ze erom, typ dan `vaultx`. Zie ook [bitwarden-gsm.md](bitwarden-gsm.md#inloggen-via-authentik-plugin-bitwarden-sso). |
| CLI | `bw login --sso`: de CLI opent je browser en wacht op `http://localhost:8065` (tot 8070). Op een server zonder browser: `bw login` of `bw login --apikey`. |

Daarna vraagt de app je **master password** om te ontgrendelen: dat maakt je items open op je
toestel, en Authentik kent het niet. Heb je op *Mijn kluis* een tweede stap ingesteld, dan vraagt de
app die ook, zoals bij gewoon inloggen. *Mijn kluis* > *Apparaten* toont bij zo'n app **via
Authentik**, en de auditlog `vault.login` met `via: authentik`.

**Lukt het niet?** De app toont waarom: de plugin staat uit, je Authentik-account hangt aan geen
VaultX-account, je hebt nog geen kluis, je account is gedeactiveerd, of Authentik weigerde (bv. geen
toegang tot de applicatie). `python -m app.cli doctor --only bitwarden-sso` telt de accounts die het
kunnen (zie [bewaking.md](bewaking.md)).

**Veiligheid**

- Elke soort app keert enkel terug naar zijn vaste adres: de extensie naar `/sso-connector.html` op
  VaultX zelf, de desktop-app naar `bitwarden://sso-callback` of `http://localhost:8065-8070`, de gsm
  naar `bitwarden://sso-callback`, de CLI naar `http://localhost:8065-8070`.
- De code die de app terugkrijgt, werkt één keer, 10 minuten lang, en enkel met de PKCE-sleutel van
  de app die de aanmelding startte. VaultX bewaart enkel de hash.
- Een app die zelf een aanmelding start, krijgt na jouw Authentik-login enkel versleutelde data:
  zonder je master password opent ze niets, de tweede stap van je kluis blijft gelden, en *Mijn
  kluis* toont **Nieuw apparaat aangemeld** (en ntfy meldt het, als dat aan staat).
- Wat VaultX bewust niet doet: geen *Key Connector* en geen *vertrouwde apparaten* (dan zou de server
  je sleutel kennen of bewaren), en geen nieuwe accounts via deze weg.

## Inloggen met apparaat (plugin `inloggen-met-apparaat`)

Met de plugin **Inloggen met apparaat** (*Instellingen > Plugins*, standaard uit) meld je je op een
toestel aan zonder je master password te typen: een ander toestel waar je al aangemeld bent, keurt
goed. Zoals bij Bitwarden en Vaultwarden.

**Zo werkt het**

1. Op het toestel dat wil aanmelden (de browserextensie, de desktop-app, de webkluis van Bitwarden of
   de gsm-app) vul je je e-mailadres in en kies je **Inloggen met apparaat**. De app toont een
   **vingerafdrukzin** van vijf woorden.
2. Je andere toestellen krijgen de vraag: de desktop-app en de extensie meteen (live sync), de gsm met
   een pushmelding (plugin *Pushmeldingen op gsm*) of bij het openen, de webkluis van VaultX bovenaan
   *Mijn kluis* > *Items* (binnen 10 seconden). Ze tonen het soort toestel, het IP-adres, het tijdstip
   en dezelfde vingerafdrukzin.
3. Klopt de zin met die op het nieuwe toestel, dan keur je goed. Het goedkeurende toestel versleutelt
   je user key met de publieke sleutel van het nieuwe toestel; VaultX ziet hem nooit. Weigeren kan ook.
4. Het nieuwe toestel opent je kluis meteen, zonder master password. Heb je op *Mijn kluis* een tweede
   stap ingesteld, dan vraagt het die nog (zoals Vaultwarden). *Mijn kluis* > *Apparaten* toont bij
   die app **via ander toestel**, de auditlog `vault.login` met `via: ander toestel`.

**Goedkeuren in de webkluis van VaultX.** Is je kluis open in VaultX, dan staat een aanvraag als gele
balk bovenaan *Items*: welk toestel, van welk IP-adres, wanneer, hoe lang ze nog geldt en de
vingerafdrukzin. **Weigeren** werkt meteen. **Bevestigen** opent een venster dat nog eens de zin toont
en je master password vraagt: de webkluis bewaart je user key enkel in een vorm die ze niet kan
uitlezen, en leidt hem daarom opnieuw af (zoals bij noodtoegang). Je wachtwoord verlaat de browser
niet; enkel de user key, versleuteld voor het nieuwe toestel, gaat naar VaultX. Het IP-adres is het
adres dat VaultX van de aanvraag zag, hetzelfde als in de auditlog.

**Regels**

- Enkel op een **toestel dat al eens aanmeldde** bij jouw kluis en niet ingetrokken is: zoals Bitwarden
  (*known devices only*). Op een nieuw toestel meld je dus één keer aan met je master password; daarna
  toont de app de knop. Een ingetrokken toestel (*Mijn kluis* > *Apparaten*) kan het niet meer.
- Een aanvraag geldt **15 minuten**, werkt **één keer** en enkel voor het toestel dat ze deed. Opnieuw
  versturen in de app vervangt de vorige aanvraag. Hoogstens 5 aanvragen tegelijk per kluis, en 10 per
  kwartier per IP-adres.
- Een fout op dit pad zegt niet of een account bestaat. Een foute toegangscode telt mee voor de grens
  op mislukte aanmeldingen per IP-adres en voor de tijdelijke vergrendeling van de kluis.
- Goedkeuren op de oude manier (met de master key, apps van voor 2024) weigert VaultX: werk de app bij.
- **Vergelijk altijd de vingerafdrukzin.** Een aanvraag die je niet zelf deed, weiger je: wie ze deed,
  heeft je e-mailadres en een toestel-id van jou, maar zonder jouw goedkeuring niets.
- Geen goedkeuring door een beheerder (*Trusted Device Encryption*): `/api/auth-requests/admin-request`
  bestaat niet.

**De WebSocket van het nieuwe toestel.** De extensie, de desktop-app en de webkluis van Bitwarden
wachten op het antwoord via `/notifications/anonymous-hub` (WebSocket, zonder token). Staat in NPM
*Websockets Support* aan, dan werkt dat vanzelf. Met een eigen `location` voor `/notifications/hub` in
Advanced moet ook `/notifications/anonymous-hub` de upgrade krijgen: *Systeemstatus* meldt het (controle
`live-sync`) en **Herstellen** zet het blok `vaultx:websockets` met beide paden. De gsm-apps vragen het
antwoord zelf op en hebben dat niet nodig.

## Ontgrendelen met een passkey (plugin `kluis-passkey`)

Met de plugin **Kluis ontgrendelen met een passkey** (*Instellingen > Plugins*, standaard uit) opent een
passkey de webkluis, *Notities* en de *Configs-kluis* zonder dat je je master password typt. Zoals
*Log in with passkey* van Bitwarden. Je master password blijft altijd werken. Alle soorten passkeys
naast elkaar: [passkeys.md](passkeys.md).

**Welke passkey.** Een passkey met de WebAuthn-uitbreiding **PRF**: een YubiKey 5 (firmware 5.2 of
nieuwer), Google Wachtwoordmanager op Android, de iCloud-sleutelhanger (iOS en macOS 18 of nieuwer),
Windows Hello op Windows 11, of een wachtwoordmanager die PRF doorgeeft. Kan de passkey het niet, dan
zegt VaultX dat bij het koppelen en bewaart het niets. Net als bij de tweede stap werkt een passkey
enkel op de domeinnaam van VaultX, niet via een IP-adres.

**Koppelen.** *Mijn kluis* > *Apps, apparaten en beveiliging* > kaart **Ontgrendelen met een passkey** >
**Passkey koppelen**: een naam, je master password en, als tweestapsverificatie aan staat, een code uit de
app of je herstelcode (leeg laten = bevestigen met een gekoppelde beveiligingssleutel). Daarna vraagt je
browser om de passkey, soms twee keer: één keer om hem te maken en één keer om zijn sleutel te lezen.

**Ontgrendelen.** Op *Items*, *Notities* of de *Configs-kluis* staat naast **Ontgrendelen** de knop
**Ontgrendelen met een passkey**. De passkey vraagt zijn pincode, vingerafdruk of gezicht; de tweede stap
van de kluis komt er niet bij (de passkey en je VaultX-sessie zijn er al twee, zoals bij Bitwarden).
*Apparaten* toont bij die webkluis **via passkey**; de auditlog schrijft `vault.login` of `vault.unlock`
met `via: passkey` en de naam van de passkey.

**Hoe het werkt.** Een passkey met PRF geeft voor dezelfde invoer altijd dezelfde 32 geheime bytes. Je
browser rekt die uit (HKDF-Expand, zoals een master key) en pakt er je user key mee in (EncString type
2). VaultX bewaart enkel dat ingepakte resultaat bij de passkey en ziet de 32 bytes nooit: de browser
stuurt geen uitbreidingsresultaten mee, en de server gooit ze weg als een client het toch doet.

| Wie heeft | Kan |
|---|---|
| een dump van de database | niets: de ingepakte sleutel vraagt de passkey |
| je VaultX-sessie | niets: de passkey met pincode of biometrie ontbreekt |
| je VaultX-sessie en je master password | geen passkey koppelen zonder ook je tweede stap |
| je passkey, zonder VaultX-sessie | niets: enkel een sessie krijgt een challenge |

**Regels**

- Koppelen vraagt het master password (de browser heeft je user key nodig) en, als die aan staat, de
  tweede stap: anders zou een nieuwe passkey die omzeilen. Een fout telt mee voor de tijdelijke
  vergrendeling van de kluis, net als een passkey die niet aanvaard wordt.
- Gebruikersverificatie (pincode of biometrie) is verplicht, bij koppelen en ontgrendelen. Hoogstens 10
  passkeys per kluis.
- **Master password wijzigen**, de sleutel van de kluis vervangen, noodtoegang overnemen of de kluis
  leegmaken haalt alle passkeys om te ontgrendelen weg: koppel ze daarna opnieuw.
- Een passkey weghalen kan altijd, zonder master password: dat sluit enkel een weg naar binnen.
- Elke nieuwe passkey verschijnt bij de **Beveiligingsmeldingen** bovenaan *Mijn kluis* (met naam en IP)
  en, als ntfy aan staat, als melding **Passkey om een kluis te ontgrendelen gekoppeld** (prioriteit 3,
  zonder naam van de passkey of van wie). Was jij het niet: haal hem weg en wijzig je master password.
- Enkel voor de webinterface van VaultX. De Bitwarden-apps kennen dit niet (`grant_type=webauthn` met
  een andere `client_id` dan `web` weigert VaultX).

## API-sleutel voor de CLI (`bw login --apikey`)

Voor scripts op een server, zonder master password in de shellgeschiedenis bij het inloggen.
*Mijn kluis > Apps, apparaten en beveiliging* > kaart **API-sleutel voor de Bitwarden-CLI**: geef
je master password en kies *Sleutel tonen* (de eerste keer wordt hij aangemaakt) of *Nieuwe
sleutel* (de oude werkt meteen niet meer). Ook de Bitwarden-apps kunnen hem tonen.

```bash
export BW_CLIENTID=user.…  BW_CLIENTSECRET=…
bw config server https://vaultx.example.com
bw login --apikey
export BW_SESSION=$(bw unlock --passwordenv BW_PASSWORD --raw)
```

Zoals bij Bitwarden vraagt inloggen met de sleutel geen tweede stap; de kluis blijft versleuteld
tot `bw unlock` met het master password. Foute pogingen tellen mee voor de tijdelijke blokkering,
en elke login staat in het auditlog (`vault.login`, methode `api_key`). VaultX bewaart de sleutel
versleuteld met de serversleutel.

## Send: tekst of bestand delen via een link

Een wachtwoord of wifi-code doorgeven aan iemand zonder VaultX-account: maak een **Send** in de
Bitwarden-extensie, de desktop- of mobiele app, of met de CLI. De ontvanger opent de link in de
browser (een publieke pagina van VaultX, zonder in te loggen) of met `bw send receive`.

Ook zonder app: in de webkluis (**Mijn kluis > Items**, knop **Sends…** onderaan links) maak je een
tekst- of bestand-Send, kopieer je de link en verwijder je Sends. Het bestand wordt in je browser
versleuteld voor het vertrekt.

### Eenmalige link en een kluisitem delen

- **Eenmalig** (vinkje bij een nieuwe Send): de link werkt één keer. Zodra de tekst opgehaald is,
  wist VaultX de versleutelde inhoud van de server; een bestand na de download (of een paar minuten
  na het opvragen, als de download nooit kwam). Daarna weigert de link, ook met de juiste sleutel.
  Via ntfy (plugin *Meldingen (ntfy)*) krijg je *Eenmalige link geopend*, zonder naam of inhoud.
- **Kluisitem delen**: bij een item **Delen via link…**. Je kiest welke velden meegaan
  (standaard gebruikersnaam, wachtwoord en website; TOTP-geheim, eigen velden en notities enkel
  als je ze aanvinkt; `vx:`-velden nooit), hoe lang de link geldig is (1 uur tot 30 dagen),
  eenmalig (standaard aan), een wachtwoord en of de inhoud pas na een klik zichtbaar is. De
  ontvanger ziet elk veld met een eigen kopieerknop. Wat de beheerder van een gedeelde kluis
  verbergt (wachtwoord, verborgen velden), kan je niet delen.
- **Eerst een klik**: een link die maar een beperkt aantal keer werkt, opent op de publieke
  pagina pas na **Openen**. Zo gebruikt een linkvoorbeeld in een chat-app of een virusscanner in
  je mail hem niet op.
- **Overzicht van links** (in **Sends…**): *Open links* met wanneer gemaakt, tot wanneer ze
  werken en wanneer laatst geopend, met **Intrekken** (de link werkt meteen niet meer en de inhoud
  is weg); *Niet meer open* met wat geopend, opgebruikt, verlopen of uitgezet is, en **Alles
  opruimen**.
- Een Bitwarden-app ziet een eenmalige Send als een Send met maximum 1; na het openen is de tekst
  leeg en kan je hem niet meer wijzigen. Zet je in een app een ander maximum, dan is hij niet meer
  eenmalig.

```bash
bw send -n "Wifi gasten" --maxAccessCount 3 --deleteInDays 2 --password zomer "wifi-geheim-2026"
bw send receive 'https://vaultx.example.com/#/send/<id>/<sleutel>' --password zomer
bw send -n "Offerte" --deleteInDays 7 -f offerte.pdf          # bestand delen
bw send receive '<link>' --output ./offerte.pdf
```

- **Versleuteld**: de tekst is versleuteld met een sleutel die enkel in het #-deel van de link
  staat. Browsers sturen dat deel nooit mee, dus VaultX (en NPM) ziet de sleutel nooit.
- **Grenzen**: verwijderdatum verplicht (hoogstens 31 dagen, daarna weg), optioneel een
  vervaldatum, een maximum aantal keer openen, *verbergen* (tekst pas na *Tonen*) en
  *e-mailadres verbergen*.
- **Wachtwoord**: de server krijgt enkel een PBKDF2-bewijs, nooit het wachtwoord. Na 10 foute
  pogingen is de Send een kwartier dicht. Een nieuw wachtwoord maakt uitgegeven toegang meteen
  ongeldig.
- **Audit**: `vault.send.create`, `update`, `remove_password`, `delete` en elke opening
  (`vault.send.access`, met IP-adres van de ontvanger). Wanneer een Send laatst geopend werd,
  staat ook in het overzicht van links.
- **Bestanden**: zelfde opslag en grenzen als bijlagen (`VAULTX_VAULT_ATTACHMENT_MAX_MB` per
  bestand; samen met je bijlagen binnen `VAULTX_VAULT_ATTACHMENT_STORAGE_MB`). De server bewaart
  enkel versleutelde bytes en een versleutelde bestandsnaam. Een Send waarvan het uploaden niet
  binnen het uur afgerond is, ruimt VaultX op. Elke download telt als een keer openen
  (`vault.send.access`); de downloadlink zelf is een paar minuten geldig.
- **Uploadgrootte in nginx**: de meegeleverde nginx-config laat voor `/api/sends/<id>/file/`
  dezelfde 110 MB toe als voor bijlagen. Draait VaultX via ClusterForge met een eigen
  nginx-template, zet daar dezelfde regel (zie [clusterforge.md](clusterforge.md)), anders krijg
  je bij grote bestanden *413*.
- **Niet (nog)**: e-mailverificatie van de ontvanger (VaultX verstuurt geen mail).
- Wil je Sends van buitenaf laten openen terwijl VaultX achter Authentik forward auth staat, laat
  dan `/send`, `/assets/`, `/identity/connect/token`, `/api/sends/access` en
  `/api/sends/<id>/<bestand>/download` zonder forward auth door.

## Noodtoegang

Voor als jou iets overkomt: een vertrouwd persoon (iemand met een eigen VaultX-kluis) kan na een
wachttijd je kluis **bekijken**, of als je dat toestaat **overnemen**. Alles in de webkluis,
*Mijn kluis > Items > Noodtoegang…*:

1. **Toegang geven**: e-mailadres van die persoon, wachttijd (1 tot 30 dagen), wat die persoon
   mag (*bekijken* of *overnemen*) en je master password. Je browser versleutelt je user key met de publieke sleutel van die persoon.
   Vergelijk eerst samen de **vingerafdrukzin**: vijf woorden die die persoon ook ziet in de eigen
   Bitwarden-app (*Accountbeveiliging* > *Vingerafdrukzin*) of hier bij *Noodtoegang* onder *Bij wie
   mag ik*. Geef enkel toegang als ze overeenkomen (zie *Vingerafdrukzin* bij [Gedeelde kluizen](#gedeelde-kluizen-organisaties-en-collecties)).
2. **Aanvragen**: de vertrouwde persoon kiest *Toegang aanvragen*. Bovenaan jouw kluis verschijnt
   een melding met *Weigeren* en *Nu goedkeuren*. Doe je niets, dan gaat de aanvraag na de
   wachttijd vanzelf door.
3. **Bekijken**: daarna ziet die persoon je items (naam, gebruikersnaam, wachtwoord, website),
   ontsleuteld in de eigen browser. Wijzigen kan niet.
4. **Overnemen** (enkel als je dat koos): de vertrouwde persoon kiest *Kluis overnemen…* en een
   nieuw master password. Die browser pakt je user key opnieuw in met dat wachtwoord (zelfde
   sleutelafleiding en e-mailadres als jij); VaultX ziet het wachtwoord niet. Daarna werkt je oude
   master password niet meer, worden al je apparaten afgemeld (ook *ontgrendelen via Authentik*)
   en gaat de tweestapsverificatie van je kluis uit, zoals bij Bitwarden. De vertrouwde persoon
   logt dan in een Bitwarden-app in met jouw kluis-e-mailadres en het nieuwe wachtwoord. Je
   VaultX-login via Authentik blijft wat hij is: daar komt die persoon niet mee binnen.

Van *bekijken* naar *overnemen* (of terug) kies je met *Wijzigen*; een lopende aanvraag vervalt
dan en moet opnieuw.

Je kan de toegang altijd **dichtzetten** (ook na goedkeuring) of **intrekken**. Elke stap staat in
de audit (`vault.emergency.grant`, `update`, `request`, `approve`, `reject`, `view`, `takeover`,
`revoke`). Reset de
vertrouwde persoon de eigen kluis (nieuw sleutelpaar), dan zie je *opnieuw bevestigen*.

Anders dan bij Bitwarden: geen e-mails maar meldingen in de webkluis en, met de plugin
[Meldingen (ntfy)](ntfy.md), op je gsm: bij de aanvraag, en met de plugin
[Verloopoverzicht](verloopoverzicht.md) ook 1 dag voor de toegang opengaat en als ze open is
(dringend bij *overnemen*), met *Opgelost* als je de aanvraag afhandelt. Die herinneringen gaan
enkel over de kluis van een instantiebeheerder (het ntfy-topic hoort bij de instantie). De
Bitwarden-apps tonen noodtoegang niet. Overnemen haalt je niet uit gedeelde kluizen: je user key blijft dezelfde,
dus die blijven gewoon werken.

## Kluisoverzicht voor beheerders

Instantiebeheerders zien onder **Kluizen** (zijbalk) per gebruiker: kluis actief en sinds wanneer,
de sleutelafleiding (met een waarschuwing **zwak** onder 600.000 PBKDF2-iteraties of 64 MiB Argon2id),
tweestapsverificatie (authenticator-app, beveiligingssleutels), aantal apparaten, laatste sync, aantal
items (en in de prullenbak), Sends, gedeelde kluizen, noodcontacten en of er een API-sleutel voor de CLI
is. Bij de kluis staat ook hoeveel **passkeys om te ontgrendelen** hij heeft (plugin *kluis-passkey*):
die openen de kluis zonder master password. Staat de plugin uit, dan zegt het overzicht erbij dat ze nu
niet werken. Bovenaan staat hoeveel kluizen nog geen tweestapsverificatie hebben, en hoeveel er een
passkey om te ontgrendelen hebben.

Nooit inhoud: geen itemnamen, sleutels of hashes, en geen namen van beveiligingssleutels of passkeys.
Dezelfde gegevens via de API:
`GET /api/v1/admin/vaults?q=&only_vault=true` (enkel beheerders). Tweestapsverificatie van iemands kluis
uitzetten doe je op de pagina van die gebruiker.

## Wat de server ziet en bewaart

| Gegeven | Hoe opgeslagen |
|---|---|
| Master password | Nooit ontvangen |
| Login-hash van de client | Nog eens gehasht: PBKDF2-SHA256, 600.000 iteraties, eigen salt |
| User key, private key | Versleuteld door de client (EncString type 2), onleesbaar voor VaultX |
| Items en mappen | Versleuteld door de client; VaultX bewaart ze ongewijzigd |
| Itemtype, map, favoriet, prullenbak, datums | Leesbaar (nodig om te synchroniseren) |

Verder:

- Access tokens zijn JWT's (HS256, sleutel afgeleid van `VAULTX_SECRET_KEY`),
  standaard 60 minuten geldig. Refresh tokens staan alleen als SHA-256 in de
  database, per apparaat. Een apparaat dat 30 dagen niets van zich liet horen,
  moet opnieuw inloggen.
- Na 10 foute master passwords op rij wordt de kluis 15 minuten vergrendeld.
- Een onbekend e-mailadres is bij prelogin niet te onderscheiden van een bekend adres, ook niet
  aan de rekentijd. Het krijgt vaste KDF-instellingen die uit het adres zelf volgen (een HMAC met
  een sleutel afgeleid van `VAULTX_SECRET_KEY`, zoals Bitwarden): meestal PBKDF2 met 600.000
  iteraties, soms Argon2id met 3 iteraties, 64 MiB en 4 threads. Dat zijn de twee instellingen die
  de webkluis maakt, dus een account met Argon2id valt niet op, en hetzelfde adres krijgt altijd
  hetzelfde antwoord (backlog 157). Wie via de API andere waarden koos, valt wel op.
- Elke login (ook mislukte) en elke wijziging aan items en mappen komt in de
  auditlog, zonder inhoud.
- Geen enkel antwoord van de API komt in een cache: elk antwoord krijgt
  `Cache-Control: no-store` en `X-Content-Type-Options: nosniff`, zoals bij Vaultwarden
  (enkel pictogrammen en bestanden die nooit wijzigen, mogen in de cache).

Instellingen (omgevingsvariabelen):

| Variabele | Standaard | |
|---|---|---|
| `VAULTX_VAULT_ENABLED` | `true` | `false` zet `/identity` en de Bitwarden-`/api` uit |
| `VAULTX_VAULT_ACCESS_TOKEN_MINUTES` | `60` | Levensduur access token |
| `VAULTX_VAULT_DEVICE_IDLE_DAYS` | `30` | Daarna opnieuw inloggen |
| `VAULTX_VAULT_MAX_FAILED_LOGINS` | `10` | Foute pogingen voor vergrendeling |
| `VAULTX_VAULT_LOCKOUT_MINUTES` | `15` | Duur van de vergrendeling |

Daarnaast remt het token-endpoint per IP-adres: na 30 mislukte pogingen (fout wachtwoord, fout
API-geheim, onbekende of verkeerd beveiligde Send) binnen een kwartier weigert VaultX dat adres een
kwartier lang, met `Retry-After`. Een tweede stap vragen of een verlopen refresh token telt niet
mee. De teller zit in het geheugen van de node; achter het VIP van ClusterForge is dat de actieve
node. Het IP komt van NPM via `set_real_ip_from` (zie #84).

De *prelogin* (`/identity/accounts/prelogin`, de KDF-instellingen van een e-mailadres, zonder login te
bevragen) heeft een snelheidsgrens: 60 aanvragen per minuut per IP-adres, daarboven `429` met
`Retry-After: 60` (backlog 148, zoals Vaultwarden 1.37.3). Een app vraagt het één keer per
aanmelding. De tellers vergeten een adres zonder pogingen in het laatste uur, zodat het geheugen niet
groeit met elk nieuw IP-adres.

## Importeren

Importeren werkt vanuit de apps zoals bij Bitwarden: in de browserextensie of
desktopapp via *Importeren*, of met de CLI:

```bash
bw import bitwardenjson export.json      # bv. een export uit Vaultwarden
bw import lastpasscsv lastpass.csv       # elk formaat dat de Bitwarden-apps kennen
```

De app versleutelt alles vóór het verzenden; VaultX bewaart de items en mappen in
één keer (alles of niets). Een import van een paar duizend items gaat in één verzoek;
nginx laat daarvoor tot 110 MB door op `/api/ciphers/import`.

## Websitepictogrammen

De apps tonen naast elk item het pictogram van de website. VaultX haalt het zelf
op (`/icons/<domein>/icon.png`), dus geen externe dienst ziet welke sites in je
kluis staan. Ter bescherming van je netwerk:

- privé-adressen (192.168.x.x, 10.x, ...) enkel voor domeinen die VaultX kent uit
  je NPM-koppelingen of de catalogus, zodat je eigen apps toch een pictogram krijgen;
- het adres wordt gecontroleerd vlak voor de verbinding, ook na een redirect;
- geen SVG, maximaal 256 kB, 5 seconden; resultaten worden een week bewaard (een gemist
  pictogram een uur).

**Eigen apps achter Authentik.** Staat er forward-auth voor een app, dan stuurt de domeinnaam
door naar de loginpagina van Authentik. Daarom probeert VaultX voor apps uit NPM eerst het
interne adres waar NPM naartoe doorstuurt (forward host en poort), en voor catalogus-apps met een
eigen poort (bv. Proxmox op `:8006`) die URL. Op die interne adressen controleert VaultX het
certificaat niet (vaak zelfondertekend); het haalt er enkel afbeeldingen op. Een eigen app die
naar een andere host doorstuurt, krijgt nooit het pictogram van die andere host.

**Geen pictogram** (of een IP-adres): VaultX geeft een neutraal grijs bolletje in plaats van een
404.

De foutmelding `insertBefore ... NotFoundError` in `bootstrap-autofill-overlay.js` komt uit het
invulmenu van de Bitwarden-extensie zelf (een pagina die haar DOM vervangt terwijl het menu
verschijnt); VaultX kan daar niets aan doen en het invullen werkt verder gewoon.

`VAULTX_VAULT_ICONS=false` zet dit uit (de apps tonen dan een standaardicoon en
VaultX maakt geen uitgaande verbindingen). De backend heeft wel uitgaande toegang
op poort 80/443 nodig.

## Bijlagen

Bijlagen toevoegen, openen en verwijderen werkt in alle apps en in de CLI
(`bw create attachment --file ... --itemid ...`). De app versleutelt het bestand
en de naam; VaultX bewaart de versleutelde blob in PostgreSQL (dus mee in de
nachtelijke back-up). Downloaden gebeurt via een link met een kort geldig,
ondertekend token, omdat de apps daar geen login meesturen.

| Variabele | Standaard | |
|---|---|---|
| `VAULTX_VAULT_ATTACHMENT_MAX_MB` | `100` | Maximum per bestand (Bitwarden: 500) |
| `VAULTX_VAULT_ATTACHMENT_STORAGE_MB` | `2048` | Totaal per gebruiker, en per gedeelde kluis |

Wie een eigen nginx-site gebruikt, moet de location voor
`^/api/ciphers/(import$|[^/]+/attachment)` met `client_max_body_size 110m`
overnemen uit `deploy/debian/nginx-vaultx.conf` (`update.sh` doet dat zelf).

## Tweestapsverificatie

Op **Mijn kluis → Tweestapsverificatie**: master password invullen, de QR-code
scannen met een authenticator-app (Aegis, 2FAS, Google Authenticator, Bitwarden
Authenticator, ...) en een eerste code invullen. Je krijgt dan eenmalig een
**herstelcode**: bewaar die buiten de kluis.

Daarna vragen de Bitwarden-apps na het master password een code. Met *Onthoud mij*
slaat een apparaat dat 30 dagen over. De CLI: `bw login <e-mail> --method 0 --code 123456`.

*Onthoud mij* vervalt op elk apparaat zodra je de tweede stap wijzigt: een authenticator-app of
beveiligingssleutel erbij of weg, tweestapsverificatie uit, of een login met de herstelcode
(backlog 147, zoals Vaultwarden). Ook een nieuw master password, *Overal afmelden* en een
afgemeld apparaat laten het vervallen. Vervang je een authenticator omdat de oude gelekt kan zijn,
dan vraagt dus elk apparaat opnieuw een code. De auditregel telt hoeveel apparaten het vergaten.

- Een code werkt maar één keer; foute codes tellen mee voor de vergrendeling
  (10 fouten = 15 minuten dicht, samen met foute master passwords).
- Het geheim staat versleuteld met `VAULTX_SECRET_KEY` in de database.
- Telefoon kwijt: log in een app in met de herstelcode als code (dat zet
  tweestapsverificatie uit), of zet ze uit op Mijn kluis met master password en
  herstelcode.
- Telefoon én herstelcode kwijt: een beheerder zet het uit met
  `DELETE /api/v1/users/{id}/vault-2fa`, of op de CT als root:
  `set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend` en
  `/opt/vaultx/venv/bin/python -m app.cli reset-vault-2fa jij@jouwdomein.be`.
  Het master password blijft altijd nodig.

Dit geldt voor de Bitwarden-apps, extensies, CLI en de webkluis op Mijn kluis. Voor
de VaultX-webinterface zelf beschermt Authentik je login (en voor gewone accounts
het VaultX-wachtwoord, eventueel met een beveiligingssleutel: zie docs/accounts.md).

### YubiKey, andere FIDO2-sleutels en passkeys (WebAuthn)

Naast (of in plaats van) de authenticator-app: op **Mijn kluis → Tweestapsverificatie →
Sleutel of passkey toevoegen**, een naam en je master password invullen en de sleutel
aanraken. Dat kan een YubiKey zijn (USB of NFC), een andere FIDO2-sleutel, of een passkey
(Windows Hello, je telefoon, een passkey-manager). Je kan er meerdere koppelen; koppel bij
voorkeur een tweede sleutel als reserve. De eerste tweede stap (sleutel of app) geeft de
herstelcode; er komt geen nieuwe als je er later iets bij zet. Hoe dit verschilt van de andere
passkeys in VaultX: [passkeys.md](passkeys.md).

- **Bitwarden-extensie** (Edge, Chrome, Firefox): na het master password kiest de extensie
  zelf "Beveiligingssleutel" en opent een tabblad op VaultX
  (`/webauthn-fallback-connector.html`). Klik daar op *Beveiligingssleutel gebruiken*, raak
  je YubiKey aan, en de extensie gaat verder. *Dit apparaat 30 dagen onthouden* werkt zoals
  bij de code. Via *Andere methode gebruiken* kan je ook de code uit de app of de
  herstelcode geven.
- **Webkluis** op Mijn kluis: na het master password vraagt de browser om de sleutel.
- **Mobiele apps** gebruiken `/webauthn-mobile-connector.html` (in de browser van je
  telefoon, NFC-YubiKey of passkey). Nog niet getest met de echte apps; de authenticator-app
  blijft daar de zekere keuze.
- **CLI** (`bw`): kent geen beveiligingssleutels; gebruik daar de authenticator-app of
  log in met de herstelcode.

**Enkel op de domeinnaam.** Een sleutel hoort bij een domein: standaard de host van
`VAULTX_PUBLIC_URL` (bv. `vaultx.example.com`), of `VAULTX_WEBAUTHN_RP_ID` als je die zet
(bv. `example.com` voor alle subdomeinen; doe dat vóór je sleutels koppelt, anders werken
ze niet meer). Open je VaultX via het IP-adres van de CT, dan kan de browser de sleutel
niet gebruiken; gebruik daar de code uit de app of de herstelcode. Zet de Bitwarden-apps
daarom op `https://vaultx.example.com` als server-URL.

Weghalen kan per sleutel, met je master password plus een bewijs dat je je tweede stap
nog hebt: een gekoppelde sleutel, de code uit de app of de herstelcode. Haal je de
laatste weg, dan staat tweestapsverificatie uit. Herstelcode gebruiken, de beheerder
(`DELETE /api/v1/users/{id}/vault-2fa`) of `app.cli reset-vault-2fa` halen ook alle
sleutels weg. Foute antwoorden van een sleutel tellen mee voor de vergrendeling.

VaultX bewaart per sleutel enkel de publieke sleutel en de teller. Elke challenge is
ondertekend met `VAULTX_SECRET_KEY`, geldt 5 minuten en werkt maar één keer.

## Master password wijzigen

Op **Mijn kluis → Master password wijzigen**. Je browser pakt je sleutel opnieuw in
met het nieuwe wachtwoord; je items, mappen, bijlagen en notities blijven gewoon
leesbaar. Passkeys om te ontgrendelen (plugin *kluis-passkey*) gaan weg; koppel ze opnieuw. Je kan er ook overstappen van PBKDF2 naar **Argon2id** (3 iteraties,
64 MiB, 4 threads, zoals de Bitwarden-standaard), wat kraken van een gelekte hash
veel duurder maakt. Na de wijziging worden alle apparaten afgemeld; log daar
opnieuw in met het nieuwe wachtwoord.

Argon2id draait in de browser als WebAssembly; daarom staat `'wasm-unsafe-eval'`
in de Content-Security-Policy (dat laat geen JavaScript-`eval` toe).

### Zwakke sleutelafleiding

Zit je kluis onder de standaard van Bitwarden, dan staat bovenaan *Mijn kluis* > *Apps, apparaten en
beveiliging* de kaart **Je kluis is zwakker beveiligd dan nodig**: PBKDF2 met minder dan 600.000
iteraties (bv. een kluis die uit Vaultwarden of een oude Bitwarden-account meekwam) of Argon2id met
minder dan 64 MiB geheugen (dat kan een Bitwarden-app instellen). Met je huidige master password en
**Overschakelen naar Argon2id** gaat je kluis naar Argon2id met 3 iteraties, 64 MiB en 4 threads. Je
master password blijft hetzelfde en je items blijven leesbaar; zoals bij elke wijziging van het master
password worden je apparaten afgemeld en gaan passkeys om te ontgrendelen weg. Dezelfde grens geeft
**zwak** in het [kluisoverzicht voor beheerders](#kluisoverzicht-voor-beheerders).

## Live synchronisatie

Wijzig je een item in de ene app, dan staat het meteen in de andere. De
desktop-app, de browserextensie en de webkluis houden daarvoor een WebSocket open
naar `/notifications/hub` (SignalR, zoals bij Bitwarden). VaultX stuurt daarover
enkel *wat* er veranderde (welk item of welke map), nooit inhoud; de app haalt het
item daarna zelf op. Een apparaat afmelden op Mijn kluis, het master password
wijzigen, de kluis wissen of de gebruiker deactiveren meldt de apps meteen af.

Wat je moet doen:

- **NPM**: zet op de proxy host van VaultX **Websockets Support** aan. Staat er in
  *Advanced* een eigen `location /` die zelf `proxy_set_header` zet (bv. voor een CSS-thema met
  `sub_filter`, of met `include conf.d/include/proxy.conf`), dan erft die de websocket-regels
  van NPM niet: nginx neemt `proxy_set_header` van hoger enkel over als een location er zelf
  geen heeft. Zet dan in Advanced een aparte location voor de hub:

  ```nginx
  location /notifications/hub {
      proxy_set_header Upgrade $http_upgrade;
      proxy_set_header Connection $http_connection;
      proxy_read_timeout 120s;
      include conf.d/include/proxy.conf;
  }
  ```
- **Eigen nginx-site** (en de nginx op de nodes bij ClusterForge): neem de location
  `/notifications/` over uit `deploy/debian/nginx-vaultx.conf` (`update.sh` doet dat zelf).

**Met één klik**: staat bij de melding **npm … websockets** op *Systeemstatus* de knop
**Herstellen…**, dan doet VaultX het voor je via NPM beheren (voorbeeld, controle en terugzetten; zie
[bewaking.md](bewaking.md)).

**Nakijken**: `python -m app.cli doctor` en *Systeemstatus* doen een WebSocket-handshake via
`VAULTX_PUBLIC_URL` (controle `live-sync`, zie [bewaking.md](bewaking.md)) en lezen de proxy host
van VaultX in NPM (`npm … websockets`). Zie je in de log van VaultX `GET /notifications/hub` met
404, dan liet een proxy de upgrade vallen; de controle zegt welke. Zonder geldig token weigert de
hub met 401 en de header `X-VaultX-Hub`, net als Bitwarden met 401.

Zonder WebSocket blijft alles werken zoals voorheen: de apps synchroniseren bij het
openen, na ontgrendelen en periodiek.

- De meldingen gaan via PostgreSQL (`NOTIFY` in dezelfde transactie): enkel na een
  geslaagde wijziging, en ook met meerdere VaultX-instanties.
- De apps zetten hun access token in de URL; nginx logt die location niet en
  VaultX vervangt het token in zijn eigen logs door `***`.
- **iPhone en Android** horen het via pushmeldingen van Apple en Google over de relay van
  Bitwarden: enkel met de plugin *Pushmeldingen op gsm* (standaard uit) en een gratis
  installatie-id en -sleutel van bitwarden.com/host (zie
  [bitwarden-gsm.md](bitwarden-gsm.md#pushmeldingen-plugin-push)). Zonder die plugin synchroniseren
  de mobiele apps bij inloggen, geregeld zolang ze ontgrendeld zijn, en met *Nu synchroniseren* (zie
  [bitwarden-gsm.md](bitwarden-gsm.md#synchroniseren-zonder-push)).

## Master password vergeten

Niemand kan het herstellen, ook een beheerder niet. Maak daarom op tijd een **herstelsleutel**:
*Mijn kluis > Apps, apparaten en beveiliging > Herstelsleutel*. Met je master password maakt de
browser een sleutel van 52 tekens (32 willekeurige bytes in base32) die je één keer ziet en
afdrukt. Uit die sleutel leidt de browser twee dingen af (HKDF-SHA256): een sleutel die je user key
inpakt, en een bewijs. VaultX bewaart enkel de ingepakte user key en een SHA-256 van het bewijs
(tabel `vault_recovery_keys`, migratie 0083); zonder het blad kan VaultX niets.

Vergeten? Meld je aan bij VaultX, ga naar dezelfde kaart (of klik *Master password vergeten?* op
het ontgrendelscherm) en typ de herstelsleutel en een nieuw master password. Dat kan enkel binnen
10 minuten na het aanmelden; na 5 foute sleutels een kwartier wachten. Daarna zijn alle apparaten
afgemeld, stuurt VaultX een ntfy-waarschuwing, en blijft de herstelsleutel geldig. Na een
sleutelrotatie werkt een oude herstelsleutel niet meer: maak dan een nieuwe. Wie je herstelsleutel
heeft én in je VaultX-account kan, kan je master password vervangen: bewaar hem dus apart van je
computer.

Zonder herstelsleutel kan je op **Mijn kluis** de kluis verwijderen en opnieuw activeren; alle
items gaan dan verloren en alle apparaten worden afgemeld. Had je [noodtoegang](#noodtoegang) met
*overnemen* ingesteld, dan kan je vertrouwde persoon een nieuw master password zetten en blijven je
items behouden.

## Bekende beperkingen van deze versie

Bewust nog niet gebouwd, in deze volgorde voorgesteld:

1. Tweestapsverificatie via e-mail, Duo of Yubico OTP (die laatste vraagt de cloud-API van
   Yubico; een YubiKey werkt wel als FIDO2-sleutel, zie hierboven).
2. Bitwarden-**v2-accounts** (XAES-256-GCM, COSE, signing keys, security state). Sinds
   Bitwarden 2026.11 krijgen *nieuwe* accounts op bitwarden.com die versleuteling; bestaande
   accounts worden later automatisch omgezet, met een protocol dat Bitwarden nog niet uitbracht.
   VaultX maakt kluizen zelf (v1) en zet geen feature flags aan (`featureStates` is leeg), dus de
   apps registreren of upgraden hier niet naar v2. Staan er toch v2-sleutels in
   `vault_accounts.account_keys_v2`, dan geeft VaultX ze volledig door in `accountKeys`
   (`signatureKeyPair`, `signedPublicKey`, `securityState`), zoals Bitwarden. Een echte upgrade
   vraagt ook XAES-256-GCM in de webkluis en de Invuller van VaultX; dat volgt zodra Bitwarden het
   upgradeprotocol uitbrengt.

De **sleutel van je kluis vervangen** (sleutelrotatie) kan sinds #329/#330 in de webkluis van
VaultX, niet vanuit een Bitwarden-app: zie [sleutelrotatie.md](sleutelrotatie.md). Daarna zijn alle
apps afgemeld; meld opnieuw aan.

Inloggen in de Bitwarden-apps via Authentik kan sinds #300-#302 (zie
[Inloggen via Authentik](#inloggen-via-authentik-plugin-bitwarden-sso)).

## Compatibiliteit bijhouden

De Bitwarden-clients veranderen maandelijks. VaultX meldt in `/api/config`
serverversie `2026.6.0`; de clients zetten op basis daarvan functies aan.
De vaste versie waarmee CI elke PR test, staat in `.github/bitwarden-cli-version`. Ze is gelijk
aan `BITWARDEN_TESTED` in `backend/app/services/vault_auth.py`; daarmee toont *Mijn kluis* >
apparaten *ouder dan getest* bij oudere Bitwarden-apps. Een test houdt de twee gelijk, en
`python .github/scripts/bitwarden_tested.py <versie>` hoogt ze samen op, met de geteste versie in
deze pagina, de README en `e2e/README.md`.
Werkt een nieuwe client niet: `e2e/bitwarden_e2e.py` draaien met `E2E_SERVER_LOG=info` en in de
serverlog kijken naar 404's op endpoints die de nieuwe client verwacht.
Zo is bijvoorbeeld `POST /api/accounts/key-management/user-key-id` ontdekt: CLI
2026.9.1 weigert in te loggen zonder dat endpoint.

Elke maandag draait de workflow **Nieuwste Bitwarden-CLI**
(`.github/workflows/bitwarden-latest.yml`) dezelfde test met `@bitwarden/cli@latest`. Faalt hij,
dan mailt GitHub je; de samenvatting van de run toont de versie en welke endpoints 404 of 405
gaven, en de serverlog staat als artefact bij de run. Met *Run workflow* start je hem ook zelf,
bv. voor je de Bitwarden-apps bijwerkt.

Slaagt een versie die nieuwer is dan de vaste, dan opent de job *ophogen* een PR
*Bitwarden-CLI &lt;versie> als geteste versie* (branch `bitwarden-cli/<versie>`). Die PR hoogt beide
samen op, en de job start er CI voor met *Run workflow*: een PR die de workflow zelf opent, start
geen CI. Alleen die job mag schrijven, en hij installeert niets van npm. Hij pusht ook geen
workflowbestand: dat mag het token van de workflow niet.

Om de PR te kunnen openen, moet in de repo *Settings > Actions > General > Allow GitHub Actions to
create and approve pull requests* aan staan. Staat dat uit, dan staat de branch toch klaar, en geeft
de samenvatting van de run een link om de PR zelf te openen.

## Endpoints

`/identity/accounts/prelogin/password` (en het oude `/prelogin`),
`/identity/connect/token` (`password`, ook met `authRequest` voor *Inloggen met apparaat*, `refresh_token`,
`client_credentials`, `send_access`, met de plugin *Bitwarden-apps via Authentik*
`authorization_code` en, voor de webkluis van VaultX met de plugin *Kluis ontgrendelen met een passkey*,
`webauthn`), `/identity/sso/prevalidate`,
`/identity/connect/authorize` en `/api/organizations/domain/sso/verified` (zelfde plugin),
`/api/config`, `/api/sync`, `/api/settings/domains` (equivalente domeinen), `/api/accounts/profile`, `/api/accounts/revision-date`,
`/api/accounts/key-management/user-key-id`, `/api/accounts/verify-password` (oudere apps, bv. bij
exporteren), `/api/accounts/password-hint` (antwoordt dat VaultX geen hint bewaart, voor elk adres
hetzelfde), `/api/devices`, `/api/devices/knowndevice` (zonder de plugin *Inloggen met apparaat* altijd "nee"),
`/api/auth-requests` (`POST` zonder token, `GET`, `GET .../pending`, `GET` en `PUT .../{id}`,
`GET .../{id}/response?code=` zonder token; plugin *Inloggen met apparaat*),
`/api/devices/identifier/{id}/token` en `.../clear-token` (pushtoken van de mobiele apps: bewaard en
bij de relay van Bitwarden aangemeld met de plugin *Pushmeldingen op gsm*, anders aanvaard en niet
bewaard), `/api/notifications` (meldingencentrum van de apps: altijd leeg, VaultX meldt via
zijn eigen meldingen en ntfy), `/api/organizations/{id}/export` (hele gedeelde kluis, eigenaars en
beheerders),
`/api/ciphers` (aanmaken, lezen, wijzigen, gedeeltelijk wijzigen, prullenbak,
terugzetten, verwijderen, verplaatsen, archiveren en uit het archief halen, ook in bulk),
`/api/ciphers/import`,
`/api/ciphers/{id}/attachment/...` (v2, upload, download, renew, verwijderen),
`/api/folders`, `/api/sends` (lijst, maken, wijzigen, `remove-password`, verwijderen),
`/api/sends/access` (openen met een token uit `grant_type=send_access`, en het oude
`/api/sends/access/{id}`), bestand-Sends (`/api/sends/file/v2`, uploaden en vernieuwen op
`/api/sends/{id}/file/{fileId}`, ophalen via `/api/sends/access/file/{fileId}`), `/icons/{domein}/icon.png` en de WebSocket `/notifications/hub`
(SignalR, MessagePack of JSON; `POST /notifications/hub/negotiate`), met de plugin *Inloggen met
apparaat* ook `/notifications/anonymous-hub`.

### Wat de apps vragen en VaultX bewust niet kent

De officiële CLI en de apps van 2026 kennen veel meer paden (backlog 164: naast de routes van
VaultX gelegd, met de CLI-test op 2026.11.1 zonder enige 404). Wat een app voor een persoonlijke
of gedeelde kluis nodig heeft, staat hierboven. De rest bestaat bewust niet:

| Pad | Waarom niet |
|---|---|
| `/api/auth-requests/admin-request` | Goedkeuring door een beheerder hoort bij *Trusted Device Encryption*: dan zou de server je sleutel bewaren. *Inloggen met apparaat* tussen je eigen toestellen bestaat wel (plugin, zie hierboven). |
| `/api/two-factor/...` | De tweede stap stel je in op *Mijn kluis* in VaultX. E-mail, Duo en Yubico OTP bestaan niet (zie *Bekende beperkingen*). |
| `/api/emergency-access/...` | Noodtoegang zit in VaultX zelf (zie *Noodtoegang*). |
| `/api/organizations/...` (leden, uitnodigen, beleid, *verlaten*) | Wie lid is, komt uit Authentik of uit de organisatiepagina van VaultX. Enkel `.../export` bestaat, en `domain/sso/verified` voor de SSO-identificatie (plugin *Bitwarden-apps via Authentik*). |
| `/api/ciphers/import-organization` | Importeren rechtstreeks in een gedeelde kluis kan niet: importeer in je eigen kluis en deel daarna (*Delen…* of `bw move`). |
| `/api/accounts/password`, `.../kdf`, `.../set-password`, `.../key-management/rotate-user-account-keys` | Master password, sleutelafleiding en de sleutel van je kluis (sleutelrotatie, [sleutelrotatie.md](sleutelrotatie.md)) wijzig je op *Mijn kluis* in VaultX. |
| `/api/accounts/avatar`, `PUT .../profile`, `.../security-stamp`, `.../verify-email`, `.../delete-recover`, premium en facturen | Horen bij de webkluis van Bitwarden of bitwarden.com. Je naam komt uit Authentik; alle apparaten afmelden kan op *Mijn kluis*. |
| `/api/hibp/breach` | Rapport van de Bitwarden-webkluis. VaultX heeft *Wachtwoordgezondheid*. |
| `/api/tasks`, `/events/collect`, web push | De apps vragen ze enkel als de server ze aanzet (*Access Intelligence* van een organisatie, `useEvents`, `pushTechnology`). VaultX zet ze niet aan. |

VaultX-eigen API voor de webinterface: `GET/POST /api/v1/me/vault`,
`POST /api/v1/me/vault/reset` (kluis verwijderen: master password, of zonder als je
binnen 10 minuten opnieuw bent ingelogd), `POST /api/v1/me/vault/unlock`, `POST /api/v1/me/vault/password`,
`POST /api/v1/me/vault/2fa/{setup,enable,disable}`, `GET/PUT /api/v1/me/vault/domains` (equivalente domeinen),
`GET/POST /api/v1/me/vault/unlock-passkeys`, `POST .../options`, `POST .../challenge`, `POST .../unlock` en
`DELETE .../{id}` (plugin *Kluis ontgrendelen met een passkey*, enkel met een VaultX-sessie),
`POST /api/v1/me/vault/devices/{id}/revoke` en (beheerder)
`DELETE /api/v1/users/{id}/vault-2fa`.

## Archiveren

De Bitwarden-apps (sinds eind 2025) en `bw archive item <id>` archiveren een item: het verdwijnt
uit de lijst en uit het invullen, maar blijft in je kluis en in een export. Terughalen kan in de
app, met `bw restore item <id>` of in de webkluis: *Archief* in de zijbalk (verschijnt zodra er iets
in staat), dan **Uit het archief halen**. De webkluis archiveert ook zelf (**Archiveren** bij een
item), en de Invuller vult gearchiveerde items niet in (0.9.1, filter *Archief* op het tabblad
*Kluis*). Gezondheid en verloop tellen ze wel mee: het wachtwoord bestaat nog.

Niet voor items in de prullenbak (backlog 165). Een item van een gedeelde kluis archiveer je, zoals
in Bitwarden, enkel voor jezelf (backlog 168): het verdwijnt uit jouw lijst, de anderen van de gedeelde
kluis zien het gewoon, en het item zelf verandert niet (geen nieuwe versie, geen melding bij de
anderen). Dat kan ook met enkel leesrecht. Wie zo'n item bewerkt, haalt niemand uit het archief. Een
gearchiveerd eigen item delen, of een item gearchiveerd aanmaken in een gedeelde kluis, houdt het in
het archief van wie dat deed. Wordt het item definitief verwijderd, dan verdwijnt het ook uit ieders
archief. De audit noteert `vault.item.archive` en `vault.item.unarchive` (bij een gedeeld item met
`enkel_voor_jou`). Bij de update naar migratie 0058 komen items van een gedeelde kluis die vroeger
toch een archiefdatum kregen (via de Bitwarden-apps, vóór backlog 165) weer gewoon in de lijst.

## Prullenbak automatisch legen

Standaard blijft alles in de prullenbak tot jij het definitief verwijdert. Wil je het gedrag van
Bitwarden (na 30 dagen weg), zet dan in de env-file:

    VAULTX_VAULT_TRASH_DAYS=30

Elke zes uur verwijdert VaultX dan persoonlijke en gedeelde items die langer in de prullenbak
liggen, met hun bijlagen. Net als bij zelf verwijderen blijft er een versleutelde versie bewaard
(zie hieronder, `item-history` toont ze met reden `trash_purge`), elke verwijdering staat in de
audit (`vault.item.purge`) en de apps krijgen meteen een melding. Eerst kijken wat er weg zou gaan:

    /opt/vaultx/venv/bin/python -m app.cli purge-trash --days 30 --dry-run

Zonder `--dry-run` ruimt hetzelfde commando meteen op, ook als de instelling uit staat.

## Vorige versies van items (niets gaat stil verloren)

Sinds migratie `0016_itemversies` bewaart VaultX vóór elke wijziging en vóór elk
definitief verwijderen de vorige stand van een item in `vault_cipher_versions`
(versleuteld, zoals het item zelf; de server kan ze niet lezen). Per item blijven de
50 jongste versies bewaard. Een kluis verwijderen wist ook de versies.

Bekijken en terugzetten, op de server als root:

    set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
    /opt/vaultx/venv/bin/python -m app.cli item-history jonas@example.com
    /opt/vaultx/venv/bin/python -m app.cli item-history jonas@example.com --item <item-id>
    /opt/vaultx/venv/bin/python -m app.cli item-restore jonas@example.com <versie>

`item-history` toont per versie wanneer en door welk apparaat ze vervangen werd en welke
velden ingevuld waren (bv. `totp`), nooit de inhoud. `item-restore` zet de versie terug als
**extra** item naast het huidige; er wordt niets overschreven. Synchroniseer daarna je
apps, kijk welke versie klopt en verwijder de andere.

Verder:

- Een opslag vanaf een verouderde kopie wordt geweigerd (de client vraagt dan om te
  synchroniseren). De controle gebeurt onder de lock op de kluis en op de milliseconde,
  dus twee gelijktijdige opslagen van dezelfde kopie kunnen niet allebei winnen.
  Nieuwere Bitwarden-clients die via de Bitwarden-SDK opslaan (bv. de CLI vanaf 2026.11)
  sturen de revisie afgekapt op hele seconden; dan geldt de controle op de seconde. Een
  gewijzigd item krijgt daarom altijd een revisie in een latere seconde dan zijn vorige
  (bij snel na elkaar opslaan hoogstens een seconde in de toekomst), zodat ook voor die
  clients twee opslagen van dezelfde kopie niet allebei winnen.
- Het auditlog (`vault.item.update`) noteert het apparaat, het versienummer, of de client
  geen revisiedatum meestuurde (`revisiecontrole: ontbrak`) en welke ingevulde velden een
  opslag leegmaakte (`verwijderde_velden`, bv. `login.totp`). Geweigerde opslagen staan er
  met `outcome = denied`.
