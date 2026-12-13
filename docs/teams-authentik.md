# Teams naar Authentik schrijven

VaultX las de Authentik-groepen altijd al: wie in `vaultx:<org>` of `vaultx:<org>/<team>` zit, wordt
bij het inloggen lid van die organisatie of dat team (zie [authentik.md](authentik.md)). Nu kan
VaultX die groepen ook **aanmaken en vullen**. Toegang tot een app geef je dan zo:

1. Bescherm de app (catalogus > *Beschermen met Authentik*, of de SSO-migratie) met toegang voor
   een team, bv. "team beheer".
2. Zet iemand in VaultX in dat team (team > *Teamleden*).
3. Op dezelfde teampagina, kaart **Groep in Authentik**: klik **Doorvoeren**.

## De kaart "Groep in Authentik"

Op de pagina van een team en van een organisatie (enkel voor beheerders van de organisatie):

- **Groep aanmaken** maakt `vaultx:<org>/<team>` aan, met `vaultx:<org>` als parent (die maakt
  VaultX mee aan als hij nog niet bestaat). Een app die aan de hele organisatie gebonden is, laat
  zo ook elk teamlid binnen.
- **Erbij in Authentik**: teamleden die nog niet in de groep zitten. **Doorvoeren** zet ze erin.
- **Enkel in Authentik in de groep**: mensen die je in Authentik zelf in de groep zette, maar die
  in VaultX niet in het team zitten (bv. omdat ze nog nooit in VaultX inlogden). VaultX laat ze
  staan, tenzij je ze aanvinkt.
- **Niet gekoppeld**: wie enkel met een VaultX-wachtwoord inlogt, of geen Authentik-account heeft.

## Hoe VaultX iemand in Authentik terugvindt

Via de OIDC-subject van zijn login in VaultX. Met de standaard subject-modus van de provider
("hashed user ID") is dat de `uid` van de gebruiker in Authentik. Bij een andere modus kijkt VaultX
naar de pk, de uuid of de gebruikersnaam. Op e-mail koppelt VaultX nooit: een e-mailadres is in
Authentik niet uniek.

Het Authentik-token van VaultX heeft hiervoor `authentik_core.view_user`, `view_group`,
`add_group`, `add_user_to_group` en `remove_user_from_group` nodig (het recht om een groep te
wijzigen volstaat niet om iemand erin te zetten). Ze zitten in de rol *VaultX* van de blueprint
([toegang.md](toegang.md#rechten-van-vaultx-in-authentik)).

Alles staat in de auditlog (`authentik_group.create`, `authentik_group.sync`).
