# Security

Report vulnerabilities **privately**: on GitHub, *Security* tab > *Report a vulnerability*. Never in
a public issue. See `SECURITY.md` in the repository.

- End-to-end encryption compatible with Bitwarden; the server never sees your master password.
- Local login always needs a second factor from outside your network; failed logins are rate
  limited per IP. Administrators with a password but no second factor see a banner asking them to
  set one up.
- Tamper-evident audit log (hash chain, checked daily).
- Every feature is a plugin; what you don't use, you switch off.
- Runbook for a compromised server: `docs/runbook-server-overgenomen.md`.
