# Runbook: is de server overgenomen?

Voor als je vermoedt dat iemand anders een VaultX-node, de database of de VaultX-host in NPM in
handen had: een onbekende login, een node die een andere commit draait dan jij uitrolde, een
wijziging die niemand deed. Werk de stappen in volgorde af en noteer telkens het tijdstip.

Niet voor een verloren gsm of laptop (daar volstaat *Mijn kluis* > *Apps, apparaten en beveiliging* >
**Overal afmelden**) en niet voor één gelekt wachtwoord van een site.

## Waaraan je het merkt

| Waar | Wat |
|---|---|
| ntfy (kanaal `vaultx`) | *Login zonder Authentik van buitenaf* of *Nieuw toestel bij een kluis* die jij niet deed, een export of noodkit die jij niet maakte, *Noodtoegang aangevraagd* door iemand onverwacht, of *Auditlog: keten gebroken*. Deze meldingen staan buiten VaultX: wie de server heeft, kan ze niet meer terughalen. |
| *Mijn kluis* > *Apps, apparaten en beveiliging* | Een toestel dat je niet kent, of een toestel dat aanmeldde **via ander toestel** of **via Authentik** terwijl jij dat niet deed. |
| *Audit* | `user.admin_changed`, `user.created`, `user.identity_linked`, `integration.updated`, `plugin.updated`, `api_key.create`, `browser_extension.upload`, `vault.export`, `vault.auth_request.approve`, wijzigingen aan NPM-hosts (`npm_host.*`) of een uitrol van een SSO-plugin (`sso_plugin.*`) die niemand deed. **Keten controleren** (of de dagelijkse controle `audit` in *Systeemstatus*) meldt een regel die niet klopt. |
| *Systeemstatus* (of `python -m app.cli doctor` per node) | **nodes**: een node met een *andere commit* dan de merge commit die je in ClusterForge zette; **migraties**: de database is nieuwer dan de code. |
| De Bitwarden-apps | Ze melden je onverwacht af, of vragen opnieuw je tweede stap terwijl je niets wijzigde. |
| De webkluis | Een vraag om je master password op een vreemd moment, of een melding `security.csp_violation` in de audit (de browser hield een script tegen). |
| Authentik, NPM, ClusterForge | Een beheerder, token, flow of redirect-URI die je niet kent (Authentik: *Events*); een proxy host waarvan de upstream, het certificaat of de forward auth veranderde (NPM: *Audit Log*); een andere versie of env-waarde op de cluster (ClusterForge). |

## Wat je dan nog beschermt

Je kluis, notities en de Configs- en SSH-kluis zijn **end-to-end versleuteld**. Wie de server heeft,
heeft enkel versleutelde data, je versleutelde user key en een hash van je master password (de
server hasht wat de app stuurt nog eens met PBKDF2, 600.000 iteraties). Om iets te lezen moet hij
je master password raden, voor elke poging door je KDF heen (PBKDF2 of Argon2id). Een lang, uniek
master password is hier de echte bescherming.

Daarbovenop, voor de eigen clients van VaultX (webkluis en Invuller), zie ook
[bitwarden-meldingen-2026.md](bitwarden-meldingen-2026.md#een-kwaadaardige-server-eth-zürich-februari-2026):

- **KDF-minimum**: ze weigeren PBKDF2 onder 600.000 iteraties en een te zwakke Argon2id. Een server
  kan ze dus niet laten aanmelden met een goedkoop te kraken afleiding. De Bitwarden-apps aanvaarden
  PBKDF2 vanaf 5.000 iteraties: daar telt de sterkte van je master password nog meer.
- **MAC**: ze aanvaarden enkel versleuteling met een MAC (EncString type 2) en controleren die vóór
  het ontsleutelen. Een server kan geen versleutelde tekst ongemerkt aanpassen.
- **Vingerafdrukzin**: bij het bevestigen van een lid van een gedeelde kluis, bij noodtoegang en bij
  inloggen met apparaat versleutelt je browser voor een publieke sleutel die de server geeft. Vergelijk
  de vijf woorden altijd via een ander kanaal (telefoon, naast elkaar): een sleutel van de server zelf
  geeft andere woorden.
- **Notities**: een server die de inhoud van twee notities verwisselt, valt op (de browser meldt het).
  Velden van kluisitems verwisselen kan wel, zoals bij Bitwarden zelf.

Wat **niet** beschermt is:

- **De code van de webkluis.** Die komt van de server. Wie de server heeft, kan een webkluis serveren
  die je master password meeleest zodra je ontgrendelt (ook in *Notities*, de *Configs-kluis* en de
  *SSH-kluis*). Hetzelfde geldt voor wat je van de server downloadt: de Invuller (de zip voor
  Chromium) en de Obsidian-plugin VaultX Sync. De Bitwarden-apps uit de winkels hebben dat probleem niet.
- **Wat VaultX met `VAULTX_SECRET_KEY` versleutelt**: de geheimen van de integraties, het wachtwoord
  van het NPM-account, client secrets van automatische login, het bind-wachtwoord voor LDAP en de
  geheimen van je authenticator-app (tweede stap). Wie de server had, kende die.

## Wat je doet

### 1. Afsluiten

1. Zet in NPM de proxy host van VaultX uit (*Disable*), zodat niemand er van buitenaf nog bij kan.
2. Lijkt een node zelf overgenomen, stop dan VaultX op elke node: `systemctl stop cf-vaultx`.
3. **Ontgrendel niets in de browser** (webkluis, Notities, Configs-kluis, SSH-kluis) en installeer of
   update niets van de server tot stap 4 klaar is. De Bitwarden-apps houden een offline kopie van je
   kluis bij: daarmee kan je verder (alleen lezen).
4. Rol geen SSO-plugin uit via SSH: een overgenomen server kan het wachtwoord dat je daar typt meelezen.

### 2. Bewijs bewaren

Vóór je iets terugzet of wist, op een andere machine dan de nodes:

- een dump van de huidige database (`pg_dump -Fc`, zoals in [backup.md](backup.md)), apart van je
  gewone back-ups;
- `journalctl -u cf-vaultx` van elke node en de logs van nginx op de nodes;
- een export van de auditlog (*Audit* > **Exporteren (CSV)**, of uit de dump), de *Events* van
  Authentik, de *Audit Log* van NPM en de meldingen in ntfy (72 uur in de cache).

### 3. Sinds wanneer?

Zoek het eerste vreemde moment: de oudste vreemde regel in de audit, ntfy, Authentik of NPM, of de
eerste node met een andere commit. Alles wat daarna in VaultX veranderde, is verdacht. Elke back-up van
vóór dat moment is een kandidaat voor stap 5.

### 4. Een schone VaultX

1. Bouw de nodes opnieuw in ClusterForge, met als *Versie van VaultX* een merge commit die je kent
   (nooit `main`). Vertrouw de bestaande nodes niet meer.
2. Nieuwe **`VAULTX_SECRET_KEY`** (64 willekeurige tekens) en een nieuw wachtwoord voor de
   databasegebruiker. Met een nieuwe sleutel is elk geheim uit de lijst hierboven onleesbaar: dat is de
   bedoeling, je vult ze in stap 6 opnieuw in. Aangemelde browsers en Bitwarden-apps blijven wel
   aangemeld (hun sessies hangen niet aan die sleutel): die meld je af in stap 7.
3. Controleer per node: `python -m app.cli doctor` geeft **nodes OK** (overal dezelfde commit).

### 5. Terugzetten uit een dump

Veranderde er sinds het eerste vreemde moment iets in je data (items, notities, gebruikers,
organisaties), zet dan een dump van **vóór** dat moment terug:

1. Exporteer eerst je kluis in een Bitwarden-app met een recente kopie (*Exporteren*, JSON met een
   wachtwoord), zodat je ziet wat er sindsdien bijkwam. Behandel die export als verdacht en bewaar ze
   niet langer dan nodig.
2. Controleer de dump: `python -m app.cli verify-backup --into vaultx_verify --upgrade <dump>`
   (zie [backup.md](backup.md#controleren-of-een-back-up-terug-te-zetten-is)). Met de nieuwe
   `VAULTX_SECRET_KEY` faalt de controle *geheime sleutel* (de oude NPM-wachtwoorden gaan niet open);
   dat klopt.
3. Zet hem terug zoals in [backup.md](backup.md#terugzetten) en zet daarna met de hand terug wat
   sindsdien echt van jou bijkwam.

### 6. Geheimen buiten VaultX vernieuwen

Vernieuw wat VaultX kende en vul het nieuwe geheim in op *Integraties* (of in ClusterForge voor de
env-waarden):

| Wat | Waar je het vernieuwt |
|---|---|
| API-token van VaultX in Authentik | Authentik: oude token verwijderen, nieuwe maken met dezelfde rechten ([authentik.md](authentik.md)). Kijk ook na wat die token deed: beheerders, tokens, flows, providers en outposts. |
| Client secret van de OIDC-provider van VaultX | Authentik: provider van VaultX > nieuw client secret; in ClusterForge `VAULTX_OIDC_CLIENT_SECRET`. Kijk de redirect-URI's na. |
| Wachtwoord van het NPM-account van VaultX | NPM: nieuw wachtwoord; in VaultX de NPM-koppeling opnieuw invullen. Kijk elke proxy host na (upstream, certificaat, Advanced, forward auth). |
| Bind-account van de LDAP-outpost | Authentik: nieuw wachtwoord; in VaultX *LDAP-outpost* opnieuw invullen en **Bind testen**. |
| Client secrets van automatische login | Per app opnieuw invullen ([autologin.md](autologin.md)). |
| Token van ntfy | ntfy: nieuw token voor het app-account; in ClusterForge `NTFY_TOKEN` of op *Integraties*. |
| Installatie voor pushmeldingen | Nieuwe installatie-id en -sleutel op bitwarden.com/host ([bitwarden-gsm.md](bitwarden-gsm.md)). |
| Token en wachtzin van de sync met media | Samen met media vernieuwen ([media-sync.md](media-sync.md)). |
| API-sleutels voor dashboards (`vxk_…`) | Op je gebruikerspagina alle sleutels intrekken en nieuwe maken. |
| API-sleutel voor de Bitwarden-CLI | *Mijn kluis* > *API-sleutel voor de Bitwarden-CLI* > **Nieuwe sleutel**. |

De doelen van je SSO-plugins: kijk in *SSO* > *SSO-plugins* of **Nakijken op het toestel** wijzigingen
toont, en rol pas opnieuw uit op de schone VaultX.

### 7. Je account en je kluis

Op de schone VaultX, via het adres op het LAN (de proxy host in NPM staat nog uit), voor elke gebruiker
(andere gebruikers doen stap 2 tot 5 zelf):

1. **Tweede stap opnieuw instellen.** De geheimen van je authenticator-app waren gekend en werken met de
   nieuwe sleutel niet meer. Zet ze eerst op een node terug: `python -m app.cli reset-vault-2fa <e-mail>`
   en `python -m app.cli reset-login-2fa <login>`.
2. **Overal afmelden** (*Mijn kluis* > *Apps, apparaten en beveiliging*). Sessies en apparaten uit de
   dump zijn nog geldig, ook met een nieuwe `VAULTX_SECRET_KEY`. Dit meldt elke browser, elke
   Bitwarden-app en elk apparaat dat met Authentik ontgrendelt af, en "2FA onthouden" vervalt. Meld
   daarna opnieuw aan en kijk de lijst met apparaten na: die moet leeg zijn (afgemelde apparaten
   staan apart).
3. Stel je tweede stap opnieuw in, met een nieuwe QR-code en nieuwe herstelcodes. Kijk ook de lijst met
   beveiligingssleutels na en verwijder er een die je niet kent.
4. **Master password wijzigen** (*Mijn kluis* > **Master password wijzigen**, met Argon2id).
5. **Wie mag erbij**: noodtoegang (wie, welk soort, wachttijd), leden van gedeelde kluizen en wie op
   bevestiging wacht, teams en beheerders op *Gebruikers*. Verwijder alle Sends.
6. Zet de proxy host in NPM weer aan. Log in de Bitwarden-apps opnieuw in, installeer de Invuller en
   VaultX Sync opnieuw vanaf de schone VaultX (*Browserextensies*), en kijk of de vingerafdrukzin in je
   apps dezelfde is als in de webkluis.

### 8. Was je master password in gevaar?

Ontgrendelde je iets in de browser terwijl de server niet te vertrouwen was, of typte je je master
password in iets dat van de server kwam, ga er dan van uit dat **je master password en je user key
gekend zijn**. Een nieuw master password alleen helpt dan niet: dat pakt dezelfde user key enkel
opnieuw in, en wie die sleutel en een oude kopie van de database heeft, leest alles. Dan:

1. Verander de **wachtwoorden in je kluis zelf**, te beginnen met wat het meest openzet: Authentik,
   Proxmox, OPNsense, NPM, je e-mail, de bank. Voor NPM, Proxmox en OPNsense kan VaultX dat zelf
   ([wachtwoorden roteren](bitwarden.md#wachtwoorden-roteren-npm-proxmox-opnsense)). Maak ook nieuwe
   SSH-sleutels en haal de oude uit `authorized_keys`, en vervang de geheimen in je Configs-kluis.
2. **Vervang de sleutel van je kluis**, pas als de server weer schoon is (stap 7): *Mijn kluis* >
   **Master password wijzigen**, vink **Ook de encryptiesleutel van mijn kluis vervangen** aan en kies
   meteen een nieuw master password. Klik daarna op **Back-up nu wissen**: die back-up is met de oude
   sleutel versleuteld. Items, mappen, Sends, notities, de Configs-kluis en noodtoegang krijgen zo een
   nieuwe sleutel, zonder export en import. Zie [sleutelrotatie.md](sleutelrotatie.md).
3. Het **sleutelpaar** blijft daarbij hetzelfde (en dus ook je vingerafdrukzin), en wie je oude user
   key had, kon ook je private key lezen. Gedeelde kluizen (hun sleutel staat versleuteld met je
   publieke sleutel) maak je daarom opnieuw: nieuwe gedeelde kluis, items verhuizen, de oude
   verwijderen. Wil je ook een nieuw sleutelpaar, dan kan dat enkel met een nieuwe kluis: exporteer in
   een Bitwarden-app (JSON met een wachtwoord), maak de kluis leeg (*Mijn kluis* > *Apps, apparaten en
   beveiliging* > **Kluis leegmaken**), activeer ze opnieuw met een nieuw master password en importeer
   in de extensie of de desktop-app (*Importeren*, zie [bitwarden.md](bitwarden.md#importeren)).
   Notities en de Configs-kluis exporteer je dan vooraf apart (de kluis leegmaken wist ze), en
   noodtoegang stel je opnieuw in.

Gebruikte je tijdens die periode enkel de Bitwarden-apps uit de winkels, dan volstaan stap 6 en 7.

### 9. Achteraf

- Zet ntfy aan als dat nog niet zo was, met de meldingen van *Wat je merkt* hierboven.
- Laat `verify-backup` elke nacht lopen en bewaar back-ups en exports van de auditlog op een andere
  machine.
- Schrijf op wat er gebeurde en vanaf wanneer, voor de volgende keer.

## Wat je nooit doet

- Een verdachte node "even opkuisen" en laten draaien: bouw opnieuw vanaf een gekende commit.
- Je master password typen in de webkluis van een server die je niet vertrouwt.
- De oude `VAULTX_SECRET_KEY` of oude tokens hergebruiken op de schone VaultX.
- Bewijs wissen vóór stap 2, of een dump terugzetten in de live database zonder eerst `verify-backup`.
