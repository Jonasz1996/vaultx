# Bijwerken

*Beheer > Over & updates* toont de versie die draait, nieuwere releases met hun release-notes (pas
na *Op updates controleren*) en hoe deze installatie bijgewerkt wordt:

| Installatie | Bijwerken |
|-------------|-----------|
| Docker | Voer de [installatieopdracht](install.md) opnieuw uit: ze haalt de nieuwste `compose.yaml` en images en houdt `.env`. Of met de hand in de installatiemap: `docker compose pull && docker compose up -d`. Met `VAULTX_VERSION=latest` (de standaard) krijg je de nieuwste release; vastgezet op een release (`v0.9.0`), pas je eerst die regel in `.env` aan. De migraties lopen vóór de backend start. Images [gebouwd uit de broncode](install.nl.md#bouwen-uit-de-broncode): voer de installatieopdracht opnieuw uit, ze bouwt de nieuwste versie. |
| Debian / LXC | Eén klik: **Bijwerken naar vX.Y.Z**. VaultX maakt eerst een back-up (database + config), werkt bij, kijkt of het gezond opkomt en zet anders automatisch alles terug. Eén keer inrichten met `deploy/debian/update.sh`. |
| ClusterForge | Niet via VaultX: de pagina toont de exacte ClusterForge-stappen met de commit van de nieuwste release (Wijzigen > Versie van VaultX > Toepassen). |
| Meerdere nodes / eigen uitrol | Node per node met je eigen uitrol. |

Release-notes: op GitHub (*Releases*) en in `CHANGELOG.md`. Versies volgen
[semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`.

!!! note "Terugdraaien"
    Elke databasemigratie heeft een downgrade. De zelfupdate gebruikt die automatisch; met de hand:
    zet de back-up van vóór de update terug.
