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

## Iemand uitnodigen (plugin `uitnodigen`)

Iemand die nog geen Authentik-account heeft, nodig je uit vanaf de pagina van het team (of van de
organisatie), kaart **Iemand uitnodigen** (enkel voor beheerders van de organisatie). Vul
eventueel het e-mailadres en de naam in (die staan dan al ingevuld; de persoon kan ze nog aanpassen),
kies hoe lang de uitnodiging geldt (1, 3, 7, 14 of 30 dagen) en klik **Uitnodiging maken**.

- VaultX toont de link **één keer** om te kopiëren en door te geven (mail, Signal, ...). Hij komt nooit
  in de database, de auditlog, een log of een melding van VaultX. Kwijt? Trek de uitnodiging in en maak
  een nieuwe.
- Wie de link opent, maakt in Authentik zelf een account (gebruikersnaam, naam, e-mail en twee keer het
  wachtwoord, zonder regels voor de sterkte) en is meteen aangemeld in Authentik. Het account zit in de
  groep van het team (`vaultx:<org>/<team>`, of `vaultx:<org>` voor de organisatie); bij de eerste
  aanmelding in VaultX volgt het lidmaatschap daaruit, zoals altijd. Open de link in een venster waar
  je niet in Authentik aangemeld bent: de flow is enkel voor wie nog niet aangemeld is.
- De link werkt **één keer**: Authentik verwijdert de uitnodiging zodra iemand ze gebruikt. Onder
  *Open uitnodigingen* staan de uitnodigingen die nog niet gebruikt werden, met tot wanneer ze gelden en
  wie ze maakte; **Intrekken** werkt meteen. Een verlopen uitnodiging werkt niet meer en verdwijnt
  vanzelf (Authentik ruimt ze op).
- De groep moet al bestaan: maak ze eerst met de kaart *Groep in Authentik* hierboven.

Eén keer klaarzetten in Authentik (als beheerder):

1. Download op de kaart de **blueprint** (`vaultx-uitnodiging.yaml`, met het formulier in jouw taal; ook
   in de repo als [`deploy/authentik/vaultx-uitnodiging.yaml`](../deploy/authentik/vaultx-uitnodiging.yaml),
   in het Engels) en importeer hem in Authentik: `/if/admin/#/blueprints/instances` > **Import** > *File
   upload*. Dat maakt de flow `vaultx-uitnodiging`: de uitnodiging nakijken, het formulier, het account
   aanmaken en aanmelden. Een expressiebeleid op de stap die het account aanmaakt, zet de nieuwe
   gebruiker in de groepen van de uitnodiging (het veld `vaultx_groups` in de vaste gegevens). Zo'n
   beleid is code in Authentik: daarom importeer jij de flow, en kan het token van VaultX zelf geen
   flow, stap of beleid maken.
2. Zet de rol **VaultX uitnodigen** bij de groep `vaultx-serviceaccount` (zie
   [toegang.md](toegang.md#rechten-van-vaultx-in-authentik)): uitnodigingen lezen, maken en intrekken.
3. Zet de plugin aan: *Instellingen > Plugins* > *Uitnodigen via Authentik*. Hij staat standaard uit,
   want hij laat mensen zelf een account maken.

De kaart zegt wat er nog ontbreekt (de flow, de groep of een recht). Maken en intrekken staan in de
auditlog (`authentik_invite.create` met de groep, het aantal dagen en het e-mailadres als je dat invulde;
`authentik_invite.revoke`), en met ntfy aan krijg je bij elke nieuwe uitnodiging een melding (zonder de
link). Wil je de flow aanpassen (bv. een extra veld of een eigen tekst), doe dat in Authentik zelf;
opnieuw importeren zet hem terug zoals VaultX hem levert. Op de server toont
`python -m app.cli authentik-invite-blueprint --lang nl` dezelfde blueprint.
