# Bijwerken

*Beheer > Over & updates* toont de versie die draait, nieuwere releases met hun release-notes (pas
na *Op updates controleren*) en hoe deze installatie bijgewerkt wordt:

| Installatie | Bijwerken |
|-------------|-----------|
| Docker | Zet `VAULTX_VERSION` in `.env` op de nieuwe release en doe `docker compose pull && docker compose up -d`. De migraties lopen vóór de backend start. Of draai het installscript opnieuw. |
| Debian / LXC | Eén klik: **Bijwerken naar vX.Y.Z**. VaultX maakt eerst een back-up (database + config), werkt bij, kijkt of het gezond opkomt en zet anders automatisch alles terug. Eén keer inrichten met `deploy/debian/update.sh`. |
| ClusterForge | Niet via VaultX: de pagina toont de exacte ClusterForge-stappen met de commit van de nieuwste release (Wijzigen > Versie van VaultX > Toepassen). |
| Meerdere nodes / eigen uitrol | Node per node met je eigen uitrol. |

Release-notes: op GitHub (*Releases*) en in `CHANGELOG.md`. Versies volgen
[semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`.

!!! note "Terugdraaien"
    Elke databasemigratie heeft een downgrade. De zelfupdate gebruikt die automatisch; met de hand:
    zet de back-up van vóór de update terug.
