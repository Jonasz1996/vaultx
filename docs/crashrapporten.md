# Crashrapporten (plugin `crashrapporten`)

Beheer > **Over & updates** > **Crashrapporten** bewaart fouten die VaultX niet opving, om ze te
bekijken, te exporteren of als bug op GitHub te melden. De plugin staat **standaard uit**: zet hem aan
met *Crashrapporten aanzetten* op die pagina (of bij *Instellingen > Plugins*). Uit = er wordt niets
bijgehouden.

## Wat er in komt

- **Server**: een exception die geen enkele handler opving, dus een 500 van de API. Met het pad (id's
  worden `:id`), de methode, het request-ID (staat ook in het backendlog), de node en de traceback
  (bestanden, regels en code, geen lokale variabelen).
- **Browser**: een fout in de webinterface die niemand opving (`error`, `unhandledrejection`, of een
  fout bij het tekenen van een pagina). Met de pagina, de stack en de browser. Elke fout één keer per
  geladen pagina, hoogstens 10, en hoogstens 30 per gebruiker per uur. Fouten van browserextensies
  telt VaultX niet.

Gelijke fouten (zelfde bron, soort, plaats en bovenste regels van de stack) tellen samen: je ziet hoe
vaak en wanneer het laatst. Hoogstens 500 rapporten; de oudste gaan eerst weg.

## Wat er niet in komt

Geen request-bodies, cookies, headers (behalve de user-agent) of querystrings. Tekst die op een
e-mailadres, wachtwoord, token, JWT, sleutel, EncString of lange hash lijkt, vervangt VaultX door
`[weg]` voor hij bewaard wordt; ook in het bericht en de stack. Niets verlaat VaultX vanzelf: een
rapport gaat enkel naar buiten als jij het exporteert of meldt.

## Exporteren en melden

- **Exporteren (JSON)**: alle rapporten met de versie, commit en node, als
  `vaultx-crashrapporten-<datum>.json`.
- **🐞 Bug melden op GitHub** opent het bugformulier van de repo met de versie al ingevuld; **Dit melden
  op GitHub** bij een rapport vult ook de titel, wat er gebeurde en de stack in (ingekort tot de link
  past, het einde van de stack blijft staan). Je ziet alles op GitHub voor je indient: kijk na of er
  niets in staat wat niet openbaar mag (zoals een hostnaam).
- **Wissen** haalt alles weg (in de audit als `system.crash_reports.clear`).

## API

| Methode | Pad | |
|---|---|---|
| GET | `/api/v1/crash-reports` | rapporten, nieuwste eerst (instantiebeheerders) |
| DELETE | `/api/v1/crash-reports` | alles wissen |
| DELETE | `/api/v1/crash-reports/{id}` | één rapport wissen |
| POST | `/api/v1/crash-reports/client` | een browserfout (elke aangemelde gebruiker) |

De tabel `crash_reports` komt met migratie 0084.
