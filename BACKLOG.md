# Backlog VaultX

Werklijst die Claude zelfstandig afwerkt (opdracht van Jonas, 30/11). Elk punt wordt een eigen
PR bovenop de stapel, met groene CI en een regel in de mergelijst. Afgewerkte punten krijgen
het PR-nummer en blijven staan; is de lijst op, dan komt er een nieuwe ronde van minstens 10.

Status: `[ ]` open, `[~]` bezig, `[x]` klaar (PR).

## Principe (Jonas, 1/12): Authentik en LDAP zijn een toevoeging, geen omzetting

Je gewone VaultX-login (e-mail + wachtwoord + MFA) moet altijd blijven werken: voor de extensie,
als Authentik of de LDAP-cluster plat ligt, en ook van buitenaf (op afstand, 4G). Authentik blijft
de standaardknop; lokaal inloggen kan altijd via "Inloggen zonder Authentik". Geen nieuw account
zonder bevestiging voor een onbekende Authentik-identiteit. En standalone: elke integratie is in
VaultX zelf in te stellen, niet enkel via ClusterForge of het env-bestand.

## Webcheck 13/12 (Jonas, vóór online): enkel bugfixes

Ronde 27 staat stil tot deze punten opgelost zijn (281 klaar maar niet gemerged). Daarna één updatecommando.

286. [x] (#428) **Echte bezoekers-IP achter Cloudflare** (bug 5): de auditlog, de sessies, de rate limits en de meldingen
     tonen het adres van Cloudflare in plaats van dat van de bezoeker. Achter Cloudflare geldt `CF-Connecting-IP`, enkel als
     het verzoek echt van een adres van Cloudflare komt.
287. [x] **SSO-overzicht: de controle geeft 500 bij 95 apps** (bug 1): *Werkt* blijft op "controleren…" staan. In kleinere
     stukken controleren en een fout tonen in plaats van eeuwig te wachten. (#429)
288. [x] **Configs-kluis: lekcheck geeft 502** (bug 2): kan de node api.pwnedpasswords.com niet bereiken, dan netjes melden
     dat de lekcheck niet bereikbaar is. (#430)
289. [x] **Mijn apps herkent het gekoppelde Authentik-account niet** (bug 4): wie via een gekoppeld Authentik-account
     aanmeldt, ziet enkel de apps voor iedereen. Ook toegangsaanvragen en teamgroepen. (#431)
290. [ ] **Engels: de pagina-inhoud blijft Nederlands** (bug 3): het menu is vertaald, de pagina's (bv. *SSO-overzicht*,
     *Gebruikers*, *Kluizen*) nog niet. Deel 1 (#432): de hele SSO-pagina (tabs, dialogen, badges, controles met een code
     van de server). Deel 2 (#435): *Gebruikers*, de gebruikerspagina en *Kluizen*, met vertalingen die per pagina
     laden. Deel 3 (#440): de auditlog (zin per actie, tabel, pagina *Audit*). Deel 4 (#441): *Mijn kluis* > *Apps,
     apparaten en beveiliging*. Deel 5 (#443): *Mijn kluis* > *Items*. Deel 6 (#444): delen, Sends (ook de publieke pagina),
     noodtoegang en gedeelde kluizen. Tussendoor (#445): de SSH-agent en de Obsidian-plugin bouwen weer (gedeelde
     kluiscode haalt haar teksten uit `i18n/core.ts`); (#446) het e2e-hulpje voor de sleutelrotatie start weer. Deel 7
     (#447): importeren, exporteren (ook CSV en de uitleg in de zip), de noodkit (venster, afdrukblad, bestandsnamen) en
     de meldingen van de versleuteling. Deel 8 (#449): de rest van *Mijn kluis* (ontgrendelen van Notities en Configs,
     vergrendelen, sleutel vervangen, SSH-sleutels, *× gelekt*). De rest volgt per groep pagina's, daarna de foutmeldingen
     van de server en ntfy.

Pentest-aanvulling 14/12 (diepe herhaling op d7e65ec): algemeen (headers, TLS, poorten, firewall) doet ClusterForge voor
alle apps; in VaultX enkel wat specifiek is. Cipher-volgorde en OCSP/CRL op de VIP komen uit de template van ClusterForge.

291. [x] **Geen HSTS van VaultX zelf** (#433): de proxy ervoor zet ze (NPM of ClusterForge), anders krijgt de browser er twee.
292. [x] **BREACH: geen compressie op antwoorden met geheimen** (#434): enkel de end-to-end versleutelde lijsten comprimeert
     VaultX zelf; de rest krijgt `no-transform`, en de nginx-site comprimeert enkel de statische bestanden.

Client-apps 14/12 (Jonas, testronde 14/12): enkel fixen, lokaal testen, mergen zonder CI, eigen SHA en korte testlijst.

293. [x] **Invuller: updatekanaal en versiecheck** (#439): updates.json (Firefox, ondertekend met `update_url`) en een
     store-klaar pakket voor Chrome en Edge (een eigen update.xml werkt daar enkel via een policy op domein- of
     MDM-toestellen), en een melding in de extensie (↑ op het pictogram, balk in het venster) als er een nieuwere versie is.
294. [x] **Firefox-ondertekening (AMO unlisted) klaarzetten** (#439): de workflow neemt het updatekanaal mee (invoer
     `update_url` of variabele `INVULLER_UPDATE_URL`); Jonas draait hem zodra het AMO-account en de sleutels er zijn.
295. [x] **sha256 bij elke losse download** (#438) (vaultx-notes, vaultx-ssh-agent, Obsidian-plugin, extensie) in de webinterface,
     en `--version` en een updatecheck in de CLI's.
296. [x] **vaultx-ssh-agent: sleutels met een wachtzin** (#437) vragen de wachtzin in plaats van stil overgeslagen te worden;
     PuTTY-sleutels (.ppk) omzetten of een duidelijke fout.
297. [x] **Linkwarden-gsm-app als experimenteel markeren** (#436): in het venster *Linkwarden-extensie*, de plugin en de docs.

Testinstallatie 14/12, ronde 2 (Jonas, verse Debian 13 LXC volgens de README):

298. [x] **Installer bouwt zelf als de images niet te halen zijn** (#448): `docker compose pull` gaf *denied* omdat de
     images op GHCR nog niet publiek zijn; nu bouwt het script ze uit de broncode (`build:` in `compose.yaml`).
     Het commando uit de README (docs.jbogaert.be, org jbogaert-labs) werkt pas na de publicatie.

Invuller ronde 2 (Jonas 14/12, testronde van 0.9.7): elk punt een eigen PR met een korte testlijst, enkel in de
bestaande extensie. Eerst de bugfixes (299-304), dan de nieuwe functies (305-310), punt 13 enkel als ontwerp (311).

299. [x] **Standaardinstellingen** (#450, punt 5): klembord na 30 s leegmaken, vergrendelen na 1 uur in plaats van 12 uur.
300. [x] **Per site automatisch invullen of pas na een klik** (#452, punt 1): nieuwe sites standaard na een klik, met een
     VaultX-icoon in het veld.
301. [x] **Een serveradres met http:// weigeren** (#451, punt 2), behalve localhost en 127.0.0.1.
302. [x] **Ontgrendelen met Authentik: de toestelhelft niet meer in het browserprofiel** (#454, punt 3): enkel in het geheugen.
303. [x] **Pincode die een herstart overleeft** (#453, punt 4): minstens 6 cijfers, Argon2id, een maximum aantal pogingen.
304. [ ] **Kleine punten** (punt 6): het 2FA-onthoudtoken wissen bij afmelden, bladwijzers als optionele toestemming,
     clickjacking-bescherming in Firefox, `strict_min_version` voor Firefox voor Android. Klaar in #456: het
     onthoudtoken, de bladwijzers en Firefox voor Android 142; in #465: clickjacking in Firefox (top layer).
     De andere zes punten van het testrapport volgen.
305. [ ] **Zwakke, hergebruikte en gelekte wachtwoorden** (punt 7), met de lekcheck van de eigen VaultX (k-anonimiteit).
306. [ ] **Passkeys aanmaken** (punt 8), niet enkel gebruiken.
307. [ ] **Zoeken vanuit de adresbalk en een zijpaneel** (punt 9): omnibox `vx …`.
308. [ ] **TOTP-code klaarzetten na het invullen en een waarschuwing bij invullen op http** (punt 10).
309. [ ] **Firefox voor Android** (punt 11).
310. [ ] **Inzicht kunnen uitzetten** (punt 12): welke site wanneer ingevuld.
311. [ ] **Ontwerpvoorstel modules** (punt 13): *Stuur naar media*, *Webarchief* en *Jarvis*, standaard uit, met eigen
     optionele toestemmingen en zonder toegang tot de kluis. Enkel het voorstel, nog niet bouwen.

## Ronde 27 (13/12, zelf opgesteld na ronde 26: beveiliging, kluis, Authentik, cluster, Links, snelheid, vertalen)

275. [x] (#422) **Sessies: één sessie afmelden, of alle andere** (beveiliging): bij je sessies (en als beheerder bij die van
     iemand anders) per sessie een knop *Afmelden*, en *Alle andere afmelden* die je huidige sessie laat staan. Nu kan
     enkel alles tegelijk.
276. [x] (#423) **Kluis: waarschuwing bij een zwakke sleutelafleiding** (beveiliging, Bitwarden): staat je kluis onder de
     standaard van Bitwarden (PBKDF2 onder 600.000 iteraties, Argon2id onder 64 MiB), dan zegt *Mijn kluis* dat, met
     een knop die meteen naar Argon2id overschakelt (je master password blijft hetzelfde).
277. [x] (#424) **Kluis: gebruikersnaam genereren** (plugin `gebruikersnamen`, Bitwarden): naast een wachtwoord ook een
     gebruikersnaam: een willekeurig woord (met cijfers), een plus-adres (`jij+abc@domein`) of een catch-all-adres
     (`abc@jouwdomein`). Alles in de browser; in de generator en naast het veld *Gebruikersnaam*.
278. [x] (#425) **Toegang: wie meldt zich al lang niet meer aan bij Authentik** (Authentik): actieve Authentik-gebruikers zonder
     aanmelding in 90 dagen (of nooit), beheerders eerst, met of ze een VaultX-account hebben en een link naar
     Authentik. Er verandert niets; serviceaccounts niet, de *authentik Default Admin* met een opmerking.
279. [x] (#426) **Systeemstatus: achtergrondtaken per node** (cluster): per taak (NPM-sync, feeds, link-controle, ntfy, ...)
     wanneer ze laatst liep, op welke node, hoe lang en of het lukte; `doctor` waarschuwt als een taak van een plugin
     die aan staat al lang niet meer liep.
280. [x] (#427) **Links: importeren uit Raindrop.io en Pocket** (Links): de CSV-export van Raindrop.io (mappen, tags, notities,
     favorieten) en van Pocket (tags, gelezen) inlezen, zoals de bladwijzers en Linkwarden nu.
281. [ ] **Snelheid: kleinere eerste download** (snelheid): de eerste download zit op 141 van 145 KiB. Wat niet op elke
     pagina nodig is, laadt pas als het nodig is, zodat er weer ruimte is; het budget gaat omlaag.
282. [x] (#435) **Vertalen: Gebruikers en Kluizen** (i18n): de beheerpagina's *Gebruikers*, de pagina van een gebruiker en
     *Kluizen* in het Engels en Nederlands, zonder vaste teksten in de code.
283. [ ] **Vertalen: Systeemstatus** (i18n): *Systeemstatus* met *Nieuwere versie*, de releases en het herstel van de
     websockets in het Engels en Nederlands.
284. [ ] **Documentatiesite: aan de slag voor gebruikers** (docs): een pagina in het Engels en Nederlands voor wie een
     account krijgt: kluis activeren, een Bitwarden-app koppelen, tweestapsverificatie, noodtoegang en de Invuller.
285. [ ] **NPM: certificaten die niemand gebruikt** (NPM beheren): een filter voor certificaten zonder host, met de
     verlopen eerst, en ze in één keer weghalen met een voorbeeld vooraf (zoals elke wijziging in NPM beheren).

## Ronde 26 (13/12, zelf opgesteld na ronde 25: kluis, snelheid, Authentik en NPM, Systeemstatus, Links, docs)

265. [x] (#412) **Kluis: melding bij een nieuwe passkey om te ontgrendelen** (beveiliging): een passkey die de kluis opent
     zonder master password komt bij de beveiligingsmeldingen bovenaan *Mijn kluis* (naam, IP, en of hij intussen weer
     weg is) en via ntfy als waarschuwing, zonder de naam van de passkey of van wie. Met tests dat een nieuwe sleutel
     voor de kluis en noodtoegang overnemen de passkeys weghalen.
266. [x] (#413) **Kluis: vergrendeltijd zelf kiezen** (Bitwarden): per browser kiezen na hoeveel minuten zonder gebruik de
     webkluis, *Notities* en de *Configs-kluis* weer vergrendelen (1, 5, 15, 30, 60 of 240 minuten; standaard 15, zoals
     nu).
267. [x] (#414) **Snelheid: Mijn kluis kleiner** (snelheid): zelden gebruikte kaarten en vensters laden pas als je ze opent,
     zodat *Mijn kluis* ruim onder zijn budget zit voor wat nog komt.
268. [x] (#415) **Authentik: pictogrammen van apps** (Authentik): een app die VaultX in Authentik aanmaakt, krijgt het pictogram
     uit de catalogus; een knop zet het voor bestaande apps zonder pictogram. Een eigen pictogram in Authentik blijft
     staan.
269. [x] (#416) **Toegang: bij deactiveren ook afmelden in Authentik** (Authentik): wie je in VaultX deactiveert, kan je meteen
     ook overal afmelden in Authentik. Enkel als je het aanvinkt, en nooit voor de *authentik Default Admin*.
270. [x] (#417) **Systeemstatus: nieuwere versies van Authentik en NPM** (plugin `updates`): naast VaultX zelf ook welke versie
     van Authentik en Nginx Proxy Manager draait en of er een nieuwere is.
271. [x] (#418) **Systeemstatus: controle voor passkeys en beveiligingssleutels** (`doctor`): klopt het domein (rp-id) met het
     adres van VaultX, draait het over https, en wat met de extra adressen; met wat je doet als het niet klopt.
272. [x] (#419) **Links: RSS-feeds als OPML importeren en exporteren** (plugin `links-rss`): je feeds uit een andere lezer
     meenemen, en ze terug exporteren.
273. [x] (#420) **Docs: passkeys in VaultX op één pagina** (docs): de soorten naast elkaar (inloggen bij VaultX, tweede stap van
     de kluis, de kluis ontgrendelen, passkeys in je kluis voor andere sites), met wat elk kan en wat niet.
274. [x] (#421) **Kluisoverzicht voor beheerders: passkeys om te ontgrendelen** (beheer): per gebruiker hoeveel passkeys de
     kluis openen zonder master password, naast tweestapsverificatie en beveiligingssleutels; nooit hun namen.

## Ronde 25 (13/12, zelf opgesteld na ronde 24: cluster, Links, kluis-import, Authentik en NPM, Notities)

Tussendoor (bugfix, vraag van Jonas 13/12): [x] (#401) **Security-bundel 13/12** uit een lichte pentest op de VIP en
het hardeningrapport van ClusterForge: rechtstreeks over http naar https, HSTS over https op de node, `Permissions-Policy`
en `/.well-known/security.txt`. De nginx-template van ClusterForge krijgt dezelfde regels (docs/clusterforge.md).

254. [x] (#398) **Systeemstatus: de klok van elke node** (cluster): elke node meet bij zijn melding om de 5 minuten hoeveel
     zijn klok afwijkt van die van de database. Vanaf 5 seconden zeggen `doctor` (*klok*), *Systeemstatus* en het
     dashboard welke node en wat dat breekt (codes van tweestapsverificatie, aanmeldingen van de Bitwarden-apps), met
     wat je doet. Nooit *FOUT*.
255. [x] (#399) **Links: kleinere eerste download** (snelheid): de weergaven in de zijbalk (Dubbels, Markeringen, RSS, Controle,
     Delen) en de vensters laden pas als je ze opent, zodat Links ruim onder zijn budget zit voor wat nog komt.
256. [x] (#400) **Kluis: importeren uit je browser en andere wachtwoordmanagers** (Bitwarden): de CSV van Edge, Chrome, Firefox
     en Safari, en de CSV van Bitwarden, KeePassXC, 1Password en LastPass. Alles in de browser, met een voorbeeld vooraf;
     wat al in je kluis staat (zelfde site, gebruikersnaam en wachtwoord) slaat VaultX over.

Tussendoor (vraag van Jonas 13/12): [x] (#402) **VaultX Invuller 0.9.6: verificatiecode kopiëren en *Alles kopiëren***:
een derde knop voor de verificatiecode in de lijst, en een vierde die gebruikersnaam, wachtwoord en code na elkaar op
het klembord zet (elke plak in een pagina zet het volgende klaar; daarna, of na een minuut, leeg).

257. [x] (#403) **Notities: ongebruikte bijlagen opruimen** (Obsidian): onder *Bijlagen* **Opruimen…** met de bijlagen
     waar geen enkele notitie naar verwijst (ook niet vanuit Canvas, Excalidraw of de frontmatter), met de grootte,
     aanvinken en *Verwijderen*. Alles in de browser; de server ziet geen namen.
258. [x] (#404) **Links: leeslijst** (zoals Pocket en Wallabag): een link op *Later lezen* zetten, een weergave *Leeslijst*
     met wat je nog niet las, en *Gelezen* (ook vanzelf als je de leesbare kopie tot het einde leest). Nieuwe plugin.
259. [x] (#405) **NPM: onderhoudspagina voor een host**: *Onderhoud* zet een host tijdelijk op een eenvoudige pagina (503 met
     *Retry-After*) met je eigen tekst, via een beheerd blok met voorbeeld en terugzetten zoals de rest van *NPM beheren*;
     optioneel mag je eigen LAN er wel door.
260. [x] (#406) **Links: collecties delen met gebruikers en teams** (Linkwarden): per collectie leden met *Bekijken* of *Bewerken*;
     *Gedeeld met mij* in de zijbalk. Enkel de eigenaar verwijdert de collectie of deelt verder. Nieuwe plugin.
261. [x] **Toegang: iemand uitnodigen via Authentik** (#407): een uitnodigingslink (eenmalig, met vervaldatum) waarmee iemand
     zelf een Authentik-account maakt en meteen in het gekozen team zit. De inschrijvingsflow staat in een blueprint die een
     beheerder één keer importeert (een expressiebeleid is code: dat recht krijgt het token niet); de link wordt nooit
     bewaard, gelogd of via ntfy gestuurd. Plugin `uitnodigen`, standaard uit.
262. [x] **Links: bewaren met de officiële Linkwarden-extensie** (#408, Linkwarden): VaultX spreekt het deel van de
     Linkwarden-API dat de browserextensie gebruikt (onder `/api/linkwarden`), met een eigen sleutel (`vxl_…`). Plugin
     `links-linkwarden`, standaard uit. De gsm-app van Linkwarden gebruikt veel meer van de API: apart item als het nodig is.
263. [x] (#409) **Notities: een notitie publiceren** (zoals Obsidian Publish): een notitie als alleen-lezen pagina via een
     geheime link; je browser zet de leesbare versie op de server (de rest blijft versleuteld), met *Bijwerken*, *Nieuwe
     link* en *Niet meer publiceren*. Nieuwe plugin `notities-publiceren`, standaard uit.
264. [x] (#411) **Kluis: ontgrendelen met een passkey** (Bitwarden *Log in with passkey*): een passkey met PRF
     (beveiligingssleutel, Android, iPhone, Windows Hello waar het kan) ontgrendelt de webkluis, Notities en de Configs-kluis
     zonder hoofdwachtwoord. Het hoofdwachtwoord blijft werken. Nieuwe plugin `kluis-passkey`, standaard uit.

## Ronde 24 (13/12, zelf opgesteld na ronde 23: markeringen, Authentik en NPM, Obsidian, Linkwarden, beheer)

Nieuwe onderdelen van de webinterface krijgen hun tekst via `useT()` (en.json + nl.json, zie docs/i18n.md). Een kleine
wijziging in een pagina die nog niet vertaald is, volgt de stijl van die pagina tot ze aan de beurt is.

243. [x] (#382) **Links: markeringen in Exporteren en importeren, ook uit Linkwarden**: de export zet de markeringen bij
     hun link, importeren zet ze terug zonder dubbels (ook bij een ander account), en de import uit de
     Linkwarden-database neemt je Linkwarden-highlights mee (kleur, notitie). Plugin uit = niet mee, met een melding.
244. [x] (#384) **Links: zoeken vindt ook je markeringen**: de zoekbalk vindt een link ook via de tekst of de notitie van een
     markering, met het gevonden stuk bij de link (zoals nu het stukje tekst van een bewaarde pagina).
245. [x] (#385) **Systeemstatus: hoe groot is de database** (beheer): een controle `databasegrootte` in `doctor` met het totaal
     en de grootste tabellen (archieven van Links, bijlagen, versies), zodat je ziet waar de ruimte en de nachtelijke
     dump naartoe gaan. Nooit *FOUT*.
246. [x] (#386) **Migraties terugdraaien met data erin** (test): een test zet een rij in elke tabel, draait de laatste migraties
     terug en weer op, en controleert dat er niets blokkeert. Elk updatecommando noemt een `alembic downgrade`; zo is
     zeker dat dat ook met data werkt.
247. [x] (#388) **Beschermen: de toegang van een beschermde host wijzigen** (docs/npm.md *Nog niet*): van alle
     Authentik-gebruikers naar een team of organisatie en terug, zonder de bescherming weg te halen. VaultX vervangt
     enkel zijn eigen groepsbindingen op de Authentik-applicatie, controleert daarna en draait terug als het mislukt.
248. [x] (#390) **Links: dubbele links vinden** (opruimen na imports): een weergave *Dubbels* met links die op hetzelfde adres
     uitkomen (zonder `utm_`-parameters, `www.` of `/` op het einde), per groep met collectie en datum, en
     *Samenvoegen*: tags, markeringen en archieven gaan naar de link die je houdt.
249. [x] (#393) **Installeren als app, en delen naar Links vanaf je telefoon** (PWA): een manifest zodat de browser VaultX als
     app installeert, en *Delen > VaultX* op Android opent *Link toevoegen* met adres en titel al ingevuld.
250. [x] (#394) **Notities: eigenschappen bewerken zoals in Obsidian** (Properties): boven de notitie een veld per eigenschap
     volgens het type (tekst, lijst, getal, vinkje, datum, datum en tijd), met de types uit `.obsidian/types.json` zoals
     Obsidian; toevoegen en weghalen. Enkel de regels van de frontmatter veranderen.
251. [x] (#395) **Beschermen: meerdere hosts tegelijk** (docs/npm.md *Nog niet*): hosts aanvinken en ze in één keer met
     Authentik beschermen (zelfde outpost en toegang), met per host de uitkomst; een host die mislukt, wordt
     teruggedraaid zonder de andere te raken.
252. [x] (#396) **Links: kaartweergave met voorbeeldafbeelding** (Linkwarden, docs/links.md *Nog niet*): *Lijst* of *Kaarten*;
     een kaart toont de voorbeeldafbeelding uit de Linkwarden-import, en bij een nieuwe leesbare kopie bewaart VaultX
     ook de afbeelding van de pagina (`og:image`, klein, met dezelfde veilige ophaling als de pictogrammen).
253. [x] (#397) **Links: een bestand bewaren als link** (Linkwarden, docs/links.md *Nog niet*): een pdf of afbeelding opladen
     zonder adres; VaultX bewaart het als archief en toont het in de viewer. De Linkwarden-import slaat zulke links
     dan niet meer over.

## Ronde 23 (13/12, zelf opgesteld na ronde 22: wat in de logs komt, afhankelijkheden, ClusterForge, Authentik, Obsidian, Linkwarden, Bitwarden)

231. [x] (#368) **Toegangslog: zoektermen en domeinen uit het adres** (privacy): de toegangslog schrijft ook `q` van *Links*
     (waar je naar zocht) en `/icons/<domein>/icon.png` (welke sites in je kluis en je links staan). Die worden
     `***`; de rest van de regel blijft. `docs/wat-ziet-de-server.md` zegt wat er nog in de log staat.
232. [x] (#370) **Databasefouten zonder waarden in de log** (privacy): bij een conflict zet PostgreSQL de waarde in `DETAIL`
     (`Key (email)=(…) already exists`). VaultX logt de fout zonder die waarde (tabel en kolom blijven), met een
     test per soort conflict.
233. [x] (#367) **Afhankelijkheden bijwerken** (dependabot #360 tot #365): FastAPI 0.166, SQLAlchemy 2.1.10, psycopg 3.3.10,
     pydantic-settings 2.16.4, pytest-asyncio 1.5; in de frontend marked 18.4.1 (de markdownbundel van de viewer
     opnieuw bouwen), vite 8.4.2 en kleine updates.
234. [x] (#371) **Systeemstatus: klopt de venv met `requirements.txt`?** (ClusterForge): na een update met nieuwe versies
     moet elke node `pip install` doen. Een controle `pakketten` in `doctor` vergelijkt de geïnstalleerde versies
     met `backend/requirements.txt` en noemt wat niet klopt, met het commando. Nooit *FOUT*, hoogstens *Let op*.
235. [x] (#372) **CI: authentik-e2e start niet als poort 443 van de runner bezet is**: de NPM-container van die job neemt
     80 en 443 van de runner; eens per zoveel runs is 443 bezet en faalt de job vóór de test. Andere poorten, zoals
     npm-e2e, of wachten en melden wie de poort heeft.
236. [x] (#373) **Authentik: één bestand met alle rechten die VaultX nodig heeft**: de kaarten op *Toegang*, *SSO-migratie*
     en *Systeemstatus* vragen elk hun leesrechten. Eén blueprint (`deploy/authentik/vaultx-rechten.yaml`) voor een
     rol met precies die rechten, een tabel in `docs/toegang.md`, en een test dat elk recht dat de code noemt erin
     staat.
237. [x] (#377) **Authentik: mislukte aanmeldingen per IP en gebruiker** (op *Toegang*): de reputatiescores van Authentik
     (die dalen bij elke mislukte login), de laagste eerst, met *Score wissen*. Zo zie je wie op Authentik
     probeert te raden. Zonder leesrecht zegt de kaart welk recht ontbreekt.
238. [x] (#374) **Webkluis: onveilige websites** (rapport onder *Gezondheid*), zoals *Unsecured websites* van Bitwarden:
     logins met een adres op `http://`, met de vraag of `https://` kan. Alles in je browser.
239. [x] (#375) **Notities: kalender bij de dagnotitie** (plugin `dagnotitie`), zoals de plugin *Calendar* van Obsidian: een
     maand met een stip op elke dag met een dagnotitie; een klik opent of maakt die dag, met dezelfde instellingen.
240. [x] (#380) **Links: markeringen in de leesbare kopie** (nieuwe plugin, standaard aan want alles blijft in VaultX), zoals *highlights* in Linkwarden:
     tekst selecteren en markeren, met een kleur en een notitie; een lijst per link en zoeken in de markeringen.
241. [x] (#376) **Toegang: inhoud bovenaan** (UX): de pagina heeft intussen een tiental kaarten. Een lijst met ankers
     bovenaan, en elke kaart een eigen adres (`/toegang#sessies`).
242. [x] (#378) **Links: snelheid met 10.000 links** (test), zoals 208 voor de kluis: zoeken, filteren en de eerste pagina
     binnen een vaste grens, met een vast aantal queries.

## Ronde 22 (9/12, zelf opgesteld na ronde 21: wat de server ziet, notities, Authentik, Linkwarden, Bitwarden)

220. [x] (#349) **Toegangslog: codes en tokens uit het adres maskeren** (beveiliging): de toegangslog van uvicorn schrijft het
     pad met de query. Behalve `access_token` (al gemaskeerd) staan daar ook de code van inloggen met apparaat
     (`/api/auth-requests/<id>/response?code=`), de OIDC-code van Authentik (`/auth/callback?code=&state=`) en de
     code van Bitwarden-SSO. `code`, `token` en `state` krijgen ook `***`, met een test per soort.
221. [x] (#350) **Nieuwe `VAULTX_SECRET_KEY`: wat werkt nog?** (docs-bugfix + test): `docs/backup.md` zegt dat alle
     Bitwarden-apps opnieuw moeten inloggen, maar refresh tokens en sessies staan als hash in de database en
     overleven een nieuwe sleutel. Een test die de sleutel vervangt en nagaat wat blijft werken (apps via hun
     refresh token, sessies, ontgrendelen met Authentik) en wat opnieuw moet (Integraties, NPM, automatische login,
     LDAP-bind, tweede stap, CLI-sleutel), en de docs (`backup.md`, `wat-ziet-de-server.md`) daarop afstemmen.
222. [x] (#351) **`verify-backup`: alle end-to-end-onderdelen nakijken**: de controle *versleuteling* kijkt nu enkel kluisitems
     en sleutels na. Ook notities (met versies en bijlagen), de Configs-kluis, Sends, het VaultX-profiel,
     noodtoegang, organisatiesleutels, collectienamen en ontgrendelen met Authentik: alles moet een EncString zijn.
223. [x] (#352) **Notities: enkel wat veranderde ophalen** (API): `ETag` en `304` op de lijst van notities en bijlagen, en
     `?since=` met enkel de gewijzigde notities en de id's van wat definitief weg is. VaultX Sync vraagt de hele
     lijst nu elke 5 minuten (5000 notities: megabytes, ook als er niets veranderde).
224. [x] (#353) **VaultX Sync (Obsidian) gebruikt de incrementele sync** (223), met terugval op de hele lijst bij een oudere
     VaultX.
225. [x] (#354) **Webkluis: waar kan tweestapsverificatie aan?** (nieuwe plugin, standaard uit), zoals het rapport *Inactive
     two-step login* van Bitwarden: VaultX haalt wekelijks de publieke lijst van 2fa.directory op; de webkluis
     vergelijkt die in je browser met je logins zonder TOTP-sleutel. De server ziet niet welke sites in je kluis
     staan.
226. [x] (#355) **Links: een collectie delen via een geheime link** (nieuwe plugin, standaard uit), zoals de publieke collecties
     van Linkwarden: een pagina zonder login met titels, adressen, beschrijvingen en tags, met vervaldatum,
     intrekken en een regel in de auditlog. Niet geïndexeerd door zoekmachines.
227. [x] (#356) **Authentik: herstellink voor een gebruiker** (op *Toegang*, instantiebeheerders): een eenmalige link van
     Authentik om wachtwoord of tweede factor opnieuw in te stellen, één keer getoond om te kopiëren, nooit
     bewaard of gelogd. Zonder herstelflow in Authentik zegt de kaart wat er ontbreekt.
228. [x] (#357) **Authentik: apps zonder tweede factor**: per applicatie in Authentik of de aanmeldflow een tweede factor vraagt;
     apps waar een wachtwoord volstaat, staan bovenaan. Alleen lezen; ontbrekende leesrechten worden genoemd.
229. [x] (#358) **Notities: dagnotitie** (nieuwe plugin), zoals *Daily notes* in Obsidian: een knop *Vandaag* maakt of opent
     de notitie van vandaag in een map naar keuze, met een sjabloon; dezelfde instellingen als de plugin van
     Obsidian, zodat VaultX Sync en Obsidian dezelfde notitie gebruiken.
230. [x] (#366) **Toegankelijkheid en toetsenbord over ronde 21 en 22**: axe en toetsenbordnavigatie in de e2e-tests voor de
     selectiebalk en *Kapot* in Links, de kaarten op *Toegang*, de gedeelde collectie en de dagnotitie. *axe vond niets;
     wel: dialogen hadden geen naam (nu hun titel) en een knop die tijdens zijn verzoek uit staat, verloor de focus
     (`frontend/src/focus.ts`: terug op de knop, of naar het veld of de kop die volgt).*

## Ronde 21 (9/12, zelf opgesteld na ronde 20: bugfix, Linkwarden, Authentik, ClusterForge, tests en docs)

209. [x] (#337) **Webkluis: na Ctrl+O werken `u` en `p` soms niet** (bugfix): de webkluis zet de focus op het gekozen item
     met een `setTimeout`, maar de snelkiezer geeft bij het sluiten de focus terug aan het zoekveld. Wint dat
     laatste, dan typt `u` een letter in het zoekveld in plaats van de gebruikersnaam te kopiëren (in CI één keer
     gezien bij #332). De focus deterministisch na het sluiten zetten, met een test die het zonder geluk afdwingt.
210. [x] (#338) **Links: meerdere links tegelijk** (plugin `links`), zoals Linkwarden: links aanvinken (ook met Shift) en in
     één keer naar een collectie verplaatsen, tags toevoegen of weghalen, of verwijderen. Eén API-oproep met een
     controle per link, één regel in de auditlog.
211. [x] **Invuller: pagina bewaren in Links** (#339): in het contextmenu en de popup van VaultX Invuller *Bewaren in Links*
     met collectie en tags, en *staat al in Links* als het adres er al is. Vervangt de browserextensie van
     Linkwarden. Enkel met de plugin `links` aan; met het token van de Invuller (ook zonder Authentik).
212. [x] **Authentik: actieve sessies bekijken en afmelden** (#340) (op *Toegang*, instantiebeheerders): per gebruiker de
     sessies in Authentik (laatst gebruikt, IP-adres, browser, vervalt), met *Afmelden* per sessie of alles van
     die gebruiker. In de auditlog; mist het token het recht, dan zegt VaultX welk.
213. [x] **Authentik: tokens die nooit verlopen** (#342) (op *Toegang*, alleen lezen): API-tokens en app-wachtwoorden zonder
     vervaldatum of met een vervaldatum ver weg, met de eigenaar en een link naar Authentik. Tokens die Authentik
     zelf beheert (outposts) staan er niet in.
214. [x] **Systeemstatus: Authentik-outposts gezond en bijgewerkt** (#343): een controle `outposts` die per outpost (proxy en
     LDAP) nakijkt of elke instantie de laatste minuten nog contact had en dezelfde versie draait als Authentik.
     Nooit een FOUT, hoogstens *let op*.
215. [x] **Links: kapotte links vinden** (#344, nieuwe plugin `links-controle`, standaard uit): eens per week kijkt VaultX met
     de beveiligde fetch na of elke link nog antwoordt, en toont een filter *Kapot* (404, 410, onbekende host,
     drie keer na elkaar onbereikbaar). Niets wordt vanzelf verwijderd; in de auditlog enkel de host.
216. [x] **Preflight: lange migraties vooraf aankondigen** (#345): een migratie kan zeggen welke tabellen ze helemaal
     doorloopt; de preflight telt de rijen en zegt bv. *0068 bouwt een index over 12.345 links: reken op enkele
     seconden*. Zo weet je in ClusterForge hoe lang de eerste node na een update bezig is.
217. [x] **Tests: Bitwarden-CLI na een sleutelrotatie** (#346, CI): na een rotatie in de webkluis is de CLI afgemeld, en na
     opnieuw aanmelden ontsleutelt ze alle items, mappen en bijlagen met de nieuwe sleutel.
218. [x] **Tests: 5000 notities en 5000 links** (#347): zoals 208, een tijds- en groottegrens voor de lijst en sync van Notities
     en voor de lijst en het zoeken (ook full-text) in Links.
219. [x] **Docs: wat ziet de server?** (#348, `docs/wat-ziet-de-server.md`): per onderdeel wat end-to-end versleuteld is
     (kluis, notities, Configs-kluis, Sends), wat VaultX wel leest (Links en bewaarde pagina's, auditlog, apps,
     instellingen) en wat in ntfy-meldingen, logs en back-ups terechtkomt.

## Ronde 20 (8/12 laat, zelf opgesteld na ronde 19: Authentik en NPM, sleutelrotatie, Linkwarden, integriteit)

198. [x] (#323) **Auditketen elke dag nakijken**: een achtergrondtaak controleert elke dag elke keten van de auditlog
     (zoals **Keten controleren**) en bewaart het resultaat. `doctor` en *Systeemstatus* krijgen de controle `audit`
     (*let op* als een keten breekt of de laatste controle ouder is dan 48 uur, nooit een fout), en een gebroken
     keten geeft één ntfy-melding (prioriteit 4, vast probleem-ID, *Opgelost* zodra hij weer klopt).
199. [x] (#324) **NPM: beveiliging per proxy host in één keer rechtzetten** (plugin `npm`): naast *TLS niet afgedwongen*
     ook *HSTS uit*, *HTTP/2 uit* en *Block Common Exploits uit* per host; in *NPM beheren* een lijst met wat
     ontbreekt, vinkjes per host en één voorbeeld voor allemaal, daarna toepassen met de bestaande controle,
     terugzetten en het journaal. Een host die bewust zo staat, markeer je (`# vaultx.hardening = nee`). HSTS
     enkel met uitleg over http op het LAN.
200. [x] (#326) **Authentik: wie heeft geen tweede factor?** (op *Toegang*): de actieve Authentik-gebruikers zonder
     TOTP, WebAuthn of ander MFA-toestel, eerst de beheerders, met een link naar de gebruiker in Authentik.
     Alleen lezen. Mist de token het recht om toestellen te lezen, dan zegt VaultX welk recht.
201. [x] (#327) **Authentik: opruimlijst** (op *SSO-migratie*): applicaties waarvan de host niet meer in NPM staat,
     providers zonder applicatie en applicaties zonder aanmelding in 90 dagen (uit de events), met een link
     naar Authentik. Alleen lezen; de provider van VaultX en de ingebouwde van Authentik staan er nooit in.
202. [x] (#329) **Sleutelrotatie van de user key, de server** (backlog 48): één endpoint dat alles wat met de user key
     versleuteld is in één transactie vervangt (items en hun bijlagesleutels, mappen, Sends, de private key,
     noodtoegang, notities en de Configs-kluis). Weigert als er iets ontbreekt of bijkomt (elke id precies één
     keer). Meldt alle toestellen af, trekt de ontgrendelapparaten en open aanvragen *Inloggen met apparaat* in,
     en bewaart de oude versie 7 dagen voor *ongedaan maken* (of tot je ze wist).
203. [x] (#330) **Sleutelrotatie, de webkluis**: bij *Master password wijzigen* een vinkje *Ook mijn encryptiesleutel
     vervangen* (zoals Bitwarden). De browser ontsleutelt alles, versleutelt het met een nieuwe sleutel,
     controleert het resultaat en stuurt het pas dan. De vingerafdrukzin blijft (zelfde sleutelpaar). Noodtoegang
     krijgt de nieuwe sleutel voor elke vertrouwde persoon. e2e met een Bitwarden-client die daarna alles leest.
204. [x] (#331) **Sleutelrotatie: de rest en de docs**: Invuller en VaultX Sync vragen na een rotatie netjes om opnieuw
     aan te melden in plaats van een fout; `docs/bitwarden.md` (bekende beperking weg) en
     `docs/runbook-server-overgenomen.md` (stap 8 met rotatie in plaats van een nieuwe kluis).
205. [x] (#332) **Links: leesbare kopie bewaren** (nieuwe plugin `links-archief`, standaard uit), zoals Linkwarden: per link
     **Bewaren** haalt de pagina op met de beveiligde fetch, houdt enkel de leesbare tekst over (titels,
     alinea's, lijsten, links; geen scripts, stijlen of externe afbeeldingen) en toont die in de link. Optioneel
     automatisch voor nieuwe links. Hoogstens 2 MB per pagina.
206. [x] (#333) **Links: zoeken in bewaarde pagina's**: het zoekveld van Links vindt ook woorden uit de leesbare kopie
     (PostgreSQL full-text), met het stukje tekst rond de treffer.
207. [x] (#334) **Webkluis: export met bijlagen** (`.zip`, zoals Bitwarden): de JSON-export plus de bijlagen, ontsleuteld
     in de browser; met een wachtwoord blijft de JSON versleuteld. Importeren in VaultX leest zo'n zip ook.
208. [x] (#335) **Sync met 5000 items: tijdsgrens in de tests**: `/api/sync` en `/api/ciphers` met 5000 items en 200 mappen
     binnen een vaste tijd en grootte (backend-test), zodat de Bitwarden-apps met een grote kluis vlot blijven.

## Ronde 19 (8/12, zelf opgesteld na ronde 18: Bitwarden-pariteit, Obsidian, LDAP, snelheid)

188. [x] (#312) **Webkluis: verificatiecodes** (plugin `verificatiecodes`, standaard aan), zoals *Verificatiecodes* in de
     Bitwarden-app op gsm: één overzicht met de lopende code van elk item met een TOTP-sleutel, de resterende
     seconden, zoeken en kopiëren met één klik of `Enter`. Een item dat om het master password vraagt, toont
     zijn code pas na het master password.
189. [x] (#313) **Systeemstatus: LDAP-login nakijken** (controle `ldap` in `doctor` en Systeemstatus): staat LDAP-login
     aan, dan kijkt VaultX of de outpost antwoordt, of het serviceaccount kan binden en zoeken, en of Authentik
     de outpost gezond meldt. Nooit FOUT: LET OP met wat er mis is, INFO als LDAP-login niet gebruikt wordt.
190. [x] (#314) **Webkluis: vlot met 5000 items**: meten hoe lang openen, zoeken en een ander filter duren met 5000
     items (e2e met een tijdsgrens); toont de lijst dan te veel tegelijk, dan enkel wat in beeld is (virtueel
     scrollen), met behoud van toetsenbord, selectie en schermlezer.
191. [x] (#315) **Notities: Obsidian Kanban-borden** (plugin `kanban`, standaard aan, vereist *Notities*): een notitie
     met `kanban-plugin: basic` in de frontmatter toont als bord (kolommen = `## `-koppen, kaarten =
     `- [ ]`-regels), zoals de Kanban-plugin van Obsidian. Verslepen en afvinken schrijft de markdown terug in
     hetzelfde formaat, zodat Obsidian het bord ongewijzigd opent.
192. [x] (#316) **Equivalente domeinen** (plugin `domeinen`, standaard aan), zoals Bitwarden: eigen groepen domeinen
     die bij het invullen als één site gelden (bv. `example.com` en `192.168.1.160`), te beheren in de
     webkluis, via `GET/PUT /api/settings/domains` en de sync naar de Bitwarden-apps, en ook in de Invuller.
193. [x] (#317) **Links: RSS-feeds volgen** (plugin `links-rss`, standaard uit), zoals Linkwarden: per collectie een of
     meer feeds; VaultX haalt ze elk uur op met dezelfde beveiligde fetch als het archiveren, voegt nieuwe
     items toe als link met tag `rss` en archiveert ze zoals een gewone link.
194. [x] (#318) **Inloggen met apparaat, de server** (plugin `inloggen-met-apparaat`, standaard uit), zoals Bitwarden en
     Vaultwarden: een nieuw toestel vraagt aanmelden aan, een toestel waar je al aangemeld bent keurt goed, en
     de user key gaat versleuteld voor de publieke sleutel van het nieuwe toestel. `/api/auth-requests`,
     aanmelden met `authRequest`, het echte antwoord op `knowndevice`, meldingen naar je andere toestellen,
     15 minuten geldig, eenmalig, rate limits en audit.
195. [x] (#319) **Inloggen met apparaat, goedkeuren in de webkluis**: een aanvraag verschijnt bovenaan de webkluis met
     toestel, IP-adres, tijd en de vingerafdrukzin (dezelfde als op het nieuwe toestel), met *Bevestigen* en
     *Weigeren*. Docs en een e2e met een Bitwarden-client die zo inlogt.
196. [x] (#320) **Notities: Excalidraw-tekeningen tonen** (plugin `excalidraw`, standaard aan, vereist *Notities*):
     `![[tekening.excalidraw]]` en `.excalidraw.md` tonen de tekening, alleen lezen: de SVG of PNG die
     Obsidian Excalidraw meebewaart, anders een eenvoudige eigen weergave van vormen, pijlen en tekst.
197. [x] (#321) **Runbook: is de server overgenomen?** (`docs/runbook-server-overgenomen.md`): waaraan je het merkt,
     wat de clients dan nog beschermt (KDF-minimum, MAC, vingerafdrukzin) en wat je doet: apparaten afmelden,
     master password wijzigen, sleutels en tokens van de integraties vernieuwen, de audit nakijken en
     terugzetten uit een dump.

## Ronde 18 (8/12, zelf opgesteld na ronde 17: Authentik voor de Bitwarden-apps, updates, kwaliteit)

177. [x] (#300) **Bitwarden-apps: inloggen via Authentik, de server** (backlog 49; plugin `bitwarden-sso`, standaard
     uit). *Eenmalige aanmelding* (SSO) in de Bitwarden-apps zoals bij Bitwarden en Vaultwarden 1.35+:
     `GET /identity/sso/prevalidate`, `GET /identity/connect/authorize` (PKCE S256, een vaste
     terugkeer-URL per soort app: extensie `/sso-connector.html`, desktop en CLI `http://localhost:8065-8070`
     of `bitwarden://sso-callback`, gsm `bitwarden://sso-callback`), Authentik via de bestaande callback
     (geen nieuwe redirect-URI in Authentik), een eigen eenmalige code van 10 minuten en
     `grant_type=authorization_code` op `/identity/connect/token`. Enkel een **gekoppeld** Authentik-account
     (nooit een nieuw account), de tweede stap van de kluis blijft gelden en het master password blijft nodig
     om te ontgrendelen. Lokaal inloggen verandert niet. *Mijn kluis* > apparaten toont hoe een app aanmeldde.
178. [x] (#302) **Bitwarden-apps via Authentik: de extensie, de desktop-app en de CLI.** `/#/sso` in de webapp
     (stuurt door naar `/identity/connect/authorize`) en `/sso-connector.html` (geeft de code aan de
     extensie, zoals de webkluis van Bitwarden). e2e: `bw login --sso` tegen een nep-Authentik, dan
     `bw unlock` en `bw list items`; de connector-pagina met een nagebootste extensie. Ook
     `POST /api/organizations/domain/sso/verified`: de apps vullen de SSO-identificatie (`vaultx`) zelf in.
179. [x] (#303) **Bitwarden-apps via Authentik: `doctor` en docs.** Controle `bitwarden-sso` (plugin aan maar
     Authentik-login niet ingesteld of niet op de publieke URL); `docs/bitwarden-gsm.md` en
     `docs/bitwarden.md`: *Eenmalige aanmelding* in elke app (SSO-identificatie vrij te kiezen, bv. `vaultx`).
180. [x] (#304) **Beveiligingsmeldingen van Bitwarden zelf (server en clients, 2025-2026) nalopen**, zoals #274
     voor Vaultwarden: wat raakt VaultX, met een test waar het kan. `docs/bitwarden-meldingen-2026.md`; CI
     installeert de CLI zonder scripts en enkel wat 3 dagen op npm staat; Invuller 0.9.2 tegen clickjacking.
181. [x] **Webkluis: item klonen** (#305), zoals Bitwarden: ⋯ > *Klonen* opent een nieuw item met dezelfde inhoud;
     passkeys en bijlagen gaan niet mee (met een melding), de wachtwoordgeschiedenis ook niet.
182. [x] **Webkluis: geschiedenis van de generator** (#306), zoals Bitwarden: de laatste 100 gemaakte wachtwoorden
     en zinnen, versleuteld met je user key en enkel in deze browser, met kopiëren en *Wissen*.
183. [x] **Na een update: "Nieuw in deze versie"** (#307) op Systeemstatus en een melding op het dashboard voor
     beheerders: de rijen uit `CHANGELOG.md` sinds de vorige versie die deze VaultX draaide, met *Bij de
     update* en *Gezien*. Zo zie je na een update via ClusterForge wat er nieuw is en wat je kan testen.
184. [x] **Systeemstatus: is er een nieuwere VaultX?** (#308) (plugin `updates`): de commit op `main` van GitHub,
     de PR's die erbij komen (uit de `CHANGELOG.md` van GitHub), migraties en *Te doen*, en de commit om in
     ClusterForge te zetten. Enkel als een beheerder kijkt, een uur in de cache; GitHub plat = niets mis.
185. [x] **Tests: geen DeprecationWarnings uit eigen code** (#309) (pytest maakt er een fout van voor `app.*`), en
     Alembic krijgt `path_separator = os` (nu de enige waarschuwing uit de eigen configuratie).
186. [x] **Frontend-lint zonder waarschuwingen** (`--max-warnings 0` in CI): *Links* rekent de kolommen niet
     meer bij elke render uit; de bewuste uitzonderingen krijgen een regel uitleg.
187. [x] **Webkluis: vingerafdrukzin bij het bevestigen van een lid en bij noodtoegang** (#311) (uit 180, ETH Zürich
     BW01/BW09), zoals Bitwarden: de vijf woorden van de publieke sleutel van het lid (dezelfde als in zijn
     Bitwarden-app onder *Account* > *Vingerafdrukzin*), om te vergelijken vóór de sleutel van de gedeelde kluis
     of de noodtoegang voor hem versleuteld wordt.

## Ronde 17 (8/12, zelf opgesteld na ronde 16: beveiliging, nginx en NPM, Bitwarden-pariteit, UX)

166. [x] **Vaultwarden 1.37.4: onbevestigde en ingetrokken leden (CVE-2026-95814).** (#287) Vaultwarden tot en met
     1.37.3 keek bij de toegang tot collecties niet naar de status van het lid: wie nog niet bevestigd of
     ingetrokken was, kon items van de gedeelde kluis lezen, wijzigen en wissen. In VaultX geeft enkel een
     bewaarde organisatiesleutel toegang; een test zet dat vast voor sync, items, bijlagen, delen,
     collecties en export (lid zonder sleutel, gedeactiveerd account). De andere meldingen van 1.37.4 en
     1.37.5 opnieuw nakijken in `docs/vaultwarden-meldingen-2026.md`.
167. [x] **`doctor`: de nginx vóór VaultX nakijken** (#288) (controle `proxy`): via de publieke URL kijken of VaultX
     het schema `https` ziet (`X-Forwarded-Proto`, #84), of de CSP `report-uri` en `Reporting-Endpoints`
     meegeeft (#119) en of er niet twee CSP-headers zijn (NPM en de nodes). Zo ziet Jonas de open punten
     uit de mergelijst zonder SSH. Nooit *FOUT*.
168. [x] (#293) **Gedeelde kluis: archiveren per persoon**, zoals Bitwarden: een item van een gedeelde kluis
     archiveren verbergt het enkel voor jou (`archivedDate` per gebruiker in de sync). Nu geeft het een
     melding en verandert niets (#279).
169. [x] **Webkluis: `t` kopieert de TOTP-code** (#289) van het geselecteerde item, zoals `u` en `p`.
170. [x] **Links: Ctrl+O** (#290) opent een link op titel, adres of tag, met de recent geopende bovenaan (gedeelde
     snelkiezer, enkel id's in localStorage), zoals in Notities, de Configs-kluis en de webkluis.
171. [x] **SQL-telling ook voor Links, Notities en de Configs-kluis** (#291): de lijsten die de webapp ophaalt,
     mogen niet meegroeien met het aantal links, notities, bestanden of versies (zoals #281 voor de kluis).
172. [x] **Frontend: grootte van de startbundel bewaken** (#292): CI faalt als de eerste JavaScript boven een grens
     komt (nu 136 kB gzip); Mermaid, KaTeX en Cytoscape blijven aparte stukken die pas laden als je ze nodig
     hebt.
173. [x] (#296) **Notities: Obsidian Bases (`.base`) tonen** als tabel: globale en per-view `filters` (`and`/`or`/`not`,
     `file.hasTag`, `file.inFolder`, `file.hasLink`, vergelijkingen op eigenschappen), `order`, `groupBy`
     en `limit`, alleen lezen. Wat VaultX niet kent, staat er met een uitleg in plaats van een fout.
174. [x] (#294) **Systeemstatus: websockets in NPM met één klik herstellen.** Bij *npm … websockets LET OP* een knop
     die het blok `location /notifications/hub` als beheerd blok in *Advanced* van de VaultX-host zet, met
     het voorbeeld, de controle en het terugdraaien van NPM beheren (#44). Enkel op klik van een beheerder.
175. [x] (#297) **Docs: de Bitwarden-apps op je gsm** (Android, iOS): server-URL, tweede stap, passkeys, wat er zonder
     push gebeurt (trekken om te synchroniseren) en waarom Authentik daar niet meedoet (lokaal inloggen).
176. [x] (#298) **Mobiele apps: push via de relay van Bitwarden** (plugin `push`, standaard uit). VaultX bewaart het
     pushtoken van de apps (nu aanvaard en weggegooid, #278) en meldt wijzigingen via de relay van Bitwarden
     (VS of EU), met een installation id en key van bitwarden.com/host die Jonas in *Integraties* zet. Zonder
     id en key gaat er niets naar buiten.

## Ronde 16 (8/12, zelf opgesteld na ronde 15: beveiliging, Bitwarden-pariteit, homelab, UX)

155. [x] **CI: wekelijkse audit van de afhankelijkheden.** (#282) `pip-audit` op `backend/requirements.txt` en
     `npm audit` op elk pakket (frontend, e2e, obsidian-plugin), elke week en met de hand te starten.
     Dependabot-meldingen staan uit in de repo; zo valt een bekende kwetsbaarheid toch op (een
     mislukte geplande run stuurt GitHub een mail). Niet op elke PR, zodat een nieuwe melding geen
     losstaande PR blokkeert.
156. [x] **Gedeelde kluis: wie je verwijdert, verliest ook de sleutel.** (#277) Haalt een beheerder iemand
     uit de organisatie in VaultX, dan verdwijnt ook zijn bewaarde organisatiesleutel; komt hij
     terug, dan moet een beheerder hem opnieuw bevestigen, zoals bij Bitwarden. Een groepssync uit
     Authentik laat de sleutel staan (anders moet na elke hapering iedereen opnieuw bevestigd
     worden). Volgt uit de ontwerpkeuze in `docs/vaultwarden-meldingen-2026.md`.
157. [x] **Prelogin: een onbekend adres is niet te onderscheiden aan de KDF.** (#276) Nu krijgt een onbekend
     adres altijd PBKDF2 met de standaardwaarden, en een account met Argon2id valt daar tussen op.
     Zoals Bitwarden: een onbekend adres krijgt vaste, uit het adres afgeleide instellingen
     (HMAC met de serversleutel), soms PBKDF2 en soms Argon2id.
158. [x] **Notities: versies vergelijken** (#283) zoals in de Configs-kluis: *Wijzigingen in deze versie*,
     *Verschil met nu*, *Vergelijk met…* en *Volledige tekst* (nu toont de versiegeschiedenis enkel de
     opgemaakte tekst van een versie).
159. [x] **Sync zonder N+1.** (#281) Een test telt de SQL-opdrachten van `/sync` met 1 en met 40 items
     (persoonlijk, van een organisatie, met bijlagen, mappen en Sends): het aantal mag niet
     meegroeien. Wat toch meegroeit, wordt gebundeld.
160. [x] **`doctor` en Systeemstatus: live sync via NPM nakijken.** (#280) De proxy host van VaultX zelf
     zonder *Websockets Support* in NPM geeft *LET OP* met de oplossing (de 404's op
     `/notifications/hub` in de log). Een proef via de publieke URL ziet ook een nginx ertussen die
     de upgrade laat vallen.
161. [x] **Configs-kluis: twee bestanden vergelijken.** (#284) In het ⋯-menu *Vergelijk met ander bestand…*,
     met de snelkiezer om het andere bestand te kiezen (bv. de nginx-config van twee hosts).
162. [x] **`doctor`: de OIDC-provider van VaultX in Authentik nakijken** (#286): de redirect-URI van
     `VAULTX_PUBLIC_URL`, de scopes en een e-mailmapping die `email_verified` doorgeeft (#82). Zonder
     leesrecht op providers: *INFO*, nooit *FOUT*.
163. [x] **Webkluis: Ctrl+O opent een item** (#285) op naam, gebruikersnaam of website, met de recent
     geopende items bovenaan, net als in Notities en de Configs-kluis (gedeelde snelkiezer, enkel
     id's in localStorage).
164. [x] **Bitwarden-API: wat de apps van 2026.11 aanroepen en VaultX niet kent.** (#278) De paden uit de
     officiële CLI en extensie naast de routes van VaultX leggen; wat een app echt nodig heeft (bv.
     `POST /accounts/verify-password`) komt erbij, de rest staat met reden in `docs/bitwarden.md`.
165. [x] **Archiveren vanuit de Bitwarden-apps.** (#279) De apps van 2026 tonen *Archiveren* bij elk item voor wie
     premium heeft (VaultX meldt premium, anders verdwijnen TOTP en bijlagen), en `bw archive item` bestaat.
     `PUT /api/ciphers/archive` en `/unarchive` geven nu 404. Per gebruiker bewaren zoals Bitwarden,
     `archivedDate` in de sync, en de webkluis en de Invuller laten gearchiveerde items weg uit
     de lijst en het invullen (gevonden bij 164).

## Ronde 15 (8/12, zelf opgesteld na ronde 14: CI, beveiliging naast Vaultwarden, ClusterForge)

145. [x] (#266) **CI: tijdslimiet per job.** Geen enkele job had `timeout-minutes`: een vastgelopen e2e-test
     houdt zijn runner dan tot 6 uur vast, en met 20 runners tegelijk (gratis plan) wacht de rest van de
     rij, ook main. Elke job krijgt een ruime grens (de traagste duurt zo'n 8 minuten); een test bewaakt
     het voor elke workflow.
146. [x] (#267) **e2e: `ws` 7.5.14** (GHSA-37g9-w4hg-h9qr, geheugen opblazen via automatische pongs) in de
     SignalR-client van de e2e-tests. Enkel tests, maar `npm audit` moet weer leeg zijn.
147. [x] (#268) **2FA *onthouden* vervalt bij elke wijziging van de tweede stap** (authenticator vervangen of
     weg, beveiligingssleutel erbij of weg, herstelcode gebruikt), zoals Vaultwarden 1.37.3. Nu vervalt
     het enkel bij een nieuw wachtwoord, het aanzetten van 2FA, *Overal afmelden* of een ingetrokken
     apparaat.
148. [x] (#269) **Prelogin: limiet per IP-adres**, zoals Vaultwarden 1.37.3: `/identity/accounts/prelogin` is
     zonder login te bevragen. En de teller per IP vergeet adressen zonder recente pogingen, zodat het
     geheugen niet blijft groeien.
149. [x] (#270) **Preflight: *te doen* en *goed om te weten* apart.** Een rij met *niets. De nodes melden zich
     vanzelf…* of *niets (standaard aan)* telt nu als *vraagt iets bij de update*; dat hoort bij de
     uitleg, niet bij wat je moet doen.
150. [x] (#271) **Systeemstatus in de webinterface** (plugin, enkel instantiebeheerders): de controles van
     `doctor` (database, migraties, Authentik, NPM, nodes met hun commit, …) met *Opnieuw controleren*,
     zonder SSH naar een node. Gebruikt `GET /api/v1/health/details`.
151. [x] (#272) **Configs-kluis: twee versies vergelijken**, niet enkel een versie met de vorige: in *Versies*
     kies je *Vergelijk met…* om te zien wat er tussen twee willekeurige versies veranderde.
152. [x] (#273) **Auditlog: elke actie een zin.** Een test zoekt alle auditacties in de backend en eist een
     Nederlandse zin in `auditText.ts`; de ontbrekende komen erbij.
153. [x] (#274) **Docs: de Vaultwarden-beveiligingsmeldingen van 2026 nagekeken** tegen VaultX (pictogrammen en
     SSRF, Sends tegelijk openen, import in een organisatie, anonieme hub, ingetrokken leden, delen dat
     halverwege faalt), met per melding waarom VaultX er (niet) onder valt.
154. [x] (#275) **Docs: README bijwerken** met wat sinds ronde 12 bij kwam (Configs-kluis, SSH-kluis, eenmalige
     links, verloopoverzicht, nodes in `doctor`, exportmeldingen).

## Ronde 14 (8/12, zelf opgesteld na ronde 13: beveiliging, audit, Configs-kluis, ClusterForge)

135. [x] (#256) **API-antwoorden nooit in een cache**: `Cache-Control: no-store` en `X-Content-Type-Options:
     nosniff` op elk antwoord van de backend, zoals Vaultwarden; een route met een eigen
     `Cache-Control` (pictogrammen, notitiebestanden) houdt die.
136. [x] (#257) **Noodkit en notities in de auditlog**: exporteren (noodkit, notities-zip) en importeren
     (notities) met enkel aantallen, zoals de Configs-kluis sinds #251.
137. [x] (#258) **ntfy-melding bij een volledige export** (hele Configs-kluis, alle notities, noodkit): een
     struikeldraad als iemand anders je sessie gebruikt. Zonder naam of inhoud, met een link naar de
     auditlog; uit te zetten in *Integraties*.
138. [x] (#259) **Auditlog leesbaar**: een kolom *Wat* in gewoon Nederlands met de details samengevat
     ("exporteerde 8 configs, hele kluis"), naast de technische actie.
139. [x] (#260) **Configs-kluis: *Nieuw bestand uit dit template…*** in het ⋯-menu van een template, met de
     invulvelden van #253 meteen in beeld.
140. [x] (#261) **Configs-kluis: verschil per bestand in het importvenster** voor de bestanden die een import
     zou bijwerken, voor je op *Importeren* klikt.
141. [x] (#262) **doctor: draaien alle nodes dezelfde commit?** Elke node meldt zich in de database (naam,
     commit, laatst gezien); `doctor` en het dashboard tonen een node die achterloopt na een
     ClusterForge-update.
142. [x] (#263) **e2e notities: Ctrl+O met recent geopende notities** (#250) in de browser, met een
     toegankelijkheidscontrole van de snelkiezer.
143. [x] (#264) **Docs ClusterForge**: de preflight toont *Bij de update* pas vanaf de update ná #248 (hij draait
     de geïnstalleerde code); uitleg en voorbeeld in `docs/clusterforge.md`.
144. [x] (#265) **Configs-kluis: snelkiezer (Ctrl+O)** met de recent geopende bestanden eerst, zoals in
     Notities.

## Ronde 13 (8/12, zelf opgesteld na ronde 11 en 12: bugfixes, media, ClusterForge; nieuwe functies als plugin)

123. [x] (#242) **CI: runs op main niet meer afbreken.** Alle CI-runs op main van 8/12 werden geannuleerd door de
     volgende merge (`cancel-in-progress`), dus main kreeg geen enkele volledige run. Enkel PR-runs
     afbreken; op main loopt de lopende run door en wacht alleen de nieuwste commit.
124. [x] (#244) **SSO-plugins: wijzigingen op het toestel zien.** `status` van het installatiescript vergelijkt de
     geplaatste bestanden met `SHA256SUMS` van de bundel. VaultX toont *gewijzigd op het toestel*
     (welke bestanden), de dagelijkse controle meldt het (ntfy probleem en *Opgelost*), en de audit
     bewaart het. Ook `deploy/sso-plugin-install.sh status`.
125. [x] (#243) **Media: laatste `media-verify` in *Integraties*** (wanneer, resultaat, fout). `media_sync.health`
     kent het al voor `doctor`, de kaart toont het nog niet.
126. [x] (#245) **VaultX Sync en vaultx-notes: tonen dat ze wachten** bij een `429` (melding in Obsidian, regel
     in de CLI), in plaats van stil tot een minuut te wachten.
127. [x] (#254) **Bitwarden: nieuwste CLI nu al lokaal tegen VaultX** (niet wachten op de workflow van maandag):
     breuken fixen, en slaagt ze, de geteste versie ophogen met `.github/scripts/bitwarden_tested.py`.
128. [x] (#249) **Notities: Dataview `LIST` en `TABLE` lezen ook het concept** van de open notitie (velden,
     tags, inline velden), zoals `TASK` sinds #238.
129. [x] (#253) **Configs-kluis: sjablonen met invulvelden**: `{{naam}}` en `{{naam|standaard}}` in een
     sjabloon; *Nieuw uit sjabloon* vraagt de waarden en vult ze in, in de browser.
130. [x] (#251) **Configs-kluis: exporteren en importeren in de audit** (aantal bestanden, geen namen of inhoud),
     zodat je ziet wanneer iemand de hele kluis exporteerde.
131. [x] (#250) **Notities: Ctrl+O toont eerst de recent geopende notities** (per toestel, zoals de snelkiezer
     van Obsidian), daarna de rest.
132. [x] (#246) **doctor: hoeveel Bitwarden-apps ouder zijn dan de geteste versie** (INFO, met de namen van de
     toestellen), zodat je ziet welke app een update nodig heeft.
133. [x] (#248) **ClusterForge: preflight toont wat er *Bij de update* moet gebeuren**: de CHANGELOG-rijen van de
     nieuwe commit die er nog niet waren, met hun kolom *Bij de update* (API en CLI), zodat stap 2 van
     het runbook vanzelf gaat.
134. [x] (#252) **CI: runs van al gemergde PR's overslaan.** Op 8/12 stonden 21 PR-runs (14 jobs elk) van al
     gemergde PR's in de rij en wachtte main uren. Een eerste job kijkt of de PR nog open is; zo niet,
     dan slaan alle jobs over (de run op main test dezelfde code). Lukt die controle niet, dan loopt alles.

## Ronde 12 (Jonas 7/12 00:44): zeven functies, elk als plugin, na de update naar SSO-beheer (`0af3ce0`)

Een deel bestaat al; per punt staat wat er is en wat ontbreekt. Enkel het ontbrekende wordt gebouwd,
als plugin (aan/uit, niets in de kern als hij uit staat).

115. [x] **Notities als Obsidian-vault op schijf**: Markdown, `[[wikilinks]]`, tags en frontmatter in
     een gewone map die de echte Obsidian-app rechtstreeks opent, zonder Obsidian-plugin. Er is al:
     notities in Obsidian-stijl en VaultX Sync (#148, heeft de Obsidian-plugin nodig). Ontbreekt: een
     map-sync zonder plugin (CLI `vaultx-notes sync <map>` die ontsleutelt op het toestel; de server
     blijft end-to-end versleuteld) en een zip-export van de vault met `.obsidian/`-basisinstellingen.
     *Gedaan in #225: `vaultx-notes.mjs` (zelfde engine als VaultX Sync, hernoemen aan de inhoud,
     `--watch`, `.trash/`), zip-export met `.obsidian/app.json`.*
116. [x] **Passkeys (FIDO2) in de kluis en invullen door VaultX Invuller**: de server bewaart
     `fido2Credentials` van Bitwarden-apps al versleuteld. Ontbreekt: tonen/beheren in de webkluis en
     WebAuthn-aanmelden via de Invuller (navigator.credentials afvangen, ondertekenen met de sleutel uit
     de kluis), eerst voor sites die een passkey in de kluis hebben. *Gedaan in #226 (plugin `passkeys`):
     tonen en verwijderen in de webkluis, mee bij delen en in de noodkit, Invuller 0.8.0 meldt aan met
     een venster (master password, teller, terug naar de browser). Aanmaken blijft bij de Bitwarden-apps.*
117. [x] **Wachtwoordgezondheid**: zwak, hergebruikt en gelekt (HIBP k-anonymity) bestaat al als plugin
     `wachtwoordgezondheid` (#76). Nagaan tegen zijn omschrijving; ontbreekt hoogstens: overzicht per
     app uit SSO-beheer en een melding bij een nieuw gelekt wachtwoord. *Gedaan in #224: dagelijkse
     controle na het ontgrendelen, de server onthoudt enkel ids van gelekte items, ntfy bij een nieuw
     lek (+ Opgelost), badges per app in Apps controleren… en SSO > Overzicht.*
118. [x] **SSH-kluis**: SSH-sleutels als items (Bitwarden-type 5 bestaat in de webkluis), te koppelen
     aan een login uit de gewone kluis, plus een SSH-agent zonder sleutels op schijf (agent op het
     toestel die de sleutels uit de ontgrendelde kluis enkel in het geheugen houdt; `SSH_AUTH_SOCK`).
     Ontbreekt: koppeling item-login, de agent, docs. *Deel 1 in #230: sleutel maken en plakken in de
     webkluis, koppelen aan logins, docs/ssh-kluis.md. Deel 2 in #231: vaultx-ssh-agent (sleutels enkel
     in het geheugen, ssh_config per gekoppelde login, vergrendelen na 8 uur, stopt bij plugin uit),
     getest met de echte ssh-add, ssh-keygen -Y sign, ssh -G en een SSH-login op OpenSSH 10.6.*
119. [x] **Delen met vervaldatum via eenmalige link**: Send (#100/#113) heeft vervaldatum en maximaal
     aantal keer openen. Ontbreekt: "eenmalig" als één klik (max 1, daarna weg), een kluisitem rechtstreeks
     delen als Send, en een overzicht van open links. *Gedaan in #223: de inhoud wordt na het openen van
     de server gewist, de publieke pagina vraagt eerst een klik, en ntfy meldt het openen.*
120. [x] **Noodtoegang na X dagen wachten**: bestaat als plugin `noodtoegang` (#102/#114, wachttijd in
     dagen, bekijken of overnemen). Nagaan tegen zijn omschrijving; ontbreekt hoogstens: herinneringen
     tijdens de wachttijd via het meldingscentrum (punt 121). *Gedaan in #222: 1 dag vooraf en als de
     toegang open is, via het verloopoverzicht en ntfy.*
121. [x] **Verloopoverzicht + meldingscentrum**: certificaten (NPM, #62), API-sleutels (#70), tokens
     (Authentik-API-token, media-token, VaultX Sync-toestellen) en vervaldata in kluisitems (veld
     `vx:verloopt`) op één pagina, met een meldingscentrum in VaultX (lijst + ntfy) dat waarschuwt
     30/7/1 dagen vooraf. *Gedaan in #221 (plugin `verloopoverzicht`): ook certificaten in Authentik en
     kaarten; het meldingscentrum is de centrale ntfy (#219), geen aparte lijst in VaultX. Het token van
     media en ntfy kent VaultX niet, toestellen van VaultX Sync verlopen niet.*

122. [x] **Bestanden/Configs-kluis** (Jonas 7/12 01:45): aparte, end-to-end versleutelde kluis met
     mappen en submappen voor configs, txt-bestanden, scripts en templates (nu overal verspreid), met
     versiegeschiedenis, zoeken en syntax-highlighting. Als plugin; hergebruikt wat kan van Notities
     (versleuteling, versies, highlight.js) maar met een eigen boom en zonder Markdown-weergave.
     *Gedaan in #233 (plugin `configs-kluis`, migratie 0054): menu Configs-kluis met boom, zoeken in
     namen en inhoud, editor met kleuren en regelnummers, een versie per bewaring (50) met vergelijken
     en terugzetten, conflicten tussen toestellen, templates, map/zip importeren (opnieuw importeren
     werkt bij) en zip exporteren (scripts uitvoerbaar). Paden en namen enkel versleuteld, ook niet in
     de URL.*

## Ronde 11 (7/12 avond, zelfde focus: bugfixes, media, ClusterForge; nieuwe functies als plugin)

105. [x] (#236) **Media: snapshot-lijst toont wat opgeruimd werd**: Integraties-kaart *Snapshots op media* met
     "bewaard: laatste/week/maand" per snapshot en het aantal opgeruimde bij de laatste push.
106. [x] (#237; de inhoud werd al doorzocht, nu met de regel en markering) **Media: viewer zoekt ook in notitie-inhoud** (nu enkel titels) en toont bijlagen inline (afbeeldingen).
107. [x] (#202) **doctor: `media-verify` ouder dan 2 dagen = let op**, zodat een stilgevallen timer opvalt.
108. [x] (#203, als veld `commit` in /health/ready) **ClusterForge: `GET /api/v1/health/version`** zonder sleutel (enkel versie en schema), zodat
     ClusterForge na een update per node kan nagaan of de juiste commit draait.
109. [x] (#235) **SSO-plugins: bundel ondertekenen**: SHA-256 van de bundel ook in `plugin.json` van het register
     en in de audit bij elke uitrol, zodat je later ziet welke bundel op een toestel staat.
110. [x] (#204) **VaultX Sync: dialoog toont de limiet** (aanvragen per minuut), en `doctor --only plugins` meldt
     toestellen die de laatste 24 uur begrensd werden.
111. [x] **Notities: Dataview `TASK` afvinken in de weergave** (zoals ```tasks), met de juiste regel in de juiste notitie. *Gedaan in #238: vinkje met notitie, regel en vingerafdruk van de regel; `TASK` leest het concept van de open notitie.*
112. [x] **Bitwarden-latest workflow: `BITWARDEN_TESTED` mee laten bewegen**: als de nieuwste CLI slaagt,
     opent de workflow een PR die de vaste versie in ci.yml en `vault_auth.py` samen ophoogt.
     *Gedaan in #240: vaste versie in `.github/bitwarden-cli-version` (GITHUB_TOKEN mag geen workflows pushen), job `ophogen`.*
113. [x] **E2E: VaultX Sync 429** in de Obsidian-e2e (limiet laag zetten, sync moet toch afgerond raken). *Gedaan in #239: tweede VaultX met limiet 10, `obsidian-plugin/e2e/limiet.ts`.*
114. [x] (#234) **Docs: runbook update met preflight-API** in `docs/clusterforge.md` als vaste stap vóór elke update,
     met wat te doen bij `pip_install: true` en `downgrade: true`.

## Ronde 10 (7/12, zelfde focus: bugfixes, media, ClusterForge; nieuwe functies als plugin)

94. [x] (#193, upload; geen URL om SSRF te vermijden) **ClusterForge: preflight via de API**: `GET /api/v1/health/preflight?bundle=<url>` of een
    upload van de tarball, zodat ClusterForge niet op de node hoeft te SSH'en; zelfde contract als #182.
95. [x] (#200; VaultX verwijdert met DELETE, brief bijgewerkt) **Media: snapshots opruimen op media**: VaultX vraagt media om enkel de laatste N (instelbaar)
    en één per week/maand te bewaren (protocol uitbreiden, brief voor het media-project).
96. [x] (#198; zonder KaTeX/highlight.js) **Media: viewer toont ook Dataview en callouts**: de alleen-lezen viewer rendert notities met
    dezelfde markdown als de webinterface (callouts, taken, voetnoten).
97. [ ] **SSO-plugins: tweede plugin**: een SSO-knop voor een andere app zonder eigen OIDC uit Jonas'
    lijst (open punten Rustdesk/Wger nakijken), of TrueNAS-hulpscript; met dezelfde installer-afspraken.
98. [x] (#197) **SSO-plugins: uitrol vanuit ClusterForge testen**: e2e die de bundel (#164) uitpakt en
    `vaultx-install.sh` draait zoals ClusterForge zou doen, zonder VaultX-SSH.
99. [x] (#196; drempel = vaste CLI-versie in ci.yml) **Bitwarden-apps: oude client melden**: *Mijn kluis* > apparaten markeert een Bitwarden-client
    die ouder is dan de laatst geteste versie (uit de wekelijkse `bitwarden-latest`-workflow).
100. [x] (#191) **doctor: `--only <check>`**: één controle draaien (bv. `media-sync`) voor timers en ClusterForge.
101. [x] (#192) **Notities: Dataview `TASK`-query's**: `TASK FROM #tag WHERE !completed` als takenlijst (alleen lezen).
102. [x] (#194) **Security: rate limit op `/api/v1/me/notes` met kluistokens**: per apparaat, zodat een
    verkeerd ingestelde VaultX Sync de server niet overspoelt; melding in de Obsidian-dialoog.
103. [x] (#199) **E2E: preflight en media-verify in CI**: CLI-tests tegen een echte checkout van de vorige
    release-commit (git worktree) in de CI-job.
104. [x] (#195) **Docs: plugins-overzicht met achtergrondtaken en env-variabelen** per plugin, gegenereerd uit
    `app/plugins.py` en getest zodat het niet veroudert.

## Ronde 9 (7/12, zelfde focus: bugfixes, media, ClusterForge; nieuwe functies als plugin)

82. [x] (#179) **Media: kop van de snapshot tonen vóór terugzetten**: datum, instantie, schema en aantallen
    (gebruikers, items, notities) uit de onversleutelde kop, zodat je de juiste snapshot kiest;
    waarschuwing als het schema niet past, vóór je TERUGZETTEN typt.
83. [x] (#180) **Media: `media-verify`**: CLI + systemd-timer (zoals `verify-backup`) die de nieuwste snapshot
    van media haalt, met de wachtzin opent en schema en aantallen naast de live database legt;
    resultaat in `doctor` en de metrics. Zo weet je dat de noodkopie echt werkt.
84. [x] (#181) **Runbook: VaultX volledig herstellen vanuit media**: nieuwe cluster met ClusterForge op de
    commit uit de kop, terugzetten, 2FA van de kluis (andere `VAULTX_SECRET_KEY`), Bitwarden-apps en
    VaultX Sync opnieuw aanmelden. In `docs/`, gelinkt vanuit de Integraties-kaart.
85. [x] (#182, CLI; versie per node staat al in /health/ready) **ClusterForge: preflight vóór een update**: `python -m app.cli preflight --to <commit>` of
    `GET /api/v1/health/preflight` zegt welke migraties er komen, of er nieuwe pip-afhankelijkheden zijn
    (zoals `asyncssh[bcrypt]`) en of de nodes dezelfde versie draaien; contract in `docs/contract/`.
86. [x] (#183; de Invuller logt niet via /identity in en heeft eigen versiebeheer, melding "oud" enkel voor VaultX Sync in #174) **Versie van alle clients per apparaat**: naast VaultX Sync ook de Bitwarden-apps
    (`Bitwarden-Client-Version`) en de Invuller in `vault_devices.client_version`; *Mijn kluis* >
    apparaten toont het, met een melding bij een oude client.
87. [x] (#184) **VaultX Sync-toestellen afmelden vanuit de Obsidian-dialoog**: knop *Afmelden* per toestel
    (zelfde als bij de kluisapparaten), met audit.
88. [x] (#185) **SSO-plugins: dagelijkse controle als plugin-achtergrondtaak**: elke dag *Controleren* op alle
    doelen (gewone login aanwezig, SSO-knop werkt, versie verouderd); ntfy bij een verandering,
    dashboardwaarschuwing; slaat over als de plugin uit staat.
89. [x] (#186) **E2E voor SSO-plugins in de webinterface**: asyncssh-server in het e2e-script, doel aanmaken,
    host key bevestigen, uitrollen met private key, logboek en status zien.
90. [x] (#187; item-, Send- en noodtoegangvensters hadden al axe, geen nieuwe fouten) **A11y: axe ook in de kluis-e2e's**: itemvenster, Send-venster, noodtoegang en gedeelde kluizen;
    gevonden fouten oplossen.
91. [x] (#188; enkel 2 *minor* gevonden, geen *moderate*: lege tabelkoppen, nu overal een verborgen kop "Acties") **A11y: minder ernstige axe-meldingen**: `E2E_AXE_REPORT=1` op de rooktest, de *moderate*-
    meldingen (landmarks, kopniveaus) opruimen.
92. [x] (#189) **Media: grootte bewaken**: snapshotgrootte in de metrics en de Integraties-kaart, waarschuwing
    boven een drempel (bijlagen groeien), test met 5000 items voor geheugen en tijd.
93. [x] (7/12: geen open dependabot-PR's) **Dependabot-updates** die groen zijn mergen, één per PR, met de vaste testronde.

## Ronde 8 (6/12 avond, focus van Jonas deze week: bugfixes, media, ClusterForge; nieuwe functies als plugin)

69. [x] (#164) **SSO-plugin-bundel voor ClusterForge**: `GET /api/v1/sso-plugins/<key>/bundle` (API-sleutel van een
    beheerder) geeft dezelfde tar met `plugin.json`, installer en bestanden, met de SHA-256 in een header,
    zodat ClusterForge later dezelfde uitrol kan doen (keuze van 6/12: VaultX register + SSH, ClusterForge mag volgen).
70. [x] (#173) **SSO-plugins: SSH-sleutel per uitrol**: naast het wachtwoord een private key plakken (met
    passphrase), net als het wachtwoord enkel in het geheugen voor die ene uitrol, nooit bewaard.
71. [x] (#169, enkel melding: weghalen via de bestaande NPM-knoppen) **SSO-migratie: dubbele login herkennen**: een app met eigen SAML/OIDC in Authentik én nog
    forward-auth in NPM (Zabbix, open punt uit Jonas' SSO-documentatie) als waarschuwing met
    "forward-auth weghalen" (dry-run, journaal).
72. [x] (#166) **Media-sync in de Integraties-kaart**: leeftijd van de laatste snapshot met een badge
    (op tijd / achter / mislukt) uit de nieuwe `health`, en de laatste fout voluit.
73. [x] (#175, vond ook een bug: de bevestiging na het terugzetten verdween meteen) **E2E voor terugzetten vanuit media**: nep-media in het e2e-script, terugzetten via de
    webinterface in een lege VaultX, daarna inloggen in de kluis.
74. [x] (#167) **Plugins-pagina linkt naar instellingen**: bij een plugin met een groep op *Integraties*
    (media, HIBP, Authentik) een link "Instellen", en bij een plugin met een pagina een link "Openen".
75. [x] (#168) **Dataview: inline velden**: `sleutel:: waarde` in de tekst telt als veld (zoals Dataview),
    ook in `WHERE`, `SORT` en `TABLE`.
76. [x] (#174) **VaultX Sync: versie in VaultX tonen**: de Obsidian-plugin stuurt zijn versie mee; *Notities* >
    *Obsidian* toont per toestel welke versie het heeft en of er een nieuwere is.
77. [x] (#165) **Contract van `doctor --json` bijwerken**: de checks `plugins` en `media-sync` in
    `docs/contract/` en in de contracttest, zodat ClusterForge erop kan rekenen.
78. [x] (#176; terugzetblok al in #175) **A11y-ronde op de nieuwe schermen**: axe op *SSO-plugins*, het terugzetblok en Dataview-tabellen
    in de e2e, fouten oplossen.
79. [x] (#170 voor #150) **Dependabot-updates** die groen zijn mergen (#150 e.a.), één per PR, met de vaste testronde.
81. [x] (#177) **Links-e2e: CSP-melding uit DOMPurify in een nieuwere Chromium**: uitgezocht: niet
    DOMPurify maar Chromium zelf (158) meldt "Executing inline event handler … blocked" al bij het parsen
    van een `on*`-attribuut in een inert document (`DOMParser`, `<template>`, `createHTMLDocument`),
    ook zonder DOMPurify. Er draait niets. De e2e negeert die ene melding nu enkel tijdens de leesbare
    versie en klikt het gesaneerde element aan om te bewijzen dat er niets uitvoert.
80. [x] (#172) **Rustdesk en Wger op de SSO-migratiepagina**: herkennen in de catalogus met de aanbevolen
    methode (open punten uit Jonas' SSO-documentatie), met de instellingen die de app nodig heeft.

## Ronde 7 (6/12, planning van Jonas: plugins, Obsidian, media, dan deze lijst)

56. [x] (#147) **Plugins**: kern altijd aan, 14 plugins aan/uit bij *Instellingen > Plugins*.
57. [x] (#148) **Obsidian**: plugin VaultX Sync, notities end-to-end gesynchroniseerd met een Obsidian-kluis.
58. [x] (#149) **Sync met media**: versleutelde read-only snapshot naar het media-project, viewer, terugzetten.
59. [x] (#151) **VaultX Sync downloaden uit VaultX zelf**: de plugin wordt mee gebouwd met de webinterface;
    *Notities* > *Obsidian* geeft `main.js` + `manifest.json` (zip) en de stappen, geen CI-artefact meer nodig.
60. [x] (#156) **Media-sync bewaken**: laatste push op het dashboard, ntfy-melding na een mislukte push,
    `doctor` en `/api/v1/metrics` tonen de leeftijd van de laatste snapshot.
61. [x] (#157) **Terugzetten vanuit media in de webinterface**: in een lege, nieuwe VaultX (beheerder) een
    snapshot kiezen, wachtzin, bevestigen; nu kan dat enkel via API of CLI.
62. [x] (#162, eigen plugin) **Dataview-lite in Notities**: een ```` ```dataview ```` blok met `LIST`/`TABLE ... FROM #tag
    WHERE ... SORT` wordt in de webinterface getoond (alleen lezen), zodat notities uit Obsidian er ook
    in VaultX bruikbaar uitzien.
63. [x] (#152 blokverwijzingen, #161 inline voetnoten, regeleinden, [/] en [-], insluiten zonder eigenschappen) **Obsidian-syntaxis in de webinterface nakijken**: callouts, `![[insluiten]]`, blokverwijzingen
    `^id`, `==markeren==`, `%%commentaar%%`, frontmatter-eigenschappen; wat ontbreekt, toevoegen met tests.
64. [x] (#73) **Obsidian Tasks-syntaxis**: taken met `📅`, `⏳`, `🔁`, prioriteiten en `✅ datum` in de takenlijst
    van VaultX (#73) lezen en schrijven zoals de Tasks-plugin, zodat beide kanten dezelfde taken tonen.
65. [x] (#160, als beveiligde notities in plaats van een zip: zo leesbaar in elke Bitwarden-app) **Noodkit met notities**: de versleutelde noodkit (#77) neemt optioneel ook de notities mee
    (Markdown in een zip, met dezelfde wachtzin).
66. [x] (#158) **Plugins in config-backup en doctor**: de nachtelijke configuratie-export (#57) bewaart welke
    plugins uit staan; `doctor` meldt uitgezette plugins en plugins die wachten op een andere.
67. [x] (#159) **CI sneller**: de grote notes-e2e-job opsplitsen in parallelle jobs (kluis, notities, beheer,
    Obsidian/media), zodat een PR sneller groen is en een fout sneller zichtbaar.
68. [x] (#163) **Documentatie bijwerken**: README en `docs/README.md` met plugins, Obsidian en media-sync,
    plus een schermafbeelding van *Instellingen > Plugins*.

## Ronde 6 (1/12, van Jonas, met voorrang)

52. [x] (#127) **Standalone integraties**: Authentik-API-token (en URL), ntfy en HIBP instelbaar in
    VaultX zelf (Integraties), versleuteld in de database, env-variabele als fallback.
53. [x] (#128) **Authentik-account koppelen in plaats van een leeg account**: akadmin maakte een
    nieuw, leeg account. Nu een keuzescherm (koppelen of bewust nieuw), koppelen vanuit je
    accountpagina (ruimt het lege account op) en `delete-empty-user`.
54. [x] (#129) **Lokaal inloggen ook van buitenaf**: verplichte tweede stap, limiet per IP bovenop
    de vergrendeling per account, ntfy-melding bij elke externe lokale login, link "Inloggen
    zonder Authentik" onder de Authentik-knop, aangepaste tekst op de loginpagina.
55. [x] (#130) **NPM bij Integraties en time-outs**: NPM-koppelingen tonen, testen en toevoegen bij
    Integraties, raad een apart NPM-account zonder 2FA (geen 2FA-code in VaultX, op vraag van
    Jonas); elke testknop geeft na 10 s op met een duidelijke fout.

## Ronde 5 (1/12, van Jonas, vóór de rest)

50. [x] (#125) **Staan al je apps in de kluis?** ClusterForge geeft zijn selfhosted apps door aan VaultX;
    de webkluis toont welke nog geen item hebben, maakt er een aan (gebruiker, wachtwoord, TOTP)
    en laat apps zonder login taggen als "geen login".
51. [x] (#126) **Automatisch invullen bij een passend adres, ook Enter** (SSO-achtig): de Invuller vult ook
    in als er meerdere items passen (laatst gekozen item per site), met schakelaars in de extensie.

## Ronde 4 (1/12, na bestand-Sends en noodtoegang overnemen)

Volgorde: eerst wat zonder risico meteen helpt (opruimen, laadtijd, controles), dan gebruiksgemak,
dan de grote Bitwarden-functies.

38. [x] (#115) **Prullenbak automatisch legen**: items die langer dan `VAULTX_VAULT_TRASH_DAYS` in de
    prullenbak liggen definitief weg, met bijlagen en audit. Standaard uit (Bitwarden: 30 dagen),
    want na het incident van 23/11 wil je niets stil kwijt.
39. [x] (#116) **Webinterface sneller laden**: zware bibliotheken (diagrammen, Argon2) pas laden als een
    pagina ze nodig heeft; de waarschuwing over de bundelgrootte bij `npm run build` weg.
40. [x] (#117) **Toegankelijkheid**: axe-core in de rooktest van alle pagina's; ernstige fouten (labels,
    contrast, knoppen zonder naam) oplossen.
41. [x] (#118) **Index op elke foreign key**: een test die ontbrekende indexen vindt en een migratie voor wat
    ontbreekt (verwijderen van gebruikers en organisaties blijft zo snel).
42. [x] (#119) **CSP-overtredingen melden**: de browser rapporteert ze aan VaultX (`report-to`), ze komen
    beperkt in de audit; zo valt een kapotte of aangevallen pagina op.
43. [x] (#120) **Contract voor ClusterForge vastleggen**: JSON-schema's van `doctor --json`,
    `verify-backup --json` en `/api/v1/health/details` in de repo, met een test, zodat een
    ClusterForge-taak niet stil breekt.
44. [x] (#121) **Beveiligingsmeldingen in de kluis**: nieuw apparaat aangemeld, reeks mislukte pogingen,
    noodtoegang aangevraagd of overgenomen: bovenaan *Mijn kluis*, zonder e-mail.
45. [x] (#122) **Bulkacties in de webkluis**: meerdere items tegelijk naar een map, de prullenbak of een
    gedeelde kluis.
46. [x] (#123) **Aan de slag**: checklist voor een nieuwe gebruiker (kluis activeren, extensie koppelen,
    tweestapsverificatie, noodtoegang) en `docs/aan-de-slag.md`.
47. [x] (#124) **Docs nalopen**: verouderde "nog niet"-zinnen en fase-verwijzingen weg, een index
    `docs/README.md`.
48. [x] **Sleutelrotatie van de user key** (gedaan in 202-204, #329-#331): nieuwe user key, alles opnieuw versleuteld in de browser
    (items, mappen, Sends, noodtoegang, lidmaatschappen), zoals Bitwarden "Rotate encryption key".
49. [x] **Inloggen in de Bitwarden-apps via Authentik** ("Enterprise single sign-on"); het master
    password blijft nodig om te ontgrendelen. Gedaan in 177-179 (#300, #302, #303).

## Ronde 3 (1/12, na Send en noodtoegang)

Volgorde: klein en meteen nuttig eerst (prestaties, veiligheid, updates via ClusterForge), daarna
gebruiksgemak en de grotere functies.

26. [x] (#103) **Gzip op sync en itemlijsten**: een volle kluis is snel megabytes JSON; enkel op de
    Bitwarden-paden die het nodig hebben, niet op bijlagen of pagina's met invoer van buitenaf.
27. [x] (#104) **Pogingen per IP-adres beperken** op `/identity/connect/token` (wachtwoord, API-sleutel,
    Send): naast de blokkering per account ook een grens per IP, met `Retry-After`.
28. [x] (#105) **Veilig tijdens een rolling update van ClusterForge**: een node met oudere code dan het
    databaseschema weigert schrijven (503 met `Retry-After`) in plaats van half te werken.
29. [x] (#106) **Sends in de webkluis**: lijst, nieuwe tekst-Send, link kopiëren, intrekken, zonder
    Bitwarden-app.
30. [x] (#107) **Kluisoverzicht voor beheerders**: per gebruiker kluis actief, tweestapsverificatie,
    laatste sync, aantal apparaten (geen inhoud), zoals de admin-pagina van Vaultwarden.
31. [x] (#108) **Back-up controleren**: `python -m app.cli verify-backup <dump>` zet de nachtelijke dump
    in een tijdelijke database terug en draait `doctor` erop; geschikt voor een ClusterForge-taak.
32. [x] (#109) **Audit exporteren** (CSV) en een bewaartermijn instellen.
33. [x] (#110) **Webkluis sneller bedienen**: sneltoetsen (`/` zoeken, `n` nieuw, Esc) en kopieerknoppen
    voor gebruikersnaam en wachtwoord in de lijst.
34. [x] (#111) **Nieuwste Bitwarden-CLI wekelijks testen**: geplande CI-job met `@bitwarden/cli@latest`
    naast de vaste versie, zodat een breuk vóór de update van de apps opvalt.
35. [x] (#112) **Handleiding VaultX met ClusterForge**: updaten, terugdraaien, back-up terugzetten en
    controleren, in één document.
36. [x] (#113) **Bestanden via Send** (zelfde opslag en grenzen als bijlagen).
37. [x] (#114) **Noodtoegang overnemen**: na goedkeuring kan de vertrouwde persoon een nieuw master
    password zetten (zoals Bitwarden "Takeover").

## Ronde 2 (30/11, na gedeelde kluizen)

Volgorde: klein en meteen bruikbaar eerst, daarna de grotere Bitwarden-functies.

15. [x] (#92) **Wachtzin-generator**: naast het wachtwoord ook een wachtzin (EFF-woordenlijst, scheidingsteken,
    hoofdletters, cijfer), zoals Bitwarden. Alles in de browser.
16. [x] (#93) **Leden in één klik bevestigen**: beheerders zien bij het ontgrendelen "N leden wachten" en
    bevestigen ze allemaal tegelijk (de sleutel wordt nog altijd enkel in de browser versleuteld).
17. [x] (#94) **Bijlagen bij gedeelde items**: uploaden, downloaden en delen van items met bijlagen
    (sleutel per bijlage met de organisatiesleutel).
18. [x] (#95) **Audit van gedeelde kluizen**: wie maakte, wijzigde, deelde of verwijderde welk gedeeld item,
    en wie bevestigde welk lid (zonder inhoud), zichtbaar in het auditlog van de organisatie.
19. [x] (#96) **Rooktest van alle pagina's** in Chromium: elke pagina laadt zonder fouten in de console
    (vangt fouten in het lazy laden en in de Content-Security-Policy).
20. [x] (#97) **Sync sneller bij gedeelde kluizen**: toegang en collecties met een handvol queries in plaats
    van per organisatie; test met 2000 items en 50 collecties. Gemeten: de sync deed al een vast
    aantal queries (2000 items in ~0,1 s); een lid haalt nu enkel de items van zijn collecties op
    (filter in SQL), en de test bewaakt het aantal queries.
21. [x] (#98) **Metrics voor bewaking** (`/metrics`, Prometheus-formaat): verzoeken, syncduur, sessies,
    staat van LDAP-outpost en NPM-sync. Enkel met token of van vertrouwde adressen, zodat
    ClusterForge of Uptime Kuma kan meekijken.
22. [x] (#99) **`bw login --apikey`**: persoonlijke API-sleutel voor de Bitwarden-CLI (client_credentials),
    voor scripts op servers zonder master password in de shellgeschiedenis.
23. [x] (#100) **Send**: tekst tijdelijk delen via een link, met vervaldatum, maximum aantal keer openen en
    optioneel wachtwoord; werkt ook vanuit de Bitwarden-apps. Bestanden later.
    Publieke pagina `/send`; migratie 0033.
24. [x] (#102) **Noodtoegang**: een vertrouwd persoon kan na een wachttijd je kluis bekijken (overnemen later),
    zoals bij Bitwarden.
25. [x] (#101) **Wijzigingenlijst per versie** (`CHANGELOG.md`): per PR wat er nieuw is, welke migratie en
    wat te testen, zodat een update via ClusterForge voorspelbaar blijft.

## Ronde 1 (30/11)

### Ideeën van Jonas (eerst)

Werkvolgorde: 2, 4 en 3 eerst (klein, meteen bruikbaar). Punt 1 raakt de hele Bitwarden-API (organisaties,
collecties, sleutels per lid) en wordt een eigen reeks PR's na de kleine punten 5 tot 14.

1. [x] **Gedeelde kluizen** (#89, #90, #91) met rechten per persoon of groep (later ook voor klanten).
   Bitwarden-organisaties en collecties, zodat de Bitwarden-apps en de extensie ze tonen.
   Teams van VaultX (en dus Authentik-groepen) krijgen toegang per collectie: lezen,
   bewerken of beheren. Sleutels blijven end-to-end: de organisatiesleutel wordt in de browser
   gemaakt en per lid versleuteld.
   Reeks (keuze 30/11: Bitwarden-organisaties, aanbevolen; Jonas kan nog bijsturen):
   - [x] 1a (#89) datamodel (migratie 0029), aanzetten, leden bevestigen, collecties met toegang
     per team of persoon, sync en `/api/collections` voor de Bitwarden-clients.
   - [x] 1b (#90) items in een organisatie maken, delen, bewerken en verwijderen vanuit de apps
     (`/ciphers/create`, `/ciphers/{id}/share`, `collections_v2`), met de rechten per collectie.
   - [x] 1c (#91) webkluis: gedeelde kluis aanzetten, leden bevestigen, collecties en toegang beheren,
     items van de organisatie tonen, maken en delen (e2e in Chromium).
   - [x] 1d (#90) e2e met de echte Bitwarden-CLI (`bw list items --organizationid`, `bw move`).
2. [x] **Wachtwoordgezondheid** (#76): zwakke, dubbele en gelekte wachtwoorden. Alles in de browser
   na ontgrendelen; gelekt via Have I Been Pwned met k-anonimiteit (enkel de eerste 5 tekens
   van de SHA-1 verlaten de browser). Geen sterkteregels bij het opslaan.
3. [x] **Wachtwoorden roteren** (#78) voor eigen apps via hun API: NPM (gebruikers), Proxmox
   (`pveum`/API-gebruikers, enkel realm `pve`), OPNsense (lokale gebruikers). Nieuw wachtwoord
   in de browser maken, eerst in de kluis bewaren (vorige versie blijft), dan in de app zetten,
   dan testen; bij een fout terug.
4. [x] **Noodkit** (#77): versleutelde export op papier of USB. Een PDF/HTML-pagina met de
   herstelgegevens en een versleuteld exportbestand (Bitwarden-formaat, met een eigen
   wachtwoord), plus uitleg hoe je terugzet zonder VaultX.

### Resterende verbeterlijst (controle 2 en 3)

5. [x] **`/health/ready` kent de migratiestand** (#79): 503 zolang de database niet op de
   verwachte Alembic-revisie staat. ClusterForge kan zo per node wachten tot de update klaar is.
6. [x] **Uitsluitingstellers atomair** (#80) in SQL (`failed_logins = failed_logins + 1`) voor
   wachtwoordlogin, wachtwoord wijzigen en de Bitwarden-login.
7. [x] **Automatische login "iedereen"** (#81) enkel voor instantiebeheerders, en redirect-URI's
   enkel naar domeinen van de eigen NPM-hosts (tenzij een instantiebeheerder het toestaat).
8. [x] **Kluis enkel op een geverifieerd e-mailadres** (#82) uit Authentik (of een account dat een
   beheerder aanmaakte), zodat niemand het adres van een ander kan bezetten.
9. [x] **Frontendtests en lint in CI** (#83; oxlint i.p.v. ESLint, want typescript-eslint kent TypeScript 7 nog niet): vitest voor `markdown.ts` (XSS-voorbeelden),
   `crypto.ts` (testvectoren) en `tasks.ts`; ESLint met `react-hooks`.
10. [x] **`X-Forwarded-Proto` en `X-Forwarded-For`** (#84) enkel van de vertrouwde proxy
    (`VAULTX_TRUSTED_PROXIES`), ook in de Docker-nginx.
11. [x] (#85) **Laadtijd**: admin-pagina's, Mijn kluis en Notities lazy laden.

### Nieuw

12. [x] (#86) **ClusterForge-integratie**: `python -m app.cli doctor --json` en een
    `GET /api/v1/health/details` met dezelfde controles, zodat ClusterForge na een update per
    node kan beslissen of hij verder mag (zonder SSH-uitvoer te lezen).
13. [x] (#87) **Runbook "LDAP-login lukt niet meer"**: MFA-flow terugzetten zonder VaultX (in Authentik
    zelf), break-glass per app, en de outpost-logs lezen.
14. [x] (#88) **Uitloggen overal via Authentik**: back-channel logout met verplichte `exp` en
    `jti` tegen hergebruik, en een knop "overal afmelden" die ook de Bitwarden-apparaten
    afmeldt. Gebouwd: `jti` verplicht en eenmalig; `exp` gecontroleerd als hij er staat, anders
    maximaal 5 minuten oud, zodat een token zonder `exp` blijft werken.
