# Contributing

Thanks for helping! A few rules keep VaultX safe and maintainable.

- **Every new feature is a plugin** (`backend/app/plugins.py`): it can be switched off, and when it
  is off nothing of it runs in the core. See `docs/plugins.md`.
- **Standalone**: every setting can be made in VaultX itself (Settings > Integrations, encrypted in
  the database); environment variables are only a fallback. Never depend on one specific deployment.
- **Local login always works** (e-mail + master password + second factor), also when Authentik or
  the proxy is down.
- **No hard-coded texts** in the web interface: use `useT()` and the files in
  `frontend/src/i18n/locales/`. English (`en.json`) is the source.
- **No internal hostnames, IP addresses or secrets** in code, docs or tests: use `example.com` and
  `192.168.1.x`.
- **Database changes** need an Alembic migration with a working `downgrade()`, and a row in
  `CHANGELOG.md` (CI checks that the newest migration is listed).

## Adding a language

Copy `frontend/src/i18n/locales/en.json` to `<code>.json` (for example `de.json`) and the folder
`locales/en/` (one file per page) to `locales/<code>/`, set `_name` to the name of the language in
that language ("Deutsch") and translate the values. Keep the keys and the `{placeholders}`; a test
checks both. Nothing else is needed: the language picker finds the files.

## Development

```bash
# backend (needs PostgreSQL; tests use postgresql://vaultx:vaultx@localhost:5432/vaultx_test)
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q

# frontend
cd frontend && npm ci && npm run typecheck && npm run lint && npm test
```

More detail (in Dutch: building with Docker Compose, the structure of the repository, design
choices): [docs/ontwikkelen.md](docs/ontwikkelen.md).

## Pull requests

One topic per pull request, with tests. Fill in the template: what, tests, and what an admin must do
on update.

## License

VaultX is licensed under the [GNU AGPL v3.0](LICENSE) (AGPL-3.0-only). By contributing you agree
that your contribution is released under the same license.
