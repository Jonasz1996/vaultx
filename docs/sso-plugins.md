# SSO-plugins: eigen SSO-scripts per app, uitgerold via SSH

Sommige apps hebben geen eigen OIDC- of LDAP-login die genoeg is, of je wil er een knop
*Inloggen met Authentik* bij. Daarvoor schrijf je een klein script of een plugin voor die app.
VaultX houdt die bij (register met versies) en rolt ze uit via SSH (menu **SSO** > tab **SSO-plugins**,
enkel voor instantiebeheerders; plugin *SSO-plugins* bij *Instellingen > Plugins*).

De eerste plugin: **OPNsense: knop Inloggen met Authentik** (bron: aiverslag
`opnsense-authentik-sso`, installer `513c2be`). Ze voegt op de loginpagina van OPNsense een knop
toe via de SSO-haak van de community-editie: OIDC met PKCE als *public client* (geen client secret
op de firewall), koppelt enkel expliciet aan bestaande lokale gebruikers (`jonas=root`), weigert
uitgeschakelde gebruikers, en MFA gebeurt in Authentik. **Het gewone loginformulier blijft staan.**

De tweede: **Home Assistant: knop Inloggen met Authentik (sso_login)**, de custom integratie
`sso_login` 0.1.0 uit het media-project. Die rolt VaultX **niet** zelf uit: zie
[Home Assistant](#home-assistant-uitrol-via-clusterforge) hieronder.

## Zo gaat een uitrol

1. **Toestel toevoegen**: naam, SSH-adres, poort, gebruiker (`root`), adres van de webinterface,
   `client_id` (slug van de app in Authentik), de koppeling `authentik-gebruiker=lokale-gebruiker`
   en de verplichte groep (standaard `firewall-admins`). De issuer volgt uit Authentik bij
   *Integraties*, of je vult hem zelf in.
2. **Host key**: *Uitrollen…* > *Host key ophalen*. Vergelijk de vingerafdruk met de console van
   het toestel (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`) en bevestig. Daarna controleert
   VaultX die sleutel bij elke verbinding; verandert hij, dan weigert VaultX tot je hem opnieuw
   bevestigt.
3. **Authentik**: het venster toont wat de provider nodig heeft (client type *Public*, grant type
   *authorization_code*, redirect URI `https://<toestel>/authentik-sso/callback.php`, scopes) en
   de applicatie (slug = `client_id`, binding op de groep).
4. **SSH-login**: wachtwoord intypen of een private key plakken, en bevestigen dat je met een lokaal (break-glass) account op het
   toestel binnenkomt. Is het toestel gekoppeld aan een app op de SSO-migratiepagina, dan moet
   daar het break-glass account getest zijn.
5. VaultX kopieert de plugin naar `/root/vaultx-sso/<plugin>/`, draait
   `sh vaultx-install.sh install` (controleert elk bestand tegen `SHA256SUMS` en elk PHP-bestand
   met `php -l`, plaatst de bestanden, maakt `/usr/local/etc/authentik-sso.json` enkel aan als die
   er nog niet is, en schrijft de hash van de bundel in `/usr/local/etc/authentik-sso.sha256` en
   `SHA256SUMS` van de bundel in `/usr/local/etc/authentik-sso.sha256sums`) en controleert:
   - staat het gewone loginformulier er nog? Zo niet, dan haalt VaultX de plugin meteen weer weg
     (status *fout*, "teruggedraaid");
   - stuurt `/authentik-sso/login.php` door naar Authentik? Zo niet, dan blijft de plugin staan
     (de gewone login werkt) en zie je wat er mis is, meestal de provider in Authentik.

Het logboek van de laatste uitrol staat bij *Logboek*; de audit bewaart wie wat uitrolde
(`sso_plugin.install`, `sso_plugin.uninstall`, `sso_plugin.host_key_confirmed`), met de hash van
de bundel (zie hieronder).

## Welke bundel staat er op een toestel? (SHA-256)

Elke bundel heeft één hash: de **SHA-256 van `SHA256SUMS`**, het bestand in de bundel met de
SHA-256 van elk ander bestand (`plugin.json`, `vaultx-install.sh`, `files/…`; niet `config.json`,
dat per toestel verschilt). Die hash is dezelfde voor elk toestel en hangt niet af van tar of gzip.
Je ziet hem:

- in het **register**: *bundel* met de eerste 12 tekens van de hash (de hele hash als tooltip) en in
  `GET /api/v1/sso-plugins` (`bundle_sha256`);
- bij elk **toestel**, kolom *Versie*: de bundel die VaultX er het laatst uitrolde
  (`installed_sha256`), met een pijl naar de nieuwe als ze verschillen. *bundel onbekend* = uitgerold
  of geregistreerd vóór VaultX de hash bijhield: rol opnieuw uit om hem te kennen;
- in de **audit** van elke uitrol: `bundle_sha256` (wat VaultX stuurde) en `installed_sha256` (wat
  er daarna op het toestel staat, leeg na verwijderen);
- **op het toestel**: `sh /root/vaultx-sso/opnsense-authentik/vaultx-install.sh status` toont
  `"sha256"`, en `sha256sum /root/vaultx-sso/opnsense-authentik/SHA256SUMS` (FreeBSD:
  `sha256 -q …`) geeft dezelfde hash.

Zelfde versie maar een andere hash (de installer werd aangepast zonder nieuwe versie) zet het
toestel ook op *verouderd*.

**Gepind in `plugin.json`.** `plugin.json` bevat onder `"sha256"` de hash van elk ander bestand van
de plugin. Wijkt een bestand af (bv. code van VaultX die op een node met de hand werd aangepast),
dan toont het register welk bestand, en rolt VaultX niets uit en geeft het de bundel niet (422).
Verwijderen van een toestel blijft kunnen: dat gebruikt de installer die er al staat. De installer
zelf weigert ook een bundel waarvan een bestand niet klopt met `SHA256SUMS` (exit 3, er verandert
niets), dus ook bij een uitrol met de hand of door ClusterForge.

## Gewijzigd op het toestel?

`sh vaultx-install.sh status` vergelijkt elk geplaatst bestand van de plugin met
`/usr/local/etc/authentik-sso.sha256sums`, de `SHA256SUMS` van de bundel die er geïnstalleerd werd
(`config.json` telt niet mee: die mag je op het toestel aanpassen). In de JSON staan dan
`"checked": true` en `"changes"`, bv.
`[{"path": "/usr/local/www/authentik-sso/login.php", "state": "gewijzigd"}]` (of `"ontbreekt"`).
`"checked": false` = de plugin staat er niet, of werd geplaatst door een installer van vóór deze
controle: rol hem eenmaal opnieuw uit.

VaultX weet het na elk contact met het toestel:

- **Nakijken op het toestel…** (bij het toestel, SSH met wachtwoord of sleutel zoals een uitrol):
  VaultX kopieert de bundel naar `/root/vaultx-sso/<plugin>/` en draait enkel `status`, plus de
  controle van de loginpagina. Er wordt niets geïnstalleerd. API:
  `POST /api/v1/sso-plugins/targets/<id>/inspect` (body: `password` of `private_key` + `passphrase`);
- elke **uitrol** (na `install`: alles hoort te kloppen);
- het **rapport van [`deploy/sso-plugin-install.sh`](../deploy/sso-plugin-install.sh)**: na elke actie
  geeft het script de stand van het toestel door (zie *Bundel voor ClusterForge of met de hand*).

Wat het toestel meldt, staat bij het toestel (*gewijzigd op het toestel* met de bestanden, of
*bestanden ongewijzigd* met de datum), in de audit (`sso_plugin.inspect`, `sso_plugin.report`, met
`changes`) en op het dashboard. Met de plugin *Meldingen (ntfy)* komt er een probleem
*SSO-plugin gewijzigd op het toestel* (prioriteit 3) dat open blijft tot de bestanden weer kloppen
(*Opgelost*), bv. na opnieuw uitrollen of *Van toestel halen*. De dagelijkse controle heeft geen SSH:
ze toont en meldt wat het toestel bij het laatste contact zei.

## Het SSH-wachtwoord of de private key

Je geeft het bij elke uitrol in: een wachtwoord, of een private key (OpenSSH- of PEM-formaat,
ed25519/ECDSA/RSA) met de passphrase als de sleutel versleuteld is. Het gaat enkel mee met die ene
aanvraag naar SSH en staat nooit in de database, de audit, het logboek of een foutmelding. VaultX
bewaart enkel het adres, de gebruiker en de bevestigde host key. Met een sleutel probeert VaultX
enkel `publickey`; met een wachtwoord enkel `password` en `keyboard-interactive`. Versleutelde
OpenSSH-sleutels hebben `bcrypt` nodig (zit in `requirements.txt` via `asyncssh[bcrypt]`).

## Bundel voor ClusterForge of met de hand

Dezelfde bestanden die VaultX via SSH uitrolt, als tar.gz (vaste tijdstempels: dezelfde versie
geeft dezelfde bytes). De SHA-256 van de download staat in `X-VaultX-Bundle-SHA256`, de hash van de
bundel (zie hierboven, dezelfde voor elk toestel) in `X-VaultX-Plugin-SHA256`:

```
curl -fsS -H "Authorization: Bearer vxk_..." -OJ https://<vaultx>/api/v1/sso-plugins/opnsense-authentik/bundle
curl -fsS -H "Authorization: Bearer vxk_..." -OJ https://<vaultx>/api/v1/sso-plugins/targets/<id>/bundle
```

De tweede bevat ook `config.json` voor dat toestel (zonder geheimen). Op het toestel:
`tar xzf …tar.gz && sh opnsense-authentik/vaultx-install.sh install`. De API-sleutel moet van een
instantiebeheerder zijn. In de webinterface staat de link *Bundel downloaden* bij het register.

In één stap, met controle van de SHA-256 (bv. vanuit ClusterForge, op het toestel als root):
[`deploy/sso-plugin-install.sh`](../deploy/sso-plugin-install.sh).

```
VAULTX_URL=https://<vaultx> VAULTX_API_KEY=vxk_... sh sso-plugin-install.sh <doel-id> install
```

Het script haalt de bundel van dat toestel, weigert bij een andere hash of bestanden buiten de
pluginmap, vervangt `/root/vaultx-sso/<plugin>/` en draait `vaultx-install.sh` (`install`, `status`
of `uninstall`). Met `VAULTX_PLUGIN_SHA256=<hash van de bundel>` (uit het register) pin je de
bundel zelf: een andere bundel wordt dan niet uitgerold. De API-sleutel gaat via een tijdelijk bestand naar curl, niet via de proceslijst.

Daarna geeft het script de stand van het toestel door aan VaultX
(`POST /api/v1/sso-plugins/targets/<id>/report` met de JSON van `status`): versie, bundel en
gewijzigde bestanden. Zo kent VaultX ook een toestel dat ClusterForge uitrolt, zonder SSH. Laat
ClusterForge bijvoorbeeld dagelijks `sh sso-plugin-install.sh <doel-id> status` draaien om
wijzigingen op het toestel te zien. `VAULTX_REPORT=0` slaat het rapport over; lukt het niet, dan
zegt het script dat, maar de actie zelf is gebeurd.
Een test (`test_clusterforge_style_install_from_bundle`) installeert zo, met dezelfde afspraken
als de SSH-uitrol: bestaande config blijft, *uninstall* laat de config staan.

## Status

| Status | Betekenis |
|---|---|
| nog niet uitgerold | toegevoegd, nog nooit geïnstalleerd |
| geïnstalleerd | de versie uit het register staat erop en de knop stuurt door naar Authentik |
| verouderd | er staat een oudere versie (of een andere bundel van dezelfde versie) op dan in het register: *Bijwerken…* |
| fout | installatie, SSH of controle mislukt (zie de foutmelding en het logboek) |
| verwijderd | van het toestel gehaald; de config blijft staan voor een volgende keer |

*Controleren* kijkt zonder SSH (en zonder wachtwoord) naar de loginpagina en de knop.

### Dagelijkse controle

Elke `VAULTX_SSO_PLUGINS_CHECK_HOURS` (standaard 24, `0` = uit) controleert één node alle
uitgerolde doelen, net als de knop *Controleren*: staat het gewone loginformulier er nog en stuurt
de SSO-knop door naar Authentik? Zonder SSH, dus zonder wachtwoord. Verandert de status (kapot,
weer goed, nieuwere versie klaar), dan:

- komt er een regel `sso_plugin.status` in de audit;
- stuurt VaultX een ntfy-melding per toestel, met *Opgelost* als het weer werkt (plugin
  *Meldingen (ntfy)*, [ntfy.md](ntfy.md));
- toont het dashboard een waarschuwing zolang een plugin kapot is.

Bestanden die op het toestel gewijzigd zijn, blijven een probleem tot ze weer kloppen (zie
*Gewijzigd op het toestel?*): de controle kijkt niet via SSH, maar gebruikt wat het toestel het laatst
meldde.

Staat de plugin *SSO-plugins* uit, dan slaat de controle over.

## Verwijderen

*Van toestel halen…* draait `sh vaultx-install.sh uninstall`: de knop en de bestanden gaan weg,
`/usr/local/etc/authentik-sso.json` blijft staan. De gewone login werkt zoals voorheen. Met de hand
kan het ook op de firewall: `sh /root/vaultx-sso/opnsense-authentik/vaultx-install.sh uninstall`.

## Een plugin toevoegen of bijwerken

Een plugin is een map in `backend/app/sso_plugins/<key>/` met:

- `plugin.json`: naam, `version`, bron, platform, bestanden en paden;
- `vaultx-install.sh`: `install`, `status` (één regel JSON) en `uninstall`, zonder interactie;
- `files/`: wat er op het toestel komt.

Een nieuwe versie = de bestanden vervangen, `version` ophogen en de pinnen bijwerken met
`python -m app.cli sso-plugin-pins --write` (zonder `--write` controleert het enkel; de test
`test_plugin_json_pins_every_file` faalt zolang een pin niet klopt). Elk toestel met een oudere
versie staat dan op *verouderd*.

Rolt iemand anders de plugin uit (zoals ClusterForge voor Home Assistant), dan volstaat `plugin.json`
met `"deploy": "extern"`, een `deploy_note`, eventueel `"domain_only": true`, de `redirect_path`
(voor *Gevonden in Authentik*) en een `web_check` die `check_web` kent. Geen installer, geen
bestanden: VaultX registreert, toont de Authentik-instellingen en controleert. **De VaultX-repo is publiek:** nooit tokens, wachtwoorden, client
secrets of interne adressen in een plugin (de test `test_bundle_has_no_private_details` bewaakt
dat).

## VaultX of ClusterForge als uitroller

VaultX is het register en rolt zelf uit via SSH: zo werkt het standalone, ook zonder ClusterForge,
en blijft het wachtwoord bij jou. ClusterForge rolt VaultX zelf uit; als ClusterForge later ook
SSO-plugins wil plaatsen, kan het dezelfde map uit de VaultX-repo gebruiken met hetzelfde
`vaultx-install.sh`.

## Home Assistant (uitrol via ClusterForge)

De integratie `sso_login` zet een knop *Inloggen met Authentik* op de loginpagina van Home Assistant
(OIDC, authorization code met client secret). ClusterForge zet ze in `/config/custom_components/sso_login`
en synct `/config` naar de nodes van het cluster; daarom heeft deze plugin geen bundel en geen SSH
in VaultX (`"deploy": "extern"` in `plugin.json`). VaultX:

- houdt de versie bij (register) en toont wat er in Authentik moet staan: provider *Confidential*,
  grant type *authorization_code* (expliciet aan), subject mode *Based on the User's hashed ID*,
  redirect URI **strikt** `https://<domein>/auth/sso_login/callback`, applicatie met slug
  `home-assistant` en binding op de groep `homeassistant-admins`. Het client secret vul je enkel in
  Home Assistant in, nooit in VaultX;
- weigert een IP-adres als webinterface: de knop werkt enkel via het domein;
- controleert (knop *Controleren* en dagelijks), zonder SSH en zonder wachtwoord:
  - **lokale login**: `GET /auth/providers` moet de provider `homeassistant` tonen. De lokale
    HA-login blijft altijd werken (HA-app, API-tokens, vangnet als Authentik plat ligt);
  - **integratie geladen**: `OPTIONS /auth/sso_login/callback`. Bestaat de route, dan antwoordt Home
    Assistant met 403 of 405; zonder integratie met 404. Zo draait de code van de integratie niet en
    telt de controle nooit als mislukte login (`ip_ban` van Home Assistant);
- meldt een probleem via ntfy (*SSO-plugin werkt niet: …*, daarna *Opgelost*) en op het dashboard.

Registreren: onder **Gevonden in Authentik** staat Home Assistant zodra Authentik de redirect URI
kent; *Registreren* vult het formulier in. Of *Toestel toevoegen* > plugin *Home Assistant…*: naam,
webinterface (`https://<domein>`), slug en groep (standaard `home-assistant` en
`homeassistant-admins`) en, ter info, de koppeling `authentik-gebruiker=HA-gebruiker`. Op de
SSO-migratiepagina is OIDC via deze integratie de doelmethode voor Home Assistant (forward-auth
zou de HA-app blokkeren).

## Al geïnstalleerd? Gevonden in Authentik

Staat een plugin al op een toestel (met de hand geïnstalleerd), dan herkent VaultX dat aan de
redirect URI in Authentik (bv. `https://firewall2.example/authentik-sso/callback.php`). Onder
**Gevonden in Authentik** klik je *Registreren*: het formulier staat ingevuld en "De plugin staat al op
dit toestel" is aangevinkt. VaultX installeert dan niets, controleert meteen de loginpagina en de knop
(zonder SSH) en zet de versie op *onbekend*; een uitrol vanuit VaultX zet de echte versie.
