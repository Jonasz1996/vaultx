# Auditlog: doorzoeken, exporteren en bewaartermijn

Elke login, wijziging en weigering staat in de **auditlog** (pagina *Audit*). De log is
append-only: elke regel bevat de SHA-256-hash van de vorige regel in dezelfde keten (één keten per
organisatie en één voor de instantie). Een databasetrigger verbiedt wijzigen en wissen; **Keten
controleren** rekent de hele keten na en toont de eerste regel die niet klopt. VaultX doet dat ook
zelf, [elke dag](#elke-dag-nagerekend).

## Kolom *Wat*

De tabel toont per regel een korte zin in gewoon Nederlands met de details samengevat, bv.
*Configs exporteren: 8 bestanden, hele kluis* of *Aanmelden met wachtwoord: wachtwoord onjuist*.
De technische actie (`vault.config.export`) staat er klein onder; daarop filtert *Actie-prefix*.
Bij een mislukte of geweigerde poging komt de reden achter de zin, bij kluisacties de client
(*via Edge-extensie*). Resultaten heten *gelukt*, *mislukt* en *geweigerd*. Elke actie die de
backend kan schrijven heeft een zin, ook die enkel als *geweigerd* voorkomen (een test in
`backend/tests/test_audit_text.py` zoekt ze in de code en faalt als er een ontbreekt). Enkel een
regel van een oudere of nieuwere versie kan zonder zin staan: dan toont de tabel de code. De
details staan altijd volledig onder *bekijk*. De CSV-export blijft technisch (actie en details als
JSON).

## Exports en imports van je gegevens

Exports en imports gebeuren in de browser (de server ziet de inhoud nooit), maar staan wel in de
auditlog, met **enkel aantallen**, nooit titels, paden of inhoud:

| Actie | Wanneer | Details |
|---|---|---|
| `vault.export` | *Noodkit…* of *Exporteren…* in de webkluis | `format` (`noodkit`, `json` of `zip`), `items`, `notes`, `attachments`, `versleuteld` |
| `vault.note.export` | *Notities* > ⋯ > *Exporteren* (onversleutelde zip) | `notes`, `attachments` |
| `vault.note.import.done` | na een import van notities | `notes`, `attachments`, `skipped` |
| `vault.config.export` | *Configs-kluis* > *Exporteren (zip)* | `count`, `scope` (`alles` of `map`) |
| `vault.config.import.done` | na een import in de Configs-kluis | `created`, `updated`, `unchanged`, `skipped` |

De browser meldt ze na afloop (zoals Bitwarden een kluis-export meldt). Lukt dat melden niet, dan
gaat de export of import toch door. Een volledige export (hele Configs-kluis, alle notities,
noodkit, kluis-export) geeft ook een ntfy-melding met prioriteit 3, zonder naam (zie [ntfy.md](ntfy.md)). Daarnaast zet de server zelf `vault.note.import` en
`vault.config.import` per pakje dat hij aanmaakt, en bij *Importeren…* in de webkluis (of een
import met een Bitwarden-app) `vault.import` met het aantal items en nieuwe mappen, plus
`vault.item.create` voor elk item met bijlagen.

## Exporteren (CSV)

Knop **Exporteren (CSV)** op de pagina *Audit*: dezelfde filters als de lijst (keten, actie-prefix,
resultaat), nieuwste eerst, hoogstens 100.000 regels. Kolommen: id, tijd, organisatie, actor,
actie, resultaat, doel, IP, user-agent, request-id, details (JSON) en hash. Excel opent het bestand
meteen correct (UTF-8 met BOM). Cellen die met `=`, `+`, `-` of `@` beginnen, krijgen een `'`
ervoor, zodat een spreadsheet ze nooit als formule uitvoert.

Rechten zoals bij zoeken: instantiebeheerders zien alles, organisatiebeheerders enkel hun
organisaties. Elke export staat zelf ook in de auditlog (`audit.export`, met het aantal regels).

API (sessie of browser): `GET /api/v1/audit/export.csv?action=auth.&outcome=denied`.

## CSP-overtredingen

De webapp stuurt een strikte Content-Security-Policy mee: enkel scripts, stijlen en verbindingen van
VaultX zelf. Blokkeert de browser toch iets, dan meldt hij dat aan VaultX (`report-uri` en
`report-to` in de CSP, `POST /api/v1/csp-report`, zonder login). In de auditlog staat dat als
**`security.csp_violation`** (resultaat *denied*), met:

- de directive (bv. `script-src-elem`),
- de geblokkeerde bron: enkel schema en host (`https://ergens.example`) of `inline`/`eval`/`data:`,
- het pad van de pagina, zonder query of `#`-deel (daar kan een token of Send-sleutel in staan).

Iedereen kan zo'n melding sturen. Daarom komt dezelfde melding hoogstens één keer per uur in de
audit, en per VaultX-proces hoogstens 30 meldingen per uur; de rest wordt niet bewaard. Grotere
meldingen dan 64 KiB weigert VaultX.

Wat betekent een melding?

- **Na een update, bij iedereen**: waarschijnlijk een fout in VaultX (een script of stijl die de CSP
  niet toelaat). Meld het, met de directive en de pagina.
- **Een vreemde host als bron**: een browserextensie die in pagina's schrijft, of een poging om een
  script in te voegen. Kijk naar IP en user-agent van de regel.

Zoeken: actie-prefix `security.` op de pagina *Audit*.

Of de CSP en `Reporting-Endpoints` de browser echt bereiken (en NPM er geen tweede CSP bij zet), zegt
`doctor` met de controle `proxy` ([bewaking.md](bewaking.md#na-een-update-doctor)).

## Elke dag nagerekend

Een regel wijzigen of wissen kan enkel buiten VaultX om, met toegang tot de database en de trigger
uitgeschakeld. Om dat ook te zien als niemand op **Keten controleren** klikt, rekent VaultX elke dag
elke keten na (backlog 198):

- Elke node kijkt elk uur, de eerste keer 10 minuten na de start, of de laatste controle ouder is dan
  24 uur. Er rekent er maar één tegelijk; de rest slaat over.
- De controle leest alles in één momentopname, dus nieuwe regels of een opruiming tijdens het narekenen
  geven geen vals alarm. Lijkt een keten gebroken, dan rekent VaultX ze nog eens na met het slot van die
  keten voor hij iets meldt.
- `doctor` en *Systeemstatus* tonen het resultaat als de controle `audit`. Ze geven **LET OP** als een
  keten gebroken is (met het eerste regelnummer en waarom), of als de laatste controle ouder is dan 48 uur.
  Ze geven nooit een FOUT: een gebroken keten is bewijs, geen reden om een node uit de VIP te halen.
- Met de plugin *ntfy* volgt één melding *Auditlog: keten gebroken* (prioriteit 4), en *Opgelost* zodra
  de keten weer klopt. De melding noemt geen organisatie.

Nu narekenen (bv. na het terugzetten van een dump):

```bash
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
/opt/vaultx/venv/bin/python -m app.cli audit-check
```

Een gebroken keten: volg [runbook-server-overgenomen.md](runbook-server-overgenomen.md). Bewaar eerst een
dump en een export van de auditlog, en zoek dan uit sinds wanneer.

## Bewaartermijn

Standaard bewaart VaultX alles. Met een bewaartermijn ruimt hij elke nacht oudere regels op:

```bash
# /etc/vaultx/vaultx.env (in ClusterForge: extra omgevingsvariabele)
VAULTX_AUDIT_RETENTION_DAYS=365
```

- Minstens **90 dagen**: VaultX start niet met een kortere termijn, en de databasetrigger weigert
  jongere regels hoe dan ook te verwijderen. Wijzigen blijft altijd verboden.
- Per keten controleert VaultX eerst het stuk dat weg mag. Is de keten daar gebroken, dan
  verwijdert hij **niets** (opruimen mag het bewijs van een wijziging niet wissen) en schrijft
  hij `audit.prune` met resultaat *failure*.
- Van de laatst verwijderde regel bewaart hij de hash als **checkpoint**. **Keten controleren**
  begint daar, dus elke wijziging in wat overblijft, blijft zichtbaar.
- Elke opruiming staat in de instantieketen (`audit.prune`, met keten en aantal).

Wil je oude regels bewaren voor ze weg zijn, exporteer ze dan eerst als CSV.

Met de hand (bv. eenmalig, of om te zien wat er weg zou gaan):

```bash
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
/opt/vaultx/venv/bin/python -m app.cli audit-prune --days 365 --dry-run   # enkel tellen
/opt/vaultx/venv/bin/python -m app.cli audit-prune --days 365
```

`GET /api/v1/audit/retention` (instantiebeheerders) geeft de termijn en per keten het checkpoint.
