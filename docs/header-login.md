# Inloggen via een header

Sommige apps aanvaarden de gebruiker in een header als ze achter een vertrouwde
proxy staan: `Remote-User` (veel apps), `X-WEBAUTH-USER` (Grafana),
`X-Forwarded-User`, ... Staat Authentik voor de app (forward auth, door VaultX
gezet), dan kent nginx in NPM de gebruiker al. VaultX kan die als header
doorgeven: je bent dan meteen in de app aangemeld, zonder tweede login.

Dit is enkel NPM-config, geen connector naar de app.

## Aanzetten

**Catalogus → app → Proxy hosts → Inloggen via header.** Kies de header die
de app verwacht en de waarde: gebruikersnaam, e-mail, naam of uid uit
Authentik. **Voorbeeld** toont wat er in NPM verandert; **Toepassen** voert het
uit via NPM beheren, met journaal, controle achteraf en automatisch terugzetten.

De kaart staat enkel bij hosts die VaultX met Authentik beschermde. Zonder
Authentik ervoor kan iedereen de header zelf meesturen.

## Wat VaultX in NPM zet

In elke custom location met de Authentik-bescherming van VaultX:

```nginx
# >>> vaultx:header-login (Remote-User = gebruikersnaam uit Authentik)
proxy_set_header Remote-User $authentik_username;
# <<< vaultx:header-login
```

In *Advanced* van de host, voor alle locations:

```nginx
# >>> vaultx:header-login (Remote-User van buitenaf geweigerd)
if ($http_remote_user) {
    return 400;
}
# <<< vaultx:header-login
```

`proxy_set_header` overschrijft een meegestuurde header al, maar enkel in die
locations. De weigering op serverniveau geldt ook voor een location zonder
Authentik, bv. een eigen `location /api` in Advanced. Zo kan niemand zich als
een andere gebruiker voordoen door de header zelf mee te sturen.

## Uitzetten

**Uitzetten** haalt de doorgifte weg, maar laat de weigering staan: zolang de
app de header vertrouwt, moet hij van buitenaf geweigerd blijven. Zet je de
header-login in de app zelf ook uit, dan kan je de weigering weghalen via
**NPM beheren** (het blok `vaultx:header-login` mag je daar aanpassen).

Haal je de Authentik-bescherming weg (of draai je een SSO-migratie terug), dan
gaat de doorgifte mee weg. De weigering blijft.

## Let op

- De app moet enkel via NPM bereikbaar zijn. Luistert hij ook rechtstreeks op
  het LAN, dan kan wie hem daar bereikt de header zelf zetten. Zet in de app NPM
  als vertrouwde proxy (bv. Grafana `[auth.proxy] whitelist`), of laat de app
  enkel op een intern netwerk luisteren.
- Een header met een liggend streepje (`_`) laat nginx standaard vallen; VaultX
  aanvaardt enkel letters, cijfers en streepjes.
- Headers die nginx, NPM of Authentik zelf zetten (`Host`, `Authorization`,
  `X-authentik-*`, ...) kan je niet kiezen.
