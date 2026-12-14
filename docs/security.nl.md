# Beveiliging

Meld kwetsbaarheden **privé**: op GitHub, tabblad *Security* > *Report a vulnerability*. Nooit in een
publiek issue. Zie `SECURITY.md` in de repo.

- End-to-end versleuteling compatibel met Bitwarden; de server ziet je master password nooit.
- Lokaal inloggen van buiten je netwerk vraagt altijd een tweede factor; mislukte logins worden per
  IP afgeremd. Beheerders met een wachtwoord maar zonder tweede factor krijgen een balk die vraagt
  er een in te stellen.
- Auditlog die manipulatie verraadt (hashketen, dagelijks nagerekend).
- Elke functie is een plugin; wat je niet gebruikt, zet je uit.
- Runbook voor een overgenomen server: `docs/runbook-server-overgenomen.md`.
