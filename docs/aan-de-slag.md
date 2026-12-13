# Aan de slag met je kluis

Voor wie net een account op VaultX heeft. Bovenaan *Mijn kluis* staat dezelfde checklist
(**Aan de slag**); hij verdwijnt zodra alles klaar is, of met **Verbergen** (enkel in die browser).

## 1. Kluis activeren

*Mijn kluis* > kies een **master password** > **Kluis activeren**.

- Je browser leidt daar je sleutels uit af. VaultX ziet het wachtwoord nooit en kan het dus niet
  herstellen: schrijf het op en bewaar het veilig (of maak straks een noodkit, stap 5).
- Een lange zin werkt goed. VaultX legt geen regels op.

## 2. Een Bitwarden-app of -extensie koppelen

VaultX werkt met de officiële Bitwarden-apps, -extensies en -CLI.

1. Installeer de extensie (Edge, Chrome, Firefox) of de app.
2. Kies bij het aanmelden **Zelf gehost** en vul de server-URL in die op
   *Apps, apparaten en beveiliging* staat (bv. `https://vaultx.example.com`).
3. Log in met je e-mailadres en master password.

Het apparaat verschijnt in de lijst op dat tabblad; je kan het daar ook afmelden. Een nieuw
apparaat zie je ook als beveiligingsmelding bovenaan *Mijn kluis*. Zie [bitwarden.md](bitwarden.md).

## 3. Tweestapsverificatie aanzetten

*Apps, apparaten en beveiliging* > **Tweestapsverificatie**: een authenticator-app (TOTP) en/of een
beveiligingssleutel of passkey (enkel op de domeinnaam, niet op het IP-adres). Bewaar de
herstelcode die je krijgt. Daarna vragen de apps en de webkluis bij een nieuwe aanmelding ook de
tweede stap. Welke passkey waarvoor dient: [passkeys.md](passkeys.md).

## 4. Noodtoegang instellen

*Items* > **Noodtoegang…** > een vertrouwd persoon met een eigen kluis op deze VaultX, een
wachttijd en wat die mag (bekijken, of ook overnemen). Vraagt die persoon toegang, dan krijg je een
melding en kan je weigeren tot de wachttijd voorbij is. Zie
[bitwarden.md](bitwarden.md#noodtoegang).

## 5. Noodkit (aanbevolen)

*Items* > **Noodkit…**: een versleutelde export voor een USB-stick plus een blad om af te drukken.
Daarmee raak je niet alles kwijt als de server ooit weg is.

## Daarna

- Bestaande wachtwoorden importeren: in de Bitwarden-webkluis of -CLI (`bw import`), of een
  Vaultwarden-export; zie [bitwarden.md](bitwarden.md#importeren).
- *Items* > **Gezondheid** toont zwakke, dubbele en gelekte wachtwoorden; gelekte controleert de
  webkluis vanzelf één keer per dag (melding via ntfy bij een nieuw lek).
- **Sends** om een wachtwoord of bestand met iemand zonder VaultX te delen.
- Op een server die VaultX Invuller gebruikt: [invuller.md](invuller.md).
