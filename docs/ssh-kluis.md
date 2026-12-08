# SSH-kluis (plugin `ssh-kluis`)

SSH-sleutels horen in de kluis, niet los in `~/.ssh`. De Bitwarden-apps bewaren ze al als item van
het soort **SSH-sleutel**; met de plugin *SSH-kluis* maak, lees en koppel je ze ook in de webkluis van
VaultX. Zoals elk kluisitem wordt een SSH-sleutel in je browser versleuteld: VaultX ziet enkel
versleutelde tekst.

## Een nieuwe sleutel maken

*Mijn kluis* > **+ Nieuw** > **SSH-sleutel**, geef een naam en klik **Sleutel maken**:

- **Ed25519** (aanbevolen): kort, snel en wat ssh-keygen vandaag standaard maakt.
- **RSA 4096**: voor oudere toestellen die geen Ed25519 kennen (oude switches, NAS'en).

De browser maakt de sleutel met WebCrypto, in het formaat van `ssh-keygen` (OpenSSH, zonder
wachtzin: de kluis versleutelt hem al). De publieke sleutel krijgt de naam van het item als
commentaar, bv. `ssh-ed25519 AAAA… Proxmox sleutel`. Die regel zet je op de server in
`~/.ssh/authorized_keys`; de knop *Kopiëren* bij **Publieke sleutel** doet het klembordwerk.

## Een bestaande sleutel bewaren

Plak de private sleutel bij **Private sleutel**. VaultX leest:

| Formaat | Herkenbaar aan |
|---|---|
| OpenSSH (ssh-keygen, Bitwarden) | `-----BEGIN OPENSSH PRIVATE KEY-----` |
| PKCS#8 | `-----BEGIN PRIVATE KEY-----` |
| PKCS#1 (oude RSA-sleutels, `ssh-keygen -m PEM`) | `-----BEGIN RSA PRIVATE KEY-----` |
| SEC1 (oude ECDSA-sleutels) | `-----BEGIN EC PRIVATE KEY-----` |

Soorten: Ed25519, RSA en ECDSA (P-256, P-384, P-521). De **publieke sleutel** en de
**vingerafdruk** (`SHA256:…`, dezelfde als `ssh-keygen -l` toont) vult VaultX zelf in; ze staan dan
vast, zodat ze altijd bij de private sleutel passen.

Niet:

- **Een sleutel met wachtzin.** De kluis versleutelt al; haal de wachtzin eraf op een kopie en plak
  die: `cp ~/.ssh/id_ed25519 /tmp/k && ssh-keygen -p -N "" -f /tmp/k`, en wis `/tmp/k` daarna.
- **PuTTY-sleutels (`.ppk`).** Zet ze eerst om met PuTTYgen: *Conversions* > *Export OpenSSH key*.
- **FIDO-sleutels (`sk-ssh-ed25519@openssh.com`).** Die blijven op je beveiligingssleutel.

## Koppelen aan een login

Bij **Hoort bij** kies je de login(s) van de server(s) waar de sleutel op staat, bv. *Proxmox root*.
Bij die login staat de sleutel dan onder **SSH-sleutels**, en omgekeerd; een klik opent het andere
item. Zet bij de login een website `ssh://gebruiker@host` (of `ssh://host:2222`) om te tonen waar
de sleutel gebruikt wordt; zonder gebruiker geldt de gebruikersnaam van de login.

De koppeling is een eigen veld `vx:login` met de id van de login, zodat de Bitwarden-apps ze gewoon
meenemen (ze tonen het als eigen veld). Een sleutel kan bij meerdere logins horen.

## Plugin uit

*Instellingen* > *Plugins* > *SSH-kluis* uit: SSH-items blijven bestaan en zichtbaar zoals in
Bitwarden, maar de webkluis maakt geen nieuwe sleutels en de koppeling staat weer gewoon bij de
eigen velden. Er wordt niets gewist.
