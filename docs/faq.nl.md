# Veelgestelde vragen

**Heb ik Authentik nodig?**
Nee. Authentik is een toevoeging: lokaal inloggen (e-mail, master password, tweede factor) werkt
altijd, ook als Authentik plat ligt.

**Welke apps werken?**
De officiële Bitwarden-browserextensies, desktop- en gsm-apps en de Bitwarden CLI. Wijs ze naar je
VaultX-adres (*self-hosted*).

**Kan de server mijn wachtwoorden lezen?**
Nee. Kluisitems worden in de app versleuteld en ontsleuteld met een sleutel uit je master password.
Zie `docs/wat-ziet-de-server.md` voor wat de server precies bewaart.

**Wat kan ik met passkeys en beveiligingssleutels?**
Vier dingen, elk apart ingesteld: een tweede stap na je VaultX-wachtwoord, een tweede stap voor je
kluis (webkluis en Bitwarden-extensie), de webkluis ontgrendelen zonder master password (plugin
`kluis-passkey`, standaard uit), en passkeys voor andere websites die de Bitwarden-apps in je kluis
bewaren. Ze werken op de domeinnaam over HTTPS, niet op een IP-adres. Zie `docs/passkeys.md`.

**Belt VaultX naar huis?**
Geen telemetrie. Zie [Privacy](privacy.md).

**Ik ben mijn master password kwijt.**
Zonder kan niemand je kluis ontsleutelen, ook de beheerder niet. Noodtoegang (een vertrouwd
contact) en de noodkit helpen je daarop voorbereiden.

**Hoe voeg ik een taal toe?**
Eén bestand `frontend/src/i18n/locales/<code>.json` toevoegen (kopie van `en.json`). Zie
`CONTRIBUTING.md`.

**Is dit Bitwarden?**
Nee, een onafhankelijke, compatibele server. Bitwarden is een merk van Bitwarden Inc.

**Welke licentie?**
De GNU Affero General Public License v3.0 (AGPL-3.0-only). Je mag VaultX vrij zelf hosten,
aanpassen en delen; bied je een aangepaste versie aan als netwerkdienst, deel dan ook de broncode.
