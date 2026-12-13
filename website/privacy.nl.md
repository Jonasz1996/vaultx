# Privacy

**VaultX heeft geen telemetrie.** Het telt geen installaties, gebruikers of gebruik en stuurt niets
naar de ontwikkelaars.

VaultX maakt enkel verbinding met diensten die je zelf gebruikt of aanzet. Alles kan uit:

| Verbinding | Wanneer | Wat gaat er mee | Uit |
|------------|---------|-----------------|-----|
| GitHub (releases) | Enkel als een beheerder op *Op updates controleren* klikt bij *Over & updates* | Een gewone vraag naar de lijst met releases; geen versie, gebruiker of token | Niet klikken; of plugin `over-updates` uit |
| Have I Been Pwned | Wachtwoordgezondheid en nieuwe wachtwoorden in de webkluis | De eerste 5 tekens van de SHA-1-hash (k-anonimiteit); nooit een wachtwoord | *Instellingen > Integraties > Have I Been Pwned* |
| Pictogrammen van websites | Als een kluisitem een pictogram toont | Een vraag aan die website (vanaf de server, niet vanuit je browser) | `VAULTX_VAULT_ICONS=false` |
| Je eigen diensten | Authentik, Nginx Proxy Manager, ntfy, media, de pushrelay van Bitwarden | Enkel als je ze instelt | Leeg laten / plugin uit |

Meldingen bevatten nooit geheimen, wachtwoorden of kluisinhoud.

De server bewaart je kluis **versleuteld**; hij ziet nooit je master password of ontsleutelde items.
Zie `docs/wat-ziet-de-server.md` in de repo voor de volledige lijst van wat de server bewaart.
