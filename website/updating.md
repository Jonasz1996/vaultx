# Updating

*Admin > About & updates* shows the version that runs, newer releases with their release notes
(only after you click *Check for updates*) and how this installation is updated:

| Installation | How to update |
|--------------|---------------|
| Docker | Set `VAULTX_VERSION` in `.env` to the new release, then `docker compose pull && docker compose up -d`. Migrations run before the backend starts. Or run the install script again. |
| Debian / LXC | One click: **Update to vX.Y.Z**. VaultX first makes a backup (database + config), updates, checks that it comes up healthy and otherwise rolls everything back automatically. Set up once with `deploy/debian/update.sh`. |
| ClusterForge | Not from VaultX: the page shows the exact ClusterForge steps with the commit of the newest release (Edit > VaultX version > Apply). |
| Several nodes / own deployment | Node by node with your own tooling. |

Release notes: on GitHub (*Releases*) and in `CHANGELOG.md`. Versions follow
[semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`.

!!! note "Rollback"
    Every database migration has a downgrade. The self-update uses it automatically; by hand:
    restore the backup made before the update.
