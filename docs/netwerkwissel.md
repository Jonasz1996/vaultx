# Netwerkwissel: NPM naar een nieuw subnet

Verhuizen je apps naar een ander subnet (zoals de VLAN-wissel van 19 oktober, `192.168.0.x` naar
`192.168.10.x`), dan wijzen de proxy hosts in NPM nog naar de oude adressen. De
netwerkwissel-assistent zet ze in één keer goed.

## Zo werkt het

1. Maak eerst een config-back-up (*Config-back-up* > **Nu exporteren**, zie
   [config-export.md](config-export.md)). Dan heb je de oude adressen nog.
2. NPM > de koppeling > kaart **Netwerkwissel**. Vul het oude en het nieuwe subnet in (even groot,
   bv. `192.168.0.0/24` en `192.168.10.0/24`) en klik **Voorbeeld**. Er verandert nog niets.
3. Het voorbeeld toont per proxy host, location, stream of redirect het oude en het nieuwe adres.
   De host-bits blijven: `192.168.0.12` wordt `192.168.10.12`. Vink uit wat niet mee moet.
4. **Uitvoeren**: VaultX past één object tegelijk aan via *NPM beheren*, met journaal, controle
   achteraf en automatisch terugzetten. Bij de eerste wijziging die niet lukt, stopt het. De rest
   blijft dan staan.

Draaien de apps nog niet op hun nieuwe adres, zet dan *Na elke wijziging controleren* uit.
Anders zet VaultX elke wijziging terug, omdat de app (nog) niet antwoordt.

Alleen forward-adressen die een IP-adres zijn, past de assistent aan. Hostnamen (`kuma`,
`pve.lan`) laat hij staan; die los je op in DNS.

## Wat je zelf doet

Het voorbeeld toont onder **Niet automatisch** wat VaultX vindt maar niet zelf aanpast:

- een IP in de Advanced-config van een host of location: pas het aan via *NPM beheren*;
- de Authentik-outpost in het blok dat VaultX beheert: zet de outpost-URL op de NPM-koppeling
  goed en bescherm de host opnieuw;
- de koppeling zelf (adres van de NPM-API, controleadres, outpost-URL);
- in Authentik: de `authentik_host` van een outpost en de interne host van een proxy-provider.

Alles staat in het NPM-journaal van de koppeling, en het geheel in de auditlog
(`npm.network_change`).
