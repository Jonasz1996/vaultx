# VaultX beheren met ClusterForge

Eén plaats voor het dagelijkse beheer van VaultX als ClusterForge-cluster: updaten, terugdraaien,
een back-up controleren en terugzetten. De details staan in de gelinkte documenten.

## Opbouw

| Wat | Waar |
|---|---|
| Nodes | `vaultx`, `vaultx2`, `vaultx3` op 192.168.115.157, .158, .159 |
| VIP (upstream in NPM) | 192.168.115.160, poort 80 |
| PostgreSQL (gedeeld) | 192.168.115.161:5432, op node 157 |
| Dienst op elke node | `cf-vaultx.service` (`vaultx.service` staat uit, dat is normaal) |
| Nachtelijke back-up | node 157, `/var/backups/vaultx` (rond 03:15) |

De commando's hieronder gebruiken de paden van de VaultX-template: code in `/opt/vaultx`, venv in
`/opt/vaultx/venv`, instellingen in `/etc/vaultx/vaultx.env`. Wijken ze af op een node, dan toont
`systemctl cat cf-vaultx` de juiste. Alle commando's als root.

Kort voor elk commando met de app (`doctor`, `verify-backup`, `audit-prune`, ...):

```bash
set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
alias vx='/opt/vaultx/venv/bin/python -m app.cli'
```

## Updaten

1. **Kijk in [CHANGELOG.md](../CHANGELOG.md)** welke PR's erbij komen en of er een migratie in zit
   (kolom *Migratie*). Zonder migratie is terugdraaien triviaal.
2. **Controleer de back-up van vannacht, met de migraties van de nieuwe versie** (optioneel, maar
   dan weet je vooraf dat de update op je echte data werkt). Op node 157, met de code van de
   *nieuwe* versie in een tijdelijke map:

   ```bash
   git -C /tmp clone -q https://github.com/Jonasz1996/vaultx vaultx-nieuw && git -C /tmp/vaultx-nieuw checkout -q <commit>
   cd /tmp/vaultx-nieuw/backend && /opt/vaultx/venv/bin/python -m app.cli verify-backup --into vaultx_verify --upgrade \
     "$(ls -1 /var/backups/vaultx/vaultx-*.dump | tail -n 1)"
   ```

   Nieuwe Python-pakketten in die versie? Dan faalt dit met een `ModuleNotFoundError`; sla de stap
   dan over of gebruik de nachtelijke controle na de update.
3. **Verse dump vlak voor de update** (je terugweg als er een migratie in zit), op node 157:

   ```bash
   runuser -u postgres -- pg_dump -Fc vaultx > /var/backups/vaultx/vaultx-$(date +%Y%m%d-%H%M%S).dump
   ```

4. **ClusterForge**: open de cluster *vaultx* > **Wijzigen** > zet *Versie van VaultX* op de
   **merge-commit** (niet `main`: ClusterForge bouwt enkel opnieuw als de waarde verandert) >
   **Toepassen**. ClusterForge bouwt node per node opnieuw, zet de nginx-config en voert de
   migraties uit onder een slot (maar één node tegelijk).
5. **Nakijken**, op elke node of via de API (zie [bewaking.md](bewaking.md#na-een-update-doctor)):

   ```bash
   vx doctor
   curl -fsS http://192.168.115.157/health/ready; curl -fsS http://192.168.115.158/health/ready; curl -fsS http://192.168.115.159/health/ready
   ```

   Verwacht overal `OK` en `"migrations": "ok"`. Daarna in de Bitwarden-extensie *Synchroniseren*.

**Tijdens** de update draaien even oude en nieuwe nodes naast elkaar. Een node met oude code ziet
dat het schema al nieuwer is en weigert dan wijzigingen met "VaultX wordt bijgewerkt" (503, de
apps proberen opnieuw); lezen, inloggen en sync blijven werken. Zie
[bewaking.md](bewaking.md#schrijven-tijdens-een-rollende-update).

## Terugdraaien

**Zonder migratie** in de PR's sinds de vorige versie: zet in ClusterForge *Versie van VaultX* terug
op de vorige commit en pas toe. Klaar.

**Met migratie**: oude code op een nieuwer schema weigert alle wijzigingen (zie hierboven). Twee
manieren, kies er één:

- **Schema terugzetten** (je houdt alle data van na de update). Op één node, *vóór* je de versie
  terugzet, met de nieuwe code die er nog staat:

  ```bash
  cd /opt/vaultx/backend && /opt/vaultx/venv/bin/alembic downgrade <migratie van de vorige versie>
  ```

  De migratie van de vorige versie vind je in [CHANGELOG.md](../CHANGELOG.md) (bv. `0034`). Zet
  daarna in ClusterForge de vorige commit en pas toe. Downgrades verwijderen de tabellen en
  kolommen van de nieuwe functies (bv. noodtoegang), met hun inhoud.
- **Dump van vlak voor de update terugzetten** (alles na die dump is weg): zie hieronder, met de
  dump uit stap 3 van *Updaten*, en zet de vorige commit in ClusterForge.

## Back-up controleren

Elke nacht om 04:30 zet node 157 de nieuwste dump terug in de aparte database `vaultx_verify` en
controleert hem (eenmalig instellen: [backup.md](backup.md#controleren-of-een-back-up-terug-te-zetten-is)).
Met de hand:

```bash
vx verify-backup --into vaultx_verify --upgrade "$(ls -1 /var/backups/vaultx/vaultx-*.dump | tail -n 1)"
```

De live database wordt daarbij nooit aangeraakt.

## Back-up terugzetten

Enkel als de live database echt kapot of weg is. Alles na de dump gaat verloren; de
Bitwarden-apps synchroniseren daarna gewoon (items die je na de dump maakte, zijn weg).

1. **Kijk de dump eerst na** met `vx verify-backup ...` (hierboven): alles `OK`?
2. **Zet VaultX op alle drie de nodes stil** (in ClusterForge, of op elke node
   `systemctl stop cf-vaultx`). Zo schrijft niemand tijdens het terugzetten.
3. **Op node 157**:

   ```bash
   runuser -u postgres -- pg_dump -Fc vaultx > /root/vaultx-voor-terugzetten-$(date +%F-%H%M).dump   # vangnet
   runuser -u postgres -- dropdb vaultx
   runuser -u postgres -- createdb -O vaultx -E UTF8 -T template0 vaultx
   runuser -u postgres -- pg_restore -d vaultx --no-owner --role=vaultx /var/backups/vaultx/vaultx-<tijd>.dump
   ```

   Gebruikt je cluster een andere database- of rolnaam, vervang dan `vaultx` (zie
   `VAULTX_DATABASE_URL` in `/etc/vaultx/vaultx.env`).
4. **`VAULTX_SECRET_KEY`** moet dezelfde zijn als toen de dump gemaakt werd (de `.env` van die nacht
   ligt ernaast in `/var/backups/vaultx`). `verify-backup` zegt of hij past.
5. **Start de nodes één voor één** en kijk na met `vx doctor` en `/health/ready`. Een dump van een
   oudere versie migreert vanzelf verder bij de start.

## Wanneer wat

| Je ziet | Betekent | Doe |
|---|---|---|
| "VaultX wordt bijgewerkt" blijft staan | een node draait nog oude code op een nieuwer schema | werk die node bij in ClusterForge, of draai terug (zie boven) |
| `doctor`: **migraties FOUT** | code nieuwer dan het schema, de migratie liep niet | ClusterForge-log nakijken; `alembic upgrade head` op één node |
| `doctor`: **npm ... niet te ontsleutelen** | andere `VAULTX_SECRET_KEY` op deze node | overal dezelfde sleutel zetten |
| `verify-backup`: **geheime sleutel FOUT** | de dump hoort bij een andere `VAULTX_SECRET_KEY` | bewaar de `.env` van dezelfde nacht bij de dump |
| `verify-backup`: **dump LET OP, ouder dan 48 uur** | de nachtelijke back-up liep niet | `systemctl status vaultx-backup.timer` op node 157 |
| *413* bij een bijlage of bestand-Send | de nginx-config van de node laat zo'n grote upload niet toe | in het nginx-template dezelfde `client_max_body_size 110m` voor `/api/ciphers/.../attachment` en `/api/sends/<id>/file/` als in `deploy/debian/nginx-vaultx.conf` |
| Apps vragen opnieuw in te loggen na terugzetten | sessies van na de dump bestaan niet meer | gewoon opnieuw inloggen |

## Zie ook

- [bewaking.md](bewaking.md): `doctor`, `/health/ready`, `/api/v1/health/details`, metrics
- [backup.md](backup.md): back-up, terugzetten en controleren in detail
- [audit.md](audit.md): auditlog exporteren en bewaartermijn
- [accounts.md](accounts.md): accountherstel als niemand meer kan inloggen
