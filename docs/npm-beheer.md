# NPM volledig beheren vanuit VaultX

Op **NPM > (koppeling) > NPM beheren** beheer je alles in Nginx Proxy Manager zonder de NPM-interface te openen:

| Tabblad | Wat kan |
|---|---|
| Proxy hosts | aanmaken, bewerken (domeinen, doel, websockets, block exploits, cache, access list, TLS, custom locations, Advanced), aan/uit, verwijderen |
| Redirects | redirection hosts met HTTP-code, schema, doeldomein, pad behouden, TLS en Advanced |
| 404-hosts | domeinen die een 404 geven, met TLS en Advanced |
| Streams | TCP/UDP-doorsturen van een poort naar een host |
| Access lists | gebruikers (basic auth) en adressen, Satisfy Any, auth doorgeven |
| Certificaten | Let's Encrypt aanvragen (HTTP- of DNS-challenge), eigen certificaat opladen, vernieuwen, nieuw bestand opladen, verwijderen |
| Beveiliging | per proxy host de beveiligingsinstellingen van NPM die uit staan, en ze in één keer aanzetten (zie hieronder) |
| Journaal | elke wijziging met resultaat, controle, wat er veranderde en de volledige config ervoor; een verwijderd object kun je opnieuw aanmaken |

## Wat VaultX vereist

- Op de koppeling staat **VaultX mag wijzigen** aan.
- Het NPM-account heeft *Manage* op proxy hosts, redirection hosts, 404-hosts, streams, access lists en certificaten.
- Enkel eigenaars en beheerders van de organisatie zien en gebruiken dit scherm (de Advanced-config kan geheimen bevatten).

## Hoe een wijziging verloopt

1. **Voorbeeld.** VaultX leest alles live uit NPM en toont wat het zou doen, welke velden veranderen en de controles.
2. **Controles vooraf.** Geweigerd wordt onder meer: een domein dat al bij een andere host hoort, een certificaat of access list die niet bestaat, accolades die niet kloppen, een stream op een poort die al bezet is of op 80/81/443, een certificaat of access list verwijderen die nog in gebruik is (NPM zou dat toelaten en hosts stil openzetten of laten wijzen naar een onbestaand certificaat), Satisfy Any op een access list van een host met Authentik forward auth, en hosts verwijderen die VaultX publiceerde of met Authentik beschermde (daarvoor zijn *Depubliceren* en *Bescherming weghalen*).
3. **Schrijven via de NPM-API** en meteen nakijken of nginx de config aanvaardde (`meta.nginx_online`).
4. **Controle van buitenaf.** VaultX spreekt de host aan zoals een bezoeker (via het controleadres van de koppeling): een proxy host mag geen 5xx geven als dat ervoor niet zo was, een redirect moet de juiste code en het doel teruggeven, een 404-host een 404.
5. **Terugzetten** bij een fout: de vorige waarden terug, een nieuw object weer weg, aanzetten ongedaan.

VaultX staat nooit in het aanvraagpad: het schrijft enkel via de NPM-API.

## Je Advanced-config blijft heel

- Blokken tussen `# >>> vaultx:<naam>` en `# <<< vaultx:<naam>` (Authentik-bescherming, app publiceren) moeten byte voor byte blijven staan; wie ze wijzigt, krijgt een weigering. Uitzonderingen: `vaultx:header-login`, `vaultx:websockets` (het herstel van de live sync op *Systeemstatus*) en `vaultx:onderhoud` (de onderhoudspagina) mag je hier aanpassen of weghalen; hun `add_header`-regels tellen niet als beschermde regels.
- Verdwijnen er regels met `auth_request`, de Authentik-outpost, `sub_filter` (CSS-thema) of `add_header` (security headers), dan weigert VaultX tenzij je **Beschermde regels mogen weg** aanvinkt.
- Bewerk je iets anders aan een host, dan stuurt VaultX enkel de gewijzigde velden: de Advanced-config raakt het niet aan.
- Een eigen `location /` in Advanced vervangt de location van NPM. VaultX waarschuwt dan dat een access list op die host niet geldt voor `/`.

## Beveiliging per proxy host

Het tabblad **Beveiliging** toont de actieve proxy hosts waar een of meer van deze instellingen van NPM uit
staan:

| Instelling | Wat ze doet | Vooraf aangevinkt |
|---|---|---|
| TLS afdwingen (*Force SSL*) | http wordt doorgestuurd naar https | ja |
| HTTP/2 | sneller over https, de app merkt niets | ja |
| HSTS | de browser gebruikt daarna lange tijd enkel nog https voor die naam, ook als je HSTS later weer uitzet | **nee** |
| Block Common Exploits | NPM weigert bekende aanvalspatronen in de URL | ja |

- De eerste drie doen enkel iets met een certificaat. Een host zonder certificaat krijgt het label
  *geen certificaat* en enkel Block Common Exploits.
- HSTS staat nooit vooraf aangevinkt: open je een app thuis ook via http met dezelfde naam (bijvoorbeeld
  zonder NPM ertussen), dan weigert de browser dat na HSTS. Vink het enkel aan als de naam altijd via https
  gaat.
- Block Common Exploits staat niet vooraf aangevinkt op een host met Authentik forward auth zonder
  certificaat: NPM weigert dan een query string met `=http://`, en precies zo ziet de aanmeldredirect van
  Authentik eruit (`?rd=http://…`). Niemand zou nog kunnen aanmelden. Het voorbeeld waarschuwt daar ook voor
  als je de optie zelf aanvinkt, of als je bij zo'n host *TLS afdwingen* uitzet (ook in het gewone
  bewerkvenster). Met een certificaat en afgedwongen TLS is het geen probleem.
- Vink per host aan wat je wil, klik **Voorbeeld voor N host(s)** en daarna **Toepassen**. Elke host gaat
  apart door dezelfde controle als een gewone wijziging: VaultX stuurt enkel de aangevinkte velden, kijkt na
  of nginx de config aanvaardt en of de host nog antwoordt, en zet anders terug. Alles staat in het journaal.
- Staat een host bewust zo, zet dan in *Advanced* van die host:

  ```nginx
  # vaultx.hardening = nee
  ```

  Ze komt dan niet meer in de lijst, enkel in de regel *Bewust zo* eronder. Uitgeschakelde hosts tellen niet
  mee.

## Onderhoudspagina

**Onderhoud…** bij een proxy host (ook op de pagina van de applicatie) zet de host tijdelijk op een
eenvoudige pagina met je eigen titel en tekst, in plaats van de app. Handig tijdens een update of een
verhuis van de app.

- Elke bezoeker krijgt status **503** met **Retry-After** (15 minuten, 1 uur, 4 uur of 1 dag) en
  `Cache-Control: no-store`. Zoekmachines komen zo later terug en vergeten de pagina niet; browsers en apps
  bewaren de onderhoudspagina niet.
- VaultX zet een beheerd blok `vaultx:onderhoud` achteraan in *Advanced* van de host, met voorbeeld,
  controle en terugzetten zoals elke andere wijziging. Na het toepassen kijkt VaultX na dat een bezoeker de
  onderhoudspagina krijgt (503 met die Retry-After); anders zet het de vorige config terug. *Onderhoud
  beëindigen* haalt het blok weer weg, de rest van *Advanced* blijft zoals het was.
- De pagina staat vóór Authentik en vóór een access list: wie ze ziet, hoeft niet aan te melden. Zet er dus
  niets geheims in.
- Let's Encrypt kan het certificaat blijven vernieuwen: `/.well-known/acme-challenge/` gaat gewoon door.
- Titel en tekst komen letterlijk op de pagina: HTML, `$variabelen` van nginx en aanhalingstekens worden
  tekst, nooit config. Een nieuwe regel in de tekst wordt een nieuwe regel op de pagina.
- **Mijn eigen LAN mag wel door**: bezoekers uit de netwerken van `VAULTX_LAN_NETWORKS` komen dan gewoon bij
  de app, zodat je kan testen terwijl de rest de onderhoudspagina ziet. nginx kent op dit niveau geen
  netwerken, dus VaultX schrijft ze als reguliere expressie op het adres van de bezoeker. IPv6-netwerken
  langer dan /16 (zoals `fd12:3456:789a::/48`) kan VaultX zo niet schrijven: die slaat het over, met een
  waarschuwing. VaultX staat zelf op je LAN en ziet de app dan misschien zelf: kijk de pagina na met je gsm
  zonder wifi.
- De app-bewaking ziet een 503 met Retry-After als onderhoud, niet als storing: geen melding op het
  dashboard. Dat geldt ook als de app zelf zo'n onderhoudspagina geeft.
- VaultX weigert een onderhoudspagina voor zijn eigen host: dan zou je ze hier ook niet meer kunnen weghalen.
- API: `GET`, `POST /preview` en `POST /apply` op
  `/api/v1/organizations/{org}/npm-connections/{conn}/hosts/{npm_id}/maintenance` met
  `{"enabled", "title", "text", "retry_after", "lan"}`. In de auditlog staat `npm_host.maintenance`, zonder
  titel of tekst (die staan in het journaal).

## Wachtwoorden en sleutels

- Access lists: een leeg wachtwoord bij een bestaande gebruiker laat het oude wachtwoord staan (zoals in NPM). Wachtwoorden komen niet in het journaal of de auditlog.
- Certificaten: de private key en de DNS-gegevens gaan rechtstreeks naar NPM. VaultX toont nooit de `meta` van een certificaat (daarin geeft NPM de sleutel terug) en bewaart ze niet.
- Let's Encrypt kan tot vijf minuten duren; de HTTP-challenge werkt enkel als het domein van op het internet op poort 80 bij deze NPM uitkomt.

## API

`/api/v1/organizations/{org}/npm-connections/{conn}/manage`

- `GET` overzicht van alle objecten (bij proxy hosts ook `hardening`: `missing`, `skip`, `no_cert`); `GET /dns-providers`; `GET /changes?kind=`.
- `POST /{kind}/preview` en `POST /{kind}/apply` met `{"action", "npm_id", "data", "expected_modified_on", "confirm_removals", "verify"}`; `kind` is `proxy_host`, `redirection_host`, `dead_host`, `stream`, `access_list` of `certificate`, `action` is `create`, `update`, `delete`, `enable`, `disable`, `renew` of `upload`.

Getest tegen een echte NPM 2.16 met `e2e/npm_manage_e2e.py` (CI-job `npm-e2e`).
