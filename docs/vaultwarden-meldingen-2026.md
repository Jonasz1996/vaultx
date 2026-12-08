# Vaultwarden-beveiligingsmeldingen van 2026, nagekeken tegen VaultX

VaultX spreekt dezelfde Bitwarden-API als Vaultwarden. Wat bij Vaultwarden misliep, is dus een goede
controlelijst voor VaultX. Hieronder staat elke beveiligingsmelding van Vaultwarden in 2026, tot en
met **1.37.5 (1 november 2026)**, met waarom VaultX er (niet) onder valt.

Nagekeken op **8 december 2026** tegen `main` na #273 (backlog 153), opnieuw na #286 (backlog 166,
zie GHSA-69q9-v8p6-xvx3), en de SSO-meldingen van 1.36.0 nog eens na #303 (backlog 180): sindsdien
kunnen de Bitwarden-apps via Authentik aanmelden. De meldingen van Bitwarden zelf staan in
[bitwarden-meldingen-2026.md](bitwarden-meldingen-2026.md). Bronnen: de
[releases van Vaultwarden](https://github.com/dani-garcia/vaultwarden/releases) en de GitHub
Advisory Database (zoek op het GHSA-nummer). De details van de meldingen van 1.37.4 en 1.37.5 houdt
Vaultwarden nog privé tot er een CVE-nummer is. Daar is enkel het onderwerp bekend en is dat hele
onderdeel van VaultX nagekeken.

## Kort

- **Geen enkele melding treft VaultX rechtstreeks.** Bij elke melding staat hieronder waarom, met de
  plaats in de code.
- **Twee verbeteringen uit 1.37.3 zitten nu ook in VaultX:** *2FA onthouden* vervalt bij elke
  wijziging van de tweede stap (#268), en prelogin heeft een grens per IP-adres (#269).
- **Veel meldingen gaan over onderdelen die VaultX niet heeft**, wat het aanvalsoppervlak klein
  houdt:
  - e-mail als tweede stap;
  - *inloggen met een ander toestel* (auth requests);
  - een API-sleutel per organisatie, policies en import via Directory Connector;
  - de eventlog-API van Bitwarden;
  - uitnodigingen per e-mail, groepen en de managerrol;
  - `/ciphers/organization-details` en een gedeelde kluis leegmaken (*purge*).
- **SSO voor de Bitwarden-apps** heeft VaultX sinds #300 wel (plugin `bitwarden-sso`, standaard
  uit). De SSO-meldingen van 1.36.0 zijn daarom opnieuw nagekeken: niet kwetsbaar, zie hieronder.
- **Eén ontwerpkeuze om te weten** staat bij GHSA-69q9-v8p6-xvx3 (1.37.4): een bewaarde
  organisatiesleutel blijft staan als iemand enkel uit zijn Authentik-groep valt. Haalt een
  beheerder hem in VaultX uit de organisatie, dan verdwijnt de sleutel wel (#277).

## 1.35.0 tot 1.35.5 (februari tot april)

| Melding | Waarover | VaultX |
|---|---|---|
| CVE-2026-27801 (GHSA-v6pg-v89r-w8wr), 1.35.0 | Beschermde acties (API-sleutel bekijken, kluis wissen) zonder werkende grens op foute codes | **Niet kwetsbaar.** Elke beschermde actie vraagt het master password, en een wijziging van de tweede stap ook die tweede stap. Elke foute poging telt mee in dezelfde vergrendeling als inloggen vanuit een app (`VaultService._verify_master`, `_verify_second_factor`). |
| CVE-2026-26012 (GHSA-h265-g7rm-h337), 1.35.3 | `/ciphers/organization-details` gaf elk lid alle items van de organisatie | **Niet van toepassing:** dat endpoint bestaat niet. `/sync` en de webkluis geven een lid enkel de items in collecties waar hij toegang toe heeft (`Access.cipher_perm`). Eigenaars en beheerders zien alles. |
| CVE-2026-27898 (GHSA-w9f8-m526-h7fh), 1.35.4 | `PUT /ciphers/{id}/partial` op het item van een ander | **Niet kwetsbaar.** Een persoonlijk item enkel als het van jou is, een item van een organisatie enkel met toegang tot een van zijn collecties. Anders volgt 404. |
| GHSA-h4hq-rgvh-wh27 en GHSA-r32r-j5jq-3w4m (CVE-2026-27803, CVE-2026-27802), 1.35.4 | Een *manager* wijzigt collecties, of hun rechten, zonder beheerrecht erop | **Niet van toepassing:** VaultX kent geen managerrol. Collecties maken, wijzigen en verwijderen en hun toegang zetten kan enkel een eigenaar of beheerder van de organisatie met een bevestigde sleutel (`_manager_with_key`). Het vinkje *beheren* per collectie geeft op de server geen extra rechten. |
| CVE-2026-43914 (GHSA-c5rv-q295-7w4g), 1.35.4 | `/two-factor/send-email-login` controleerde het wachtwoord zonder grens op pogingen | **Niet van toepassing:** VaultX kent geen e-mail als tweede stap. Elke plaats die het master password controleert, telt mee in de vergrendeling, zoals bij 1.35.0. |
| GHSA-937x-3j8m-7w7p, 1.35.5 | Een nog niet bevestigde eigenaar kon de hele gedeelde kluis leegmaken | **Niet van toepassing:** een gedeelde kluis leegmaken (*purge*) bestaat niet. Wie nog niet bevestigd is, heeft geen organisatiesleutel en ziet of beheert niets (`access_for` vraagt lidmaatschap én sleutel). *Kluis leegmaken* wist enkel je eigen items: een item van een organisatie hoort bij geen enkele gebruiker (databaseregel `one_owner`). |
| GHSA-569v-845w-g82p, 1.35.5 | Een groep van organisatie A koppelen aan een collectie van organisatie B | **Niet kwetsbaar.** Toegang tot een collectie kan enkel naar een team van dezelfde organisatie of naar een lid ervan (`_set_access`). De collectie moet ook bij die organisatie horen (`_collection`). |
| CVE-2026-43911 (GHSA-6j4w-g4jh-xjfx), 1.35.5 | Refresh tokens bleven geldig na een nieuwe security stamp | **Niet kwetsbaar.** Een nieuw master password (ook via noodtoegang) en *Overal afmelden* trekken elk apparaat in. Het refresh token hangt aan het apparaat en werkt dan niet meer. Elk access token wordt bij elke aanvraag gecontroleerd tegen de security stamp en tegen het apparaat. |
| CVE-2026-31835 (GHSA-x7g7-cgx5-jhx2), 1.35.5 | WebAuthn: gegevens van de sleutel aangepast vóór de handtekening gecontroleerd was | **Niet kwetsbaar.** Teller en *laatst gebruikt* worden pas bijgewerkt na een geldige handtekening (`WebAuthnService.verify`). Elke challenge werkt één keer. |

## 1.36.0 (mei)

| Melding | Waarover | VaultX |
|---|---|---|
| GHSA-pfp2-jhgq-6hg5, GHSA-w6h6-8r66-hcv7 | CSRF bij aanmelden met SSO | **Niet kwetsbaar.** De eigen login via Authentik gebruikt een state in een ondertekend cookie (vergeleken in constante tijd), een nonce en PKCE. Voor de Bitwarden-apps via Authentik (sinds #300, plugin `bitwarden-sso`) gaat ook de state van de app mee in dat cookie. PKCE S256 is verplicht, elke soort app heeft een vaste terugkeer-URL, en de code werkt één keer en 10 minuten lang. De app controleert daarna zelf zijn state. |
| CVE-2026-47159 (GHSA-hxqh-ff5p-wfr3) | SSO-discovery verraadde organisaties en gaf een pre-validatietoken | **Niet kwetsbaar.** Met de plugin `bitwarden-sso` geeft `/api/organizations/domain/sso/verified` voor elk adres dezelfde SSO-identificatie `vaultx`: geen organisaties, en ook niet of het adres bestaat. Het token van `/identity/sso/prevalidate` is willekeurig en geeft geen enkel recht (authorize gebruikt het niet). Prelogin geeft voor een onbekend adres vaste KDF-instellingen per adres (#276), met een grens per IP-adres (#269). |
| GHSA-j4j8-gpvj-7fqr, GHSA-6x5c-84vm-5j56 | SSO koppelde zich aan een bestaand account | **Niet kwetsbaar.** Een Authentik-account wordt enkel gekoppeld als de gebruiker dat zelf doet (gebruikersmenu > *Authentik-accounts*). Een onbekend Authentik-account krijgt een keuzescherm, nooit automatisch een bestaand account op basis van het e-mailadres (#128, #136). De Bitwarden-apps via Authentik melden enkel aan op een gekoppeld account, nooit op e-mailadres (test in `tests/test_bitwarden_advisories.py`). |
| GHSA-72vh-x5jq-m82g | SSRF via pictogrammen | **Niet kwetsbaar**, zie [Pictogrammen](#pictogrammen-ssrf). |

## 1.37.0 (juli)

| Melding | Waarover | VaultX |
|---|---|---|
| GHSA-hw4g-2v3f-74x5, GHSA-vh5m-fc9v-m84g | SSRF via pictogrammen | **Niet kwetsbaar**, zie [Pictogrammen](#pictogrammen-ssrf). |
| GHSA-xwf8-pjh7-h589 | Items van een andere organisatie | **Niet kwetsbaar.** De rechten worden bij elke aanvraag opnieuw uitgerekend. Een item van een organisatie waarvan je geen lid bent of geen sleutel hebt, geeft 404. |
| GHSA-88qc-6ch9-mc3j | Policies omzeild bij een directory-import | **Niet van toepassing:** geen policies en geen Directory Connector. |
| GHSA-rxhg-2pw9-vf25 | Het maximum aantal keer openen van een Send omzeild door gelijktijdig te openen | **Niet kwetsbaar.** De Send wordt bij het openen vergrendeld (`SELECT … FOR UPDATE`). Teller en grens worden in dezelfde transactie gecontroleerd en verhoogd. |
| GHSA-96f7-78q5-j345 | De hub overspoelen zonder login | **Niet kwetsbaar.** Er is geen anonieme hub. `/notifications/hub` aanvaardt een verbinding pas na een geldig access token, wacht hoogstens 10 seconden op de handshake en houdt per gebruiker hoogstens 20 verbindingen open. |
| GHSA-455c-vgg9-jxw8 | Een item delen naar een andere organisatie | **Niet kwetsbaar.** Delen kan enkel naar collecties van de doelorganisatie waar je mag bewerken (`_check_target`). |
| GHSA-f3qw-qg77-hmm4, GHSA-jq2g-h4xr-4mcr | Import in een organisatie zonder de rechten ervoor | **Niet van toepassing:** `/ciphers/import` neemt enkel persoonlijke items aan. Een item met `organizationId` wordt geweigerd. |
| GHSA-rqf8-2568-r7mc | Een manager zag gegevens van de hele organisatie | **Niet van toepassing:** geen managerrol. Een lid krijgt enkel de collecties waar hij toegang toe heeft. |

## 1.37.3 (september): geen melding, wel twee verbeteringen

| Vaultwarden | VaultX |
|---|---|
| Prelogin en *auth requests* krijgen een grens op het aantal aanvragen | **Overgenomen in #269:** prelogin hoogstens 60 aanvragen per minuut per IP-adres, met `429` en `Retry-After`. *Auth requests* bestaan niet in VaultX. |
| *2FA onthouden* vervalt als het wachtwoord of de tweede stap verandert | **Overgenomen in #268:** de onthouden toestellen vervallen bij elke wijziging van de tweede stap en bij een gebruikte herstelcode. Bij een nieuw wachtwoord gebeurde dat al. |

## 1.37.4 (oktober): details grotendeels nog niet openbaar

Eén fout is intussen beschreven: **CVE-2026-95814** (VulnCheck, CVSS 8.6). Bij Vaultwarden tot en
met 1.37.3 keken de query's voor de toegang tot collecties (`get_user_collections_access_flags`,
`get_group_collections_access_flags`, `is_in_full_access_group`) niet naar de status van het lid. Een
lid dat nog niet bevestigd of al ingetrokken was, kon zo items van de gedeelde kluis lezen, wijzigen,
wissen en hun bijlagen gebruiken. Dat is vermoedelijk de melding GHSA-69q9-v8p6-xvx3 hieronder.

| Melding | Waarover | VaultX |
|---|---|---|
| GHSA-69q9-v8p6-xvx3 (hoog) | Ingetrokken leden van een organisatie (CVE-2026-95814) | **Nagekeken en vastgezet met een test** (`tests/test_vault_org_pending_members.py`, backlog 166). In VaultX geeft enkel een bewaarde, dus bevestigde, organisatiesleutel toegang (`access_for` in `app/services/vault_orgs.py`). Een lid zonder sleutel ziet niets in de sync, en elke aanvraag op een item van de gedeelde kluis geeft 403 of 404: lezen, wijzigen, wissen, terugzetten, collecties, bijlagen, nieuw item, delen en exporteren. Dat geldt ook als zijn team toegang heeft tot een collectie, en ook voor een beheerder die nog niet bevestigd is. De toegang wordt bij elke aanvraag uitgerekend uit het lidmaatschap, de bevestigde sleutel en de toegang tot collecties. Wie uit de organisatie of het team gaat, verliest de toegang bij de volgende aanvraag. Een gedeactiveerde gebruiker raakt niet meer binnen met de apps. **Ontwerpkeuze:** valt iemand enkel uit zijn Authentik-groep, dan blijft de bewaarde organisatiesleutel staan; komt hij terug in de groep, dan heeft hij meteen weer toegang, zonder nieuwe bevestiging (anders moet na elke hapering bij het inloggen iedereen opnieuw bevestigd worden). Haalt een beheerder iemand in VaultX uit de organisatie, dan verdwijnen sinds #277 ook zijn sleutel en zijn persoonlijke collectietoegang, en moet hij na een terugkeer opnieuw bevestigd worden, zoals bij Bitwarden. Een organisatiesleutel vervangen kan niet, ook bij Bitwarden niet: wie hem ooit had, kan hem bewaard hebben. |
| GHSA-7jg8-8m5x-6j9r | Tweestapsverificatie | **Nagekeken**, voor zover dat zonder details kan. De 2FA-verbeteringen van 1.37.3 zitten in VaultX (#268). Foute codes tellen mee in de vergrendeling. |
| GHSA-v576-3wvq-xh3c | Uitnodigingen voor een organisatie | **Niet van toepassing:** geen uitnodigingen per e-mail of token. Leden zijn VaultX-gebruikers die een beheerder toevoegt of die via Authentik-groepen binnenkomen. Een beheerder met sleutel bevestigt hen. |
| GHSA-q5x6-grh5-fqgc | Bijlagen | **Nagekeken.** Een bijlage aanmaken, uploaden of verwijderen vraagt bewerkrecht op het item, en de bijlage moet bij dat item horen. Downloaden gaat via een link met een HMAC-handtekening op bijlage-id en vervaltijd. De inhoud is end-to-end versleuteld. |
| GHSA-64mc-4p6f-r7x9 | Gebeurtenissen van een organisatie | **Niet van toepassing:** geen eventlog-API van Bitwarden. De auditlog van VaultX toont een gewone gebruiker enkel de organisaties die hij beheert. |
| GHSA-7ccc-c43j-4p36 | Items delen | **Nagekeken.** Eerst alle controles, dan één transactie: een fout halverwege laat niets half gedeeld achter. Bijlagen gaan enkel mee als de app de sleutel van elke bijlage opnieuw versleutelde; anders weigert VaultX het hele delen. |
| GHSA-qwx4-wcv4-mpcv | API-sleutel van een organisatie | **Niet van toepassing:** geen API-sleutel per organisatie. De sleutels voor de [dashboard-API](dashboard-api.md) zijn persoonlijk en kunnen enkel lezen. |

## 1.37.5 (november): details nog niet openbaar

| Melding | Waarover | VaultX |
|---|---|---|
| GHSA-x9cq-f669-vrr4 | Websitepictogrammen | **Nagekeken**, zie [Pictogrammen](#pictogrammen-ssrf). |
| GHSA-9pjj-f9g5-3x4c | Noodtoegang | **Nagekeken.** Elke stap controleert wie de eigenaar is en wie de vertrouwde persoon. Bekijken en overnemen kan pas na goedkeuring of na de wachttijd, overnemen enkel als de eigenaar dat koos. De vertrouwde persoon ziet enkel de persoonlijke items van de eigenaar, geen items van organisaties. |

## Pictogrammen (SSRF)

De Bitwarden-apps vragen het pictogram van elke website op (`/icons/<domein>/icon.png`). VaultX haalt
het zelf op (`app/services/icons.py`). Zo kan niemand dat misbruiken om binnen te raken op het
interne netwerk:

- enkel domeinnamen, geen IP-adressen of poorten;
- bij elke verbinding, ook na een redirect, lost VaultX de naam zelf op en controleert het elk adres
  vlak voor het verbinden. Daarna verbindt het met precies dat adres, dus DNS-rebinding helpt niet;
- hoogstens 3 redirects, 5 seconden, 512 KiB voor een pagina en 256 KiB voor een pictogram;
- enkel echte afbeeldingen terug, geen SVG.

**Met opzet** is er één uitzondering. Voor domeinen die VaultX zelf kent uit NPM of de catalogus (je
eigen apps) mag het een intern adres gebruiken, en daar controleert het het certificaat niet. Ook dan
komt er enkel een afbeelding terug, nooit iets anders.

## Opnieuw nakijken

Zodra Vaultwarden de details van 1.37.4 en 1.37.5 vrijgeeft, of een nieuwe release meldingen
heeft, komt dit document terug in de backlog.
