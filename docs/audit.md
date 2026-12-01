# Auditlog: doorzoeken, exporteren en bewaartermijn

Elke login, wijziging en weigering staat in de **auditlog** (pagina *Audit*). De log is
append-only: elke regel bevat de SHA-256-hash van de vorige regel in dezelfde keten (één keten per
organisatie en één voor de instantie). Een databasetrigger verbiedt wijzigen en wissen; **Keten
controleren** rekent de hele keten na en toont de eerste regel die niet klopt.

## Exporteren (CSV)

Knop **Exporteren (CSV)** op de pagina *Audit*: dezelfde filters als de lijst (keten, actie-prefix,
resultaat), nieuwste eerst, hoogstens 100.000 regels. Kolommen: id, tijd, organisatie, actor,
actie, resultaat, doel, IP, user-agent, request-id, details (JSON) en hash. Excel opent het bestand
meteen correct (UTF-8 met BOM). Cellen die met `=`, `+`, `-` of `@` beginnen, krijgen een `'`
ervoor, zodat een spreadsheet ze nooit als formule uitvoert.

Rechten zoals bij zoeken: instantiebeheerders zien alles, organisatiebeheerders enkel hun
organisaties. Elke export staat zelf ook in de auditlog (`audit.export`, met het aantal regels).

API (sessie of browser): `GET /api/v1/audit/export.csv?action=auth.&outcome=denied`.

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
