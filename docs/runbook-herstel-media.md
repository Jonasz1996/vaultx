# Runbook: VaultX volledig herstellen vanuit media

Voor als VaultX weg is (cluster kapot, database verloren, nodes opnieuw opgebouwd) en de
snapshot op **media** je laatste kopie is. Volg de stappen in volgorde. Tot en met stap 1 heb je
VaultX niet nodig.

Wat je nodig hebt:

- de **wachtzin van de snapshot** (staat in je noodkit of op papier, niet enkel in VaultX);
- je **master password** (e-mailadres + master password openen de kluis na het terugzetten);
- toegang tot ClusterForge en media.

Heb je een recente pg_dump van de nodes (`/var/backups/vaultx` op node 157)? Die is vollediger
(ook Sends, apparaten, audit, NPM- en Authentik-instellingen): zie [backup.md](backup.md). Dit
runbook is voor als die er niet meer is.

## 1. Eerst lezen: de viewer op media

Open de viewer op media, laad de nieuwste snapshot en ontgrendel met wachtzin + master password.
Zo heb je meteen je wachtwoorden (bv. Proxmox, ClusterForge, OPNsense) om de rest te doen. De
viewer werkt in je browser; VaultX hoeft daarvoor niet te draaien. Noteer uit de kop van de
snapshot (bovenaan in de viewer): **datum**, **VaultX-versie** en **schema** (bv. `0045`).

## 2. Een lege VaultX met hetzelfde schema neerzetten

Terugzetten lukt enkel als de nieuwe VaultX **hetzelfde databaseschema** heeft als de snapshot.

1. Zoek de commit van dat schema: in [CHANGELOG.md](../CHANGELOG.md) staat bij elke PR met een
   migratie het schema (kolom *Migratie*). Neem de merge-commit van die PR, of een latere commit
   zonder nieuwe migratie. Met git:
   `git log --format=%h -1 -- backend/alembic/versions/*_<schema>_*.py` en dan de merge-commit
   daarna op `main`.
2. ClusterForge: cluster *vaultx* (opnieuw) aanmaken of herstellen met template *vaultx*, en bij
   **Versie van VaultX** die commit (niet `main`). Zie [clusterforge.md](clusterforge.md).
3. Zelfde `VAULTX_PUBLIC_URL` (`https://vaultx.jbogaert.be`) en, als je hem nog hebt, dezelfde
   `VAULTX_SECRET_KEY` (dan blijft de tweestapsverificatie van de kluizen werken, zie stap 5).
4. Op een node: `python -m app.cli doctor` moet `OK database` en `OK migraties` geven.

## 3. Beheerder en media instellen

1. Log in als beheerder: via Authentik (groep `vaultx-admins`) of, als Authentik ook plat ligt,
   met `python -m app.cli create-user --username jonas --email <e-mail> --admin` en daarna
   `python -m app.cli set-password jonas` en *Inloggen zonder Authentik*. Gebruik hetzelfde
   e-mailadres als voordien: terugzetten hergebruikt die gebruiker in plaats van een tweede te maken.
2. *Integraties* > **Sync met media**: URL van media, token, en **dezelfde wachtzin** als de
   snapshot. Maak in media zo nodig een nieuw token voor VaultX.
3. **Zet je kluis nog niet aan** in *Mijn kluis*: terugzetten kan enkel zolang er nog geen enkele
   kluis is.

## 4. Terugzetten

*Integraties* > *Snapshots op media* > **Terugzetten in deze VaultX…**

1. Kies de snapshot. VaultX toont de kop: datum, instantie, VaultX-versie, schema en aantallen.
   Staat er een waarschuwing over het schema, ga dan terug naar stap 2.
2. Typ `TERUGZETTEN` en klik *Terugzetten*. Je ziet hoeveel kluizen, items en notities terug zijn.

Zonder webinterface, op een node: `python -m app.cli media-restore` (nieuwste) of
`--id <id>`, of `--file <snapshot.vxsnap>` als media zelf ook weg is maar je het bestand hebt.

Controle: `python -m app.cli media-verify` geeft dezelfde aantallen als live.

## 5. Weer in gebruik nemen

- **Web vault**: *Mijn kluis* > ontgrendelen met je master password.
- **Tweestapsverificatie van de kluis**: werkt enkel met dezelfde `VAULTX_SECRET_KEY`. Anders:
  `python -m app.cli reset-vault-2fa <e-mail>` en opnieuw instellen. Beveiligingssleutels
  (WebAuthn) zijn mee teruggezet, maar werken enkel op `vaultx.jbogaert.be`.
- **Bitwarden-apps en -extensie**: aangemelde apparaten zitten niet in de snapshot. Overal
  afmelden en opnieuw aanmelden (server `https://vaultx.jbogaert.be`, e-mail, master password).
- **VaultX Invuller**: opnieuw koppelen (apparaatgebonden ontgrendelen opnieuw instellen).
- **Obsidian (VaultX Sync)**: in de plugin opnieuw ontgrendelen; je notities staan er al.
- **Sends**: zitten niet in de snapshot; maak ze opnieuw als je ze nog nodig hebt.
- **NPM en Authentik**: hun instellingen zitten niet in de snapshot. Koppel NPM opnieuw bij
  *Integraties* en zet het Authentik-API-token opnieuw; de config-back-up (*Config-back-up*) helpt
  als je die nog hebt.
- **API-sleutels** (dashboard, ClusterForge): opnieuw aanmaken op je accountpagina.
- **Sync met media**: zodra alles werkt, *Nu naar media sturen*, en `media-verify` (of de timer
  `vaultx-media-verify`) weer aanzetten.

## 6. Wat niet terugkomt

Sends, aangemelde apparaten en sessies, de audit, NPM- en Authentik-koppelingen en API-sleutels.
Alles in de kluis en in Notities (met versies en bijlagen), gedeelde kluizen en noodtoegang komt
wel terug.
