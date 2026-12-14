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
  Kwam er toch een in de kluis (via een Bitwarden-app of een import), dan vraagt de agent de
  wachtzin (zie hieronder).
- **PuTTY-sleutels (`.ppk`).** Zet ze eerst om met PuTTYgen: *Conversions* > *Export OpenSSH key*.
  Een `.ppk` die via een andere app in de kluis kwam, zet de agent zelf om.
- **FIDO-sleutels (`sk-ssh-ed25519@openssh.com`).** Die blijven op je beveiligingssleutel.

## Koppelen aan een login

Bij **Hoort bij** kies je de login(s) van de server(s) waar de sleutel op staat, bv. *Proxmox root*.
Bij die login staat de sleutel dan onder **SSH-sleutels**, en omgekeerd; een klik opent het andere
item. Zet bij de login een website `ssh://gebruiker@host` (of `ssh://host:2222`) om te tonen waar
de sleutel gebruikt wordt; zonder gebruiker geldt de gebruikersnaam van de login.

De koppeling is een eigen veld `vx:login` met de id van de login, zodat de Bitwarden-apps ze gewoon
meenemen (ze tonen het als eigen veld). Een sleutel kan bij meerdere logins horen.

## De agent: vaultx-ssh-agent

`vaultx-ssh-agent` is een SSH-agent met de sleutels uit je kluis. ssh, git, scp en rsync vragen er
een handtekening aan, zoals aan `ssh-agent`, maar de private sleutels komen nooit op schijf: de agent
logt in zoals een Bitwarden-app, ontsleutelt op je toestel en houdt de sleutels enkel in het
geheugen. Het is één bestand voor Node.js 20 of nieuwer, zonder installatie.

1. Download `vaultx-ssh-agent.mjs`: *Mijn kluis* > *Apps, apparaten en beveiliging* > **SSH-agent**
   (staat op `/ssh/vaultx-ssh-agent.mjs`), of bouw het: `cd obsidian-plugin && npm ci && npm run build`.
2. `node vaultx-ssh-agent.mjs start --server https://vaultx.example.com --email <jij>`. Het vraagt
   je master password (en de code van je authenticator-app; daarna onthoudt VaultX het toestel 30
   dagen) en toont de sleutels:

   ```
   vaultx-ssh-agent 0.2.0: 2 sleutels uit je kluis, enkel in het geheugen.
     Proxmox sleutel  ssh-ed25519          SHA256:exTD…  root@192.168.1.5
     NAS sleutel      ecdsa-sha2-nistp384  SHA256:C5Jb…
   Agent: /run/user/1000/vaultx-ssh-agent.sock
     export SSH_AUTH_SOCK=/run/user/1000/vaultx-ssh-agent.sock
   SSH-config: /home/jij/.config/vaultx-ssh/ssh_config (1 host)
     zet bovenaan ~/.ssh/config: Include "/home/jij/.config/vaultx-ssh/ssh_config"
   Vergrendelt na 8 uur zonder handtekening. Stoppen: Ctrl+C.
   ```

3. Laat het venster open (of gebruik `tmux`). Daarna volstaat `node vaultx-ssh-agent.mjs start`:
   server en e-mailadres onthoudt het.

**Nakijken en bijwerken.** Bij de download staan de versie en de **SHA-256** (uit
`/ssh/versie.json`); vergelijk met `sha256sum vaultx-ssh-agent.mjs` (macOS `shasum -a 256`, Windows
`Get-FileHash`). Heeft je VaultX een nieuwere agent, dan meldt hij dat bij het starten en daarna
elke dag, met de download en de sha256. `node vaultx-ssh-agent.mjs --version` toont de versie en of
je VaultX (de onthouden server, of `--server`) een nieuwere heeft; zonder antwoord binnen 5 s gaat
alles gewoon door.

Elke handtekening komt als regel in het venster, bv. `Ondertekend met "Proxmox sleutel": SSH-login
als root` of `…: git-handtekening`. Een item dat de agent niet kan gebruiken, staat bij
*Overgeslagen*, met de reden.

**Sleutels met een wachtzin.** Heeft een sleutel in de kluis een wachtzin, dan vraagt de agent die
bij het starten in de terminal: `Wachtzin voor "<item>":`, zonder dat je typt zichtbaar wordt. Na een
foute wachtzin vraagt hij opnieuw (drie keer); Enter slaat de sleutel over. De wachtzin blijft enkel
in het geheugen en gaat nooit naar VaultX; de geopende sleutel onthoudt de agent tot hij stopt, ook
als de kluis intussen verandert. Zonder terminal (systemd, `nohup`) vraagt hij niets, en een sleutel
met wachtzin die pas later binnenkomt evenmin (een vraag zou het ophalen blokkeren): die staan bij
*Overgeslagen* met wat je moet doen. Hij leest OpenSSH (`ssh-keygen -N`, ook met `-Z aes256-cbc`
of `-Z aes256-gcm@openssh.com`) en PEM (PKCS#8, `ssh-keygen -m PEM`). Voor `chacha20-poly1305`
geeft hij een fout: haal de wachtzin eraf zoals hierboven.

**PuTTY-sleutels (`.ppk`, versie 2 en 3).** De agent zet ze zelf om, enkel in het geheugen: zonder
wachtzin meteen, met een wachtzin na de vraag hierboven. Een beschadigde `.ppk` (de Private-MAC
klopt niet) of versie 1 staat bij *Overgeslagen*; zet die om met PuTTYgen.

**De ssh_config.** Elke login met een website `ssh://gebruiker@host:poort` en een gekoppelde sleutel
wordt een `Host`-blok met de naam van de login: `ssh proxmox-root` (of `ssh 192.168.1.5`) kiest dan
zelf gebruiker, poort en sleutel, en vraagt die aan de agent (`IdentityAgent`), ook zonder
`SSH_AUTH_SOCK`. `IdentitiesOnly yes` zorgt dat ssh enkel die sleutel aanbiedt, zodat een server met
`MaxAuthTries` niet weigert omdat de agent veel sleutels heeft. Op schijf (in `~/.config/vaultx-ssh/`,
enkel voor jou leesbaar) staan enkel publieke sleutels (`keys/<item-id>.pub`), de ssh_config en
`agent.json` met server, e-mailadres, apparaat-id en het onthoud-token van de tweede stap. Wil je
geen ssh_config: `--no-ssh-config`.

**Wijzigingen** in je kluis (een nieuwe sleutel, een andere login) komen elke 5 minuten binnen
(`--interval`). Loopt de agent in de achtergrond, dan haalt `kill -HUP <pid>` meteen op; in een
terminal stopt hij wanneer je het venster sluit. Is VaultX even niet bereikbaar, dan werkt de agent
verder met de sleutels in het geheugen.

**Stoppen en vergrendelen.** Ctrl+C wist de sleutels. Na 8 uur zonder handtekening vergrendelt de
agent zichzelf (`--lock-after <uren>`, `0` = nooit). Ook bij *SSH-kluis* uit in de plugins, of als
je het toestel afmeldt in *Mijn kluis* > *Apparaten* (daar staat het als `vaultx-ssh-agent
(<hostnaam>)`), stopt de agent. Sleutels toevoegen of wissen via `ssh-add` kan niet: ze komen enkel
uit de kluis. `node vaultx-ssh-agent.mjs logout` vergeet alles op dit toestel.

**git ondertekenen met SSH.** `git config --global gpg.format ssh` en
`git config --global user.signingkey ~/.config/vaultx-ssh/keys/<item-id>.pub`: git laat `ssh-keygen`
de handtekening aan de agent vragen.

**Windows.** De agent luistert op `\\.\pipe\openssh-ssh-agent`, waar ssh en git van OpenSSH voor
Windows standaard kijken. Zet eerst de dienst *OpenSSH Authentication Agent* uit (PowerShell als
beheerder: `Stop-Service ssh-agent; Set-Service ssh-agent -StartupType Disabled`), of kies een eigen
pipe met `--socket \\.\pipe\vaultx-ssh-agent` en zet `$env:SSH_AUTH_SOCK` daarop. Git for Windows
gebruikt een eigen ssh; laat het die van Windows nemen met
`git config --global core.sshCommand C:/Windows/System32/OpenSSH/ssh.exe`.

Alle opties: `node vaultx-ssh-agent.mjs --help`. De code staat in `obsidian-plugin/src/sshcli.ts`
(commando), `sshagent.ts` (agentprotocol), `sshvault.ts` (sleutels uit de kluis), `sshdecrypt.ts`
(wachtzinnen en `.ppk`) en `sshconfig.ts`;
`frontend/vite.config.ts` bouwt het mee met de webinterface.

## Plugin uit

*Instellingen* > *Plugins* > *SSH-kluis* uit: SSH-items blijven bestaan en zichtbaar zoals in
Bitwarden, maar de webkluis maakt geen nieuwe sleutels en de koppeling staat weer gewoon bij de
eigen velden. Een lopende `vaultx-ssh-agent` stopt bij de volgende controle en wist zijn sleutels;
een nieuwe start niet. Er wordt niets gewist in de kluis.
