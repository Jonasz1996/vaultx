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

## Browserextensie (VaultX Invuller)

De extensie praat enkel met de VaultX-server waarvan je zelf het adres invult. Ze heeft geen
telemetrie of analytics en stuurt niets naar de ontwikkelaars of naar wie dan ook.

- **Je kluis** (logins, kaarten, identiteiten, notities, passkeys) komt versleuteld van je eigen
  server. De extensie ontsleutelt ze in je browser en houdt de sleutel enkel in het sessiegeheugen.
- **De pagina waarop je bent**: de extensie leest het adres en het loginformulier om je logins voor
  te stellen en in te vullen. Ze meldt aan je eigen server enkel de host waar ze een login invulde
  (te zien op *Mijn kluis*), nooit volledige adressen of de inhoud van de pagina.
- **Bladwijzers en instellingen** synct ze enkel als je het VaultX-profiel in die browser aanzet,
  versleuteld met je kluissleutel voor ze de browser verlaten.
- **Klembord**: ze kopieert enkel als je erom vraagt (kopieerknop, menu of sneltoets) en maakt het
  klembord daarna leeg. Ze leest nooit wat je plakt.
- **Updates**: ze vraagt je eigen server welke versie hij aanbiedt, om te melden dat er een nieuwere
  is.
