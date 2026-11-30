# Config-back-up van NPM en Authentik

Elke nacht schrijft VaultX de config van NPM en Authentik weg als JSON. Gaat NPM kapot, of
verandert je netwerk (zoals de VLAN-wissel van 19 oktober), dan zie je zo hoe elke proxy host,
provider en applicatie stond.

## Wat erin staat

| Bron | Wat |
|---|---|
| Elke actieve NPM-koppeling | proxy hosts (met forward-adres, locations en Advanced-config), redirection hosts, 404-hosts, streams, access lists, certificaten (naam, domeinen, vervaldatum) |
| Authentik (als `VAULTX_AUTHENTIK_API_TOKEN` ingesteld is) | applicaties, OAuth2-, proxy- en LDAP-providers, outposts, groepen (zonder ledenlijst), bindings |

**Nooit erin:** private keys van certificaten, client secrets, wachtwoorden (ook die van access
lists), tokens en DNS-credentials. VaultX laat elk veld met zo'n naam weg, op elke diepte. Wie iets
terugzet, vult die opnieuw in.

## Waar en wanneer

- Elke dag vanaf `VAULTX_CONFIG_EXPORT_HOUR` (standaard 3 uur, tijd van de server), dus voor de
  nachtelijke databasedump. Met meerdere nodes maakt maar één node de export.
- De export staat in de database (tabel `config_exports`), dus de databasedump neemt hem mee.
  VaultX bewaart de laatste `VAULTX_CONFIG_EXPORT_KEEP` (standaard 30).
- Lukt een nachtelijke export niet (helemaal), dan toont het dashboard een waarschuwing.
- Uitzetten: `VAULTX_CONFIG_EXPORT_ENABLED=false`.

## Bekijken en downloaden

*Config-back-up* in het menu (enkel voor instantiebeheerders): de lijst met per export wat erin
zit, de knop **Nu exporteren**, en per export **Downloaden** (een JSON-bestand). Maken en
downloaden staan in de auditlog (`config_export.*`).

Op de server, bv. vlak voor een netwerkwijziging:

```bash
set -a; . /etc/vaultx/vaultx.env; set +a
cd /opt/vaultx/backend
/opt/vaultx/venv/bin/python -m app.cli export-config --out /root/config-voor-wissel.json
```

Het bestand krijgt rechten 600.

## Terugzetten

VaultX zet een export niet zelf terug. Gebruik hem als referentie:

- Een proxy host opnieuw maken: neem `domain_names`, `forward_host`, `forward_port`,
  `forward_scheme`, de vinkjes en `advanced_config` over in NPM (of via *NPM beheren* in VaultX).
- Een Authentik-provider: neem de redirect-URI's, flows en de applicatie met haar bindings over.
  Client secret en certificaten vul je opnieuw in.
- Na een netwerkwissel: zoek in de JSON op het oude subnet (bv. `192.168.0.`) om te zien welke
  hosts je moet aanpassen.
