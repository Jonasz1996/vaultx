"""Plugins: VaultX opgedeeld in onderdelen die een beheerder aan- of uitzet.

De kern (kluis, Bitwarden-compatibiliteit, lokale login, gebruikers, organisaties, audit,
integraties) is altijd aan. Al de rest is een plugin: NPM, Authentik-automatisering, LDAP,
SSO-migratie, notities, links, Sends, noodtoegang, ... Elke plugin beschrijft hier

- welke API-routers erbij horen (een uitgeschakelde plugin geeft 404 op die routes),
- welke pagina's in het menu (de webinterface verbergt ze),
- welke achtergrondtaken (die slaan hun ronde over),
- welke integratie-instellingen (groepen op Instellingen > Integraties).

Principes (Jonas, 1/12): standalone (alles in VaultX zelf in te stellen, nooit afhankelijk van
ClusterForge) en SSO is een toevoeging. Lokaal inloggen (e-mail + master password + MFA) zit
daarom in de kern en hangt van geen enkele plugin af; ook met de Authentik-plugin uit blijft
de knop "Inloggen via Authentik" werken zolang OIDC is ingesteld.

De aan/uit-stand staat in de tabel ``plugin_states`` (Instellingen > Plugins) en wint van
VAULTX_PLUGINS_DISABLED (kommagescheiden sleutels, fallback). Elke node leest de tabel opnieuw na
VAULTX_INTEGRATION_REFRESH_SECONDS, net als de integratie-instellingen.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Plugin:
    key: str
    name: str
    description: str
    category: str  # kluis | integratie | kennis | beheer
    # Paden in de webinterface (menu en routes) die bij de plugin horen.
    pages: tuple[str, ...] = ()
    # Groepen op Instellingen > Integraties die enkel voor deze plugin dienen.
    integration_groups: tuple[str, ...] = ()
    # Andere plugins die aan moeten staan (bv. SSO-migratie gebruikt NPM en Authentik).
    requires: tuple[str, ...] = ()
    background: tuple[str, ...] = ()
    default_enabled: bool = True
    # Instellingen (velden van Settings, als env VAULTX_<NAAM>) die enkel voor deze plugin dienen.
    env: tuple[str, ...] = ()
    # Nog niet stabiel (Jonas 14/12): label *Experimental* in de app en in docs/plugins.md; kan nog
    # veranderen of verdwijnen. Nieuw, nog niet lang in gebruik, of afhankelijk van een protocol of
    # tegenkant buiten VaultX.
    experimental: bool = False


PLUGINS: tuple[Plugin, ...] = (
    Plugin(
        "npm",
        "Nginx Proxy Manager",
        "NPM-koppelingen, proxy hosts uitlezen en beheren, catalogus, header-login, onderhoudspagina en de "
        "netwerkwissel-assistent.",
        "integratie",
        pages=("/npm", "/catalog"),
        background=("NPM-synchronisatie", "bewaking van de apps"),
        env=(
            "npm_sync_interval_minutes",
            "app_check_interval_minutes",
            "npm_http_timeout_seconds",
        ),
    ),
    Plugin(
        "authentik",
        "Authentik-automatisering",
        "Apps beschermen met Authentik, automatisch inloggen (OIDC per app), teams als "
        "Authentik-groepen, toegangsaanvragen, Toegang-matrix, wie geen tweede factor heeft, Mijn apps en "
        "Authentik-gebeurtenissen. "
        "Inloggen in VaultX via Authentik staat hier los van.",
        "integratie",
        pages=("/toegang", "/mijn-apps"),
        integration_groups=("authentik",),
        background=("tijdelijke toegang laten verlopen",),
        env=(
            "authentik_api_url",
            "authentik_api_token",
            "authentik_verify_tls",
            "authentik_http_timeout_seconds",
            "authentik_public_url",
            "authentik_authorization_flow",
            "authentik_invalidation_flow",
            "authentik_signing_key",
        ),
    ),
    Plugin(
        "uitnodigen",
        "Uitnodigen via Authentik",
        "Iemand uitnodigen in een team of een organisatie: VaultX maakt in Authentik een uitnodiging "
        "(één keer te gebruiken, met een vervaldatum). Wie de link opent, maakt zelf een Authentik-account "
        "en zit meteen in de groep van het team. Nodig: de inschrijvingsflow van VaultX in Authentik (een "
        "blueprint die je één keer importeert) en de rol VaultX uitnodigen voor het token. VaultX toont de "
        "link één keer en bewaart, logt of meldt hem nooit.",
        "integratie",
        requires=("authentik",),
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "ldap",
        "LDAP-outpost",
        "De Authentik-LDAP-outpost inrichten en bewaken, LDAP-login en de MFA-stap op de outpost.",
        "integratie",
        requires=("authentik",),
        background=("bewaking van de LDAP-outpost",),
        env=(
            "ldap_check_interval_minutes",
            "ldap_login_enabled",
            "ldap_url",
            "ldap_base_dn",
            "ldap_verify_tls",
            "ldap_login_max_failed",
            "ldap_login_lockout_minutes",
            "authentik_ldap_bind_flow",
        ),
    ),
    Plugin(
        "sso-migratie",
        "SSO-migratie",
        "Je apps één voor één naar Authentik omzetten, met break-glass accounts, dry-run en terugdraaien, "
        "en een opruimlijst voor Authentik.",
        "integratie",
        pages=("/sso/migratie",),
        requires=("npm", "authentik"),
    ),
    Plugin(
        "sso-beheer",
        "SSO-overzicht",
        "Menu SSO > Overzicht: alle apps met de echte stand uit Authentik (methode, provider, groepen, "
        "werkt het), het account dat VaultX Invuller invult (ook voor apps zonder SSO, zoals NPM) en de "
        "noodlogin; instellingen in Authentik aanpassen met een voorbeeld vooraf. Authentik doet de SSO "
        "zelf; aan de apps verandert niets.",
        "integratie",
        pages=("/sso",),
        requires=("sso-migratie",),
    ),
    Plugin(
        "sso-plugins",
        "SSO-plugins",
        "Eigen SSO-scripts per app (bv. de Authentik-knop voor OPNsense) bijhouden en via SSH uitrollen; "
        "het SSH-wachtwoord typ je per uitrol in en wordt nooit bewaard.",
        "integratie",
        pages=("/sso/plugins",),
        background=("dagelijkse controle van de uitgerolde SSO-plugins",),
        env=("sso_plugins_check_hours",),
        experimental=True,
    ),
    Plugin(
        "ntfy",
        "Meldingen (ntfy)",
        "Meldingen naar je gsm via ntfy (je eigen server, in te stellen in Integraties; standaard topic vaultx): "
        "enkel eigen functionele meldingen (logins van buitenaf, nieuwe toestellen, vergrendelde accounts, "
        "noodtoegang, gelekte wachtwoorden, sync met media, SSO-plugins, apps niet meer achter Authentik, "
        "volledige exports), "
        "elk met een vaste probleem-ID en Opgelost met dezelfde ID; infra (dienst plat, back-ups, "
        "certificaten) meldt ClusterForge. Vaste prioriteitentabel 1-5. Hoogstens één keer per uur "
        "dezelfde melding, nooit geheimen of persoonsgegevens; ntfy plat vertraagt niets.",
        "integratie",
        integration_groups=("ntfy",),
        background=("meldingen opnieuw proberen en het dashboard bewaken",),
        env=("ntfy_url", "ntfy_token", "ntfy_topic", "ntfy_min_priority", "ntfy_exports", "ntfy_infra"),
    ),
    Plugin(
        "app-inventaris",
        "Apps in de kluis",
        "Welke selfhosted apps (bv. doorgegeven door ClusterForge) nog geen kluisitem hebben.",
        "kluis",
    ),
    Plugin(
        "invuller",
        "VaultX Invuller",
        "Ontgrendelen met Authentik op een gekoppeld apparaat, inzicht in het automatisch invullen en het "
        "menu Browserextensies (downloads voor Chrome/Edge en Firefox, versie per browser).",
        "kluis",
        pages=("/browserextensies",),
        env=(
            "device_unlock",
            "device_unlock_require_mfa",
            "device_unlock_max_auth_age_hours",
        ),
    ),
    Plugin(
        "app-installeren",
        "Installeren als app",
        "De browser kan VaultX installeren als app (een eigen venster en een pictogram op je startscherm of "
        "bureaublad), na het inloggen via het menu van de browser. Op Android staat VaultX daarna bij Delen "
        "(met Links aan): een gedeelde pagina opent Link toevoegen in Links met adres en titel al ingevuld "
        "(bewaren doe je zelf). Geen service worker: niets offline bewaard. Uit = niet meer te installeren; "
        "een geïnstalleerde app blijft gewoon de webinterface.",
        "kluis",
    ),
    Plugin(
        "vaultx-profiel",
        "VaultX-profiel",
        "VaultX Invuller synct je bladwijzers (balk en mappen) en de instellingen van de extensie tussen je "
        "browsers, met VaultX als bron. End-to-end versleuteld met je kluissleutel; de server ziet enkel "
        "een versleutelde blob. De laatste versies blijven bewaard om terug te zetten. Per browser aan te "
        "zetten in het venster van de extensie.",
        "kluis",
        env=("profile_keep", "profile_max_kb"),
    ),
    Plugin(
        "passkeys",
        "Passkeys",
        "Passkeys (FIDO2) die de Bitwarden-apps in je kluis bewaren: tonen en verwijderen in de webkluis, "
        "mee in de noodkit, en aanmelden met een passkey uit de kluis via VaultX Invuller. De sleutel blijft "
        "end-to-end versleuteld; enkel de browser ondertekent.",
        "kluis",
    ),
    Plugin(
        "verificatiecodes",
        "Verificatiecodes",
        "In de webkluis één overzicht met de lopende verificatiecode (TOTP) van elk item, met de seconden "
        "die nog resten, zoeken en kopiëren met één klik, zoals Verificatiecodes in de Bitwarden-app op gsm. "
        "Uit = de code staat nog gewoon bij elk item.",
        "kluis",
    ),
    Plugin(
        "gebruikersnamen",
        "Gebruikersnamen genereren",
        "In de editor van de webkluis staat naast Gebruikersnaam een knop Genereren, zoals de "
        "gebruikersnaamgenerator van Bitwarden: een willekeurig woord (met cijfers), een e-mail met "
        "plus-adres (jij+k3x9q2ma@domein) of een catch-all-adres (k3x9q2ma@jouwdomein), met 8 willekeurige "
        "tekens of de website van het item erin. Alles gebeurt in de browser; VaultX stuurt niets naar "
        "buiten en enkel je keuze blijft in deze browser bewaard. Uit = een gewoon veld Gebruikersnaam.",
        "kluis",
    ),
    Plugin(
        "domeinen",
        "Equivalente domeinen",
        "Eigen groepen domeinen of IP-adressen die bij het invullen als één site gelden, zoals de "
        "domeinregels van Bitwarden (bv. example.com en 192.168.1.10): te beheren in Mijn kluis, mee "
        "naar de Bitwarden-apps bij hun sync en gebruikt door VaultX Invuller. Uit = geen groepen (ze "
        "blijven bewaard).",
        "kluis",
    ),
    Plugin(
        "ssh-kluis",
        "SSH-kluis",
        "SSH-sleutels als kluisitems: een nieuwe sleutel maken in de webkluis (Ed25519 of RSA), publieke "
        "sleutel en vingerafdruk uit een geplakte private sleutel, de sleutel koppelen aan de logins van "
        "de servers waar hij op staat, en vaultx-ssh-agent: ssh en git gebruiken de sleutels zonder dat ze "
        "op schijf komen. Uit = SSH-items blijven gewoon zichtbaar, zoals in Bitwarden, en de agent stopt.",
        "kluis",
    ),
    Plugin(
        "push",
        "Pushmeldingen op gsm",
        "De Bitwarden-apps op Android en iPhone horen een wijziging meteen, via de pushrelay van Bitwarden "
        "(VS of EU) met een gratis installatie-id en -sleutel van bitwarden.com/host. Naar Bitwarden gaan "
        "enkel willekeurige id's, het soort wijziging en het pushtoken van de app, nooit namen of inhoud. "
        "Standaard uit. Uit = er gaat niets naar Bitwarden en de apps synchroniseren zoals voorheen.",
        "kluis",
        integration_groups=("push",),
        default_enabled=False,
        env=(
            "push_installation_id",
            "push_installation_key",
            "push_region",
            "push_relay_uri",
            "push_identity_uri",
        ),
        experimental=True,
    ),
    Plugin(
        "bitwarden-sso",
        "Bitwarden-apps via Authentik",
        "Eenmalige aanmelding (SSO) in de Bitwarden-apps: de extensie, de desktop-app, de CLI en de "
        "gsm-apps melden aan via Authentik in plaats van met het master password, daarna ontgrendel je "
        "de kluis met je master password. Enkel voor een Authentik-account dat aan een VaultX-account met "
        "kluis hangt (nooit een nieuw account); de tweede stap van de kluis blijft gelden. In Authentik "
        "verandert niets. Standaard uit. Uit = enkel e-mail en master password, zoals voorheen (dat blijft "
        "ook met de plugin aan altijd werken).",
        "kluis",
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "inloggen-met-apparaat",
        "Inloggen met apparaat",
        "Zoals Bitwarden: op een toestel waar je al eens aanmeldde, meld je aan zonder master password. Een "
        "toestel waar je al aangemeld bent (de webkluis, de extensie, de desktop-app of je gsm) toont de "
        "aanvraag met toestel, IP-adres, tijd en vingerafdrukzin, en keurt goed of weigert. De user key gaat "
        "versleuteld voor het nieuwe toestel, VaultX ziet hem nooit. 15 minuten geldig, één keer bruikbaar, "
        "de tweede stap van de kluis blijft gelden. Standaard uit. Uit = de apps tonen de knop niet.",
        "kluis",
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "kluis-passkey",
        "Kluis ontgrendelen met een passkey",
        "Zoals Log in with passkey in Bitwarden: een passkey met PRF (een YubiKey 5, Google "
        "Wachtwoordmanager op Android, de iCloud-sleutelhanger, Windows Hello op Windows 11) "
        "ontgrendelt de webkluis, Notities en de Configs-kluis zonder master password. Koppelen vraagt "
        "je master password en, als die aan staat, de tweede stap van de kluis; ontgrendelen vraagt je "
        "VaultX-sessie en de passkey met pincode of biometrie. De browser pakt de sleutel van de kluis "
        "in met een geheim dat enkel de passkey kent; VaultX kan hem niet openen. Werkt enkel op de "
        "domeinnaam van VaultX. Master password wijzigen haalt de passkeys weg. Standaard uit. Uit = "
        "enkel het master password, zoals voorheen (dat blijft altijd werken).",
        "kluis",
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "gedeelde-kluizen",
        "Gedeelde kluizen",
        "Kluizen delen met je organisatie zoals Bitwarden-organisaties (collecties, rechten per persoon "
        "of team). Uit = de Bitwarden-apps en de webkluis zien enkel je eigen items; niets wordt gewist.",
        "kluis",
    ),
    Plugin(
        "sends",
        "Send",
        "Tekst, bestanden en kluisitems veilig delen met een link, ook eenmalig (ook vanuit de "
        "Bitwarden-apps).",
        "kluis",
    ),
    Plugin(
        "noodtoegang",
        "Noodtoegang",
        "Een vertrouwde persoon krijgt na een wachttijd toegang tot je kluis.",
        "kluis",
    ),
    Plugin(
        "kluis-export",
        "Exporteren en importeren met bijlagen",
        "In de webkluis je kluis exporteren als .zip met bijlagen (zoals Bitwarden) of als .json, met of "
        "zonder wachtwoord, en zo'n export (ook een Bitwarden-export) weer importeren, bijlagen "
        "inbegrepen. Alles gebeurt in je browser; de server ziet niets onversleuteld.",
        "kluis",
    ),
    Plugin(
        "sleutelrotatie",
        "Sleutel van je kluis vervangen",
        "Bij Master password wijzigen ook de encryptiesleutel van je kluis vervangen, zoals Bitwarden: de "
        "browser versleutelt alles opnieuw (items, notities, Configs-kluis, Sends, noodtoegang, ...) en "
        "VaultX vervangt het in één keer, met 7 dagen een back-up om ongedaan te maken. Uit = enkel het "
        "master password wijzigen.",
        "kluis",
    ),
    Plugin(
        "wachtwoordgezondheid",
        "Wachtwoordgezondheid",
        "Zwakke, hergebruikte en gelekte wachtwoorden (Have I Been Pwned met k-anonimiteit), dagelijks "
        "gecontroleerd, per app en met een melding bij een nieuw lek.",
        "kluis",
        integration_groups=("hibp",),
        env=("hibp_enabled",),
    ),
    Plugin(
        "tweestap-mogelijk",
        "Waar kan tweestapsverificatie aan?",
        "In de webkluis onder Gezondheid: logins zonder TOTP-sleutel bij een site die "
        "tweestapsverificatie met een authenticator-app aanbiedt, met een link naar de handleiding van die "
        "site (zoals Inactive two-step login van Bitwarden). De lijst komt van 2FA Directory: VaultX haalt "
        "ze hoogstens eens per week op, enkel als iemand kijkt. Je browser vergelijkt ze met je kluis; "
        "VaultX ziet niet welke sites erin staan. Standaard uit: aan = VaultX vraagt de lijst zelf aan "
        "2FA Directory.",
        "kluis",
        default_enabled=False,
    ),
    Plugin(
        "rotatie",
        "Wachtwoorden roteren",
        "Wachtwoorden vervangen via de API van de app (Proxmox, NPM, OPNsense).",
        "kluis",
    ),
    Plugin(
        "notities",
        "Notities",
        "Versleutelde notities zoals Obsidian: links, backlinks, grafiek, canvas, taken, bijlagen.",
        "kennis",
        pages=("/notes",),
        env=(
            "vault_note_file_max_mb",
            "vault_note_storage_mb",
        ),
    ),
    Plugin(
        "configs-kluis",
        "Configs-kluis",
        "Een aparte, end-to-end versleutelde kluis voor configs, scripts, txt-bestanden en templates: mappen "
        "en submappen, zoeken in alle bestanden, syntax-kleuren, versies met vergelijken, een hele map "
        "importeren en alles als zip exporteren.",
        "kennis",
        pages=("/configs",),
    ),
    Plugin(
        "obsidian-sync",
        "Obsidian (VaultX Sync)",
        "De Obsidian-plugin VaultX Sync (of het commando vaultx-notes voor een gewone map) downloaden en je "
        "notities end-to-end versleuteld synchroniseren met een Obsidian-kluis. Uit = de notitie-API "
        "aanvaardt geen tokens van VaultX Sync of vaultx-notes meer.",
        "kennis",
        requires=("notities",),
        env=("notes_sync_rate_per_minute",),
    ),
    Plugin(
        "dataview",
        "Dataview-lite",
        "Dataview-blokken uit Obsidian (LIST, TABLE en TASK met FROM, WHERE, SORT, LIMIT) tonen in Notities; "
        "taken uit TASK vink je er meteen af, in de notitie waar ze staan. Uit = je ziet de broncode, "
        "zoals in Obsidian zonder de plugin.",
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "bases",
        "Obsidian Bases",
        "Bases uit Obsidian (```base-blokken en ingesloten .base-bestanden) tonen in Notities als tabel, "
        "alleen lezen: filters, formules, sorteren, groeperen en samenvattingen. Wat VaultX niet kent "
        "(bv. kaarten), staat er met een uitleg bij. Uit = je ziet de broncode of de bijlage.",
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "eigenschappen",
        "Eigenschappen bewerken",
        "Zoals Properties in Obsidian: boven een notitie een veld per eigenschap uit de frontmatter volgens "
        "het type (tekst, lijst, getal, vinkje, datum, datum en tijd, tags, aliassen), met de types uit "
        ".obsidian/types.json. Toevoegen en weghalen herschrijven enkel de regels van die eigenschap. "
        "Uit = de eigenschappen enkel tonen.",
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "notities-publiceren",
        "Notities publiceren",
        "Een notitie als alleen-lezen pagina via een geheime link, zoals Obsidian Publish: je browser zet de "
        "leesbare versie (titel, tekst en afbeeldingen) op de server, de notitie zelf blijft versleuteld. "
        "Links naar andere notities, bijlagen, eigenschappen en ||geheime|| stukken komen niet op de pagina. "
        "Bijwerken houdt dezelfde link; elke link verloopt (na een dag tot een jaar), kan je intrekken en "
        "komt in de auditlog; VaultX bewaart enkel een hash, dus je ziet de link één keer. Zoekmachines "
        "indexeren de pagina niet. Standaard uit: aan = iedereen met zo'n link leest die notitie.",
        "kennis",
        requires=("notities",),
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "dagnotitie",
        "Dagnotitie",
        "Zoals Daily notes in Obsidian: Vandaag in Notities opent de notitie van vandaag of maakt ze met een "
        "sjabloon, in een map en met een naam (formaat) naar keuze. VaultX gebruikt hetzelfde "
        "instellingenbestand als Obsidian (.obsidian/daily-notes.json, versleuteld), zodat VaultX, "
        "VaultX Sync en Obsidian dezelfde notitie maken. Kalender toont een maand met een stip bij elke dag "
        "met een dagnotitie, zoals de plugin Calendar. Uit = geen knop Vandaag en geen kalender.",
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "kanban",
        "Obsidian Kanban",
        "Kanban-borden uit Obsidian (een notitie met kanban-plugin in de eigenschappen) tonen in Notities "
        "als bord: kaarten verslepen, afvinken, toevoegen, bewerken en archiveren. VaultX schrijft dezelfde "
        "Markdown terug als de Kanban-plugin, zodat Obsidian het bord ongewijzigd opent. Uit = je ziet de "
        "Markdown, zoals in Obsidian zonder de plugin.",
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "excalidraw",
        "Obsidian Excalidraw",
        "Tekeningen van de Excalidraw-plugin van Obsidian (X.excalidraw.md en het oudere X.excalidraw) tonen "
        "in Notities, ook ingesloten als ![[X.excalidraw]] en op een canvas. Alleen lezen: de SVG of PNG die "
        "Obsidian Excalidraw zelf meebewaart (Auto-export), anders een eenvoudige eigen weergave van vormen, "
        "pijlen en tekst, met de teksten eronder. De tekenmodule laadt pas als een notitie een tekening "
        "toont. Uit = je ziet de Markdown, zoals in Obsidian zonder de plugin.",
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "links",
        "Links",
        "Bladwijzers en archief zoals Linkwarden (collecties, tags, leesbare versie, import), en pagina's "
        "bewaren vanuit VaultX Invuller (contextmenu of popupvenster).",
        "kennis",
        pages=("/links",),
    ),
    Plugin(
        "links-rss",
        "RSS-feeds in Links",
        "RSS- en Atom-feeds volgen zoals in Linkwarden: per collectie een of meer feeds. VaultX haalt ze elk "
        "uur op en zet nieuwe items als link met tag rss in die collectie, met de tekst uit de feed om in te "
        "zoeken (bij het volgen meteen de 5 nieuwste). Feeds als OPML importeren (mappen als subcollecties) "
        "en exporteren. Enkel publieke adressen of je eigen apps uit NPM; een beheerder mag ook een feed op "
        "het LAN volgen. Standaard uit: aan = VaultX haalt die feeds zelf op.",
        "kennis",
        requires=("links",),
        background=("RSS-feeds ophalen (elk uur)",),
        default_enabled=False,
    ),
    Plugin(
        "links-archief",
        "Leesbare kopie in Links",
        "Per link een leesbare kopie bewaren, zoals Linkwarden: Bewaren haalt de pagina op en houdt enkel "
        "de tekst van het artikel over (koppen, alinea's, lijsten, citaten, code, tabellen en links; geen "
        "scripts, stijlen, formulieren of afbeeldingen van buitenaf). Zo kan je ze lezen als de site weg "
        "is, en het zoekveld van Links vindt ook woorden uit die tekst. Hoogstens 2 MB per pagina. Nieuwe "
        "links automatisch bewaren kies je zelf (ook voor links uit RSS-feeds). Enkel publieke adressen of "
        "je eigen apps uit NPM; een beheerder mag ook een pagina op het LAN bewaren. Standaard uit: aan = "
        "VaultX haalt die pagina's zelf op.",
        "kennis",
        requires=("links",),
        background=("nieuwe links bewaren als je dat koos (elke minuut, hoogstens 20)",),
        default_enabled=False,
    ),
    Plugin(
        "links-controle",
        "Kapotte links vinden",
        "Eens per week kijkt VaultX na of elke link nog antwoordt, met dezelfde beveiligde fetch als de "
        "leesbare kopie, en toont in Links het filter Kapot: HTTP 404 of 410, een host die niet bestaat, of "
        "drie keer na elkaar onbereikbaar (na een mislukte poging de volgende dag opnieuw). Niets wordt "
        "vanzelf verwijderd; Opnieuw nakijken kan per link. Enkel publieke adressen of je eigen apps uit "
        "NPM; een link van een beheerder mag ook naar het LAN. Standaard uit: aan = VaultX bezoekt elke "
        "link zelf, en die sites zien het IP-adres van VaultX.",
        "kennis",
        requires=("links",),
        background=("links nakijken (elke minuut hoogstens 20, elke link eens per week)",),
        default_enabled=False,
    ),
    Plugin(
        "links-markeringen",
        "Markeringen in Links",
        "Tekst markeren in de leesbare kopie van een link, zoals de highlights van Linkwarden: selecteer "
        "een stuk, kies een kleur en schrijf er een notitie bij. Per link een lijst, en Markeringen in de "
        "zijbalk van Links zoekt in alle markeringen. Werkt met de leesbare kopieën uit een Linkwarden-"
        "import of van de plugin links-archief. Alles blijft in VaultX. Uit = geen markeringen tonen of "
        "maken (wat je markeerde, blijft bewaard).",
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-dubbels",
        "Dubbele links opruimen",
        "Dubbels in de zijbalk van Links toont de links die op hetzelfde adres uitkomen: zonder volgcodes "
        "(utm_, fbclid, ...), www., een / op het einde of het #-deel, en http en https gelijk. Per groep "
        "kies je welke link je houdt; Samenvoegen zet de tags, markeringen en leesbare kopieën van de andere "
        "erbij en verwijdert die. Handig na een paar imports. Alles blijft in VaultX.",
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-kaarten",
        "Kaartweergave in Links",
        "Links als kaarten in plaats van een lijst, zoals in Linkwarden: per link de voorbeeldafbeelding uit "
        "een Linkwarden-import, of de afbeelding van de pagina (og:image) die VaultX bij een nieuwe leesbare "
        "kopie mee bewaart als ook de plugin links-archief aan staat: hoogstens 512 KB, enkel PNG, JPEG of "
        "WebP, met dezelfde beveiligde fetch als de pictogrammen. Lijst of Kaarten onthoudt je browser. "
        "Uit = enkel de lijst, en VaultX haalt geen afbeeldingen van pagina's op.",
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-bestanden",
        "Bestanden bewaren in Links",
        "Een pdf of afbeelding (PNG, JPEG, WebP, GIF, tot 100 MB) opladen en bewaren als link zonder "
        "adres, zoals de opgeladen bestanden in Linkwarden: Link toevoegen > Bestand, of sleep het bestand "
        "op Links. De titel opent het bestand in de browser. De browser stuurt het in stukjes van 768 KB, "
        "dus de standaardlimiet van nginx volstaat. De import uit de Linkwarden-database neemt opgeladen "
        "bestanden dan ook mee. Alles blijft in VaultX. Uit = geen nieuwe bestanden; bewaarde bestanden "
        "blijven staan.",
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-leeslijst",
        "Leeslijst in Links",
        "Links op Later lezen zetten, zoals Pocket en Wallabag: Leeslijst in de zijbalk van Links toont wat "
        "je nog niet las (wat je het laatst erop zette eerst), en Gelezen wat je al las. Een link is ook "
        "vanzelf gelezen als je zijn leesbare kopie tot het einde leest. Ook in Selecteren, bij Link "
        "toevoegen en in Exporteren. Alles blijft in VaultX. Uit = geen leeslijst (wat erop staat, blijft "
        "bewaard).",
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-samenwerken",
        "Collecties delen met mensen in Links",
        "Een collectie delen met een gebruiker of een team van je organisatie, met Bekijken of Bewerken, "
        "zoals de leden van een collectie in Linkwarden. Het geldt ook voor de subcollecties. Wie een "
        "collectie gedeeld kreeg, ziet ze onder Gedeeld met mij in de zijbalk van Links; met Bewerken kan "
        "die er links toevoegen, wijzigen en verwijderen. Enkel de eigenaar wijzigt of verwijdert de "
        "collectie en deelt verder. Je leeslijst, vastgezette links en markeringen blijven van jou. Uit = "
        "wat gedeeld werd, ziet niemand nog (de leden blijven bewaard).",
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-linkwarden",
        "Linkwarden-extensie",
        "Bewaren in Links met de officiële browserextensie van Linkwarden (Chrome, Edge, Firefox, Safari): "
        "kies in de extensie de methode API Key, met als adres je VaultX gevolgd door /api/linkwarden en "
        "een sleutel die je maakt in Links > Linkwarden-extensie. VaultX spreekt het deel van de "
        "Linkwarden-API dat de extensie gebruikt: collecties en tags kiezen, een pagina bewaren (ook alle "
        "tabbladen of via het rechtermuismenu), zien of een pagina al bewaard is en een screenshot opladen. "
        "Een sleutel werkt enkel daarvoor, verloopt en is in te trekken. De gsm-app van Linkwarden is "
        "experimenteel: ze werkt nog niet met VaultX. Standaard uit: aan = een nieuwe manier om met een "
        "sleutel in Links te schrijven.",
        "kennis",
        requires=("links",),
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "links-delen",
        "Collecties delen in Links",
        "Een collectie delen via een geheime link, zoals de publieke collecties van Linkwarden: wie de link "
        "heeft, ziet zonder in te loggen de titels, adressen, beschrijvingen en tags van de links erin (en "
        "als je dat kiest ook van de subcollecties). Geen leesbare kopieën, geen tekst van de pagina's en "
        "niet wie deelde. Elke link verloopt (na een dag tot een jaar), kan je intrekken en komt in de "
        "auditlog; VaultX bewaart enkel een hash, dus je ziet de link één keer. Zoekmachines indexeren de "
        "pagina niet. Standaard uit: aan = iedereen met zo'n link leest die collectie.",
        "kennis",
        requires=("links",),
        default_enabled=False,
    ),
    Plugin(
        "config-backup",
        "Config-back-up",
        "Nachtelijke export van de configuratie van NPM en Authentik.",
        "beheer",
        pages=("/config-exports",),
        background=("nachtelijke config-export",),
        env=(
            "config_export_enabled",
            "config_export_hour",
            "config_export_keep",
        ),
    ),
    Plugin(
        "media-sync",
        "Sync met media",
        "Af en toe een versleutelde, alleen-lezen snapshot van kluizen en notities naar media; "
        "met viewer en terugzetten als VaultX kapot is.",
        "beheer",
        integration_groups=("media",),
        background=("snapshot naar media",),
        env=(
            "media_sync_url",
            "media_sync_token",
            "media_sync_passphrase",
            "media_sync_interval_hours",
            "media_sync_warn_mb",
            "media_sync_keep_last",
            "media_sync_keep_weekly",
            "media_sync_keep_monthly",
        ),
        experimental=True,
    ),
    Plugin(
        "verloopoverzicht",
        "Verloopoverzicht",
        "Alles wat verloopt op één pagina: certificaten (NPM en Authentik), het Authentik-token van VaultX, "
        "API-sleutels en kluisitems met een vervaldatum (veld vx:verloopt of een kaart). Herinneringen 30, 7 "
        "en 1 dag vooraf via ntfy, en Opgelost als het vernieuwd is (certificaten meldt ClusterForge). Van "
        "kluisitems kent de server enkel id en datum.",
        "beheer",
        pages=("/verloop",),
        background=("herinneringen over wat verloopt (elk uur)",),
    ),
    Plugin(
        "systeemstatus",
        "Systeemstatus",
        "Menu Systeemstatus (enkel instantiebeheerders): de controles van doctor in de webinterface "
        "(database, migraties, instellingen, Authentik, NPM, plugins, nodes, ...) met Opnieuw controleren, "
        "welke node welke commit draait, en na een update Nieuw in deze versie (de PR's uit CHANGELOG.md "
        "met wat je bij de update moet doen, ook als melding op het dashboard tot Gezien). Zonder SSH naar "
        "een node; ClusterForge gebruikt dezelfde controles via GET /api/v1/health/details, ook als deze "
        "plugin uit staat.",
        "beheer",
        pages=("/systeem",),
    ),
    Plugin(
        "updates",
        "Nieuwere versie",
        "Op Systeemstatus: staat er op GitHub een nieuwere VaultX dan wat hier draait? Met de PR's die er "
        "bij komen (uit de CHANGELOG.md van GitHub), hun migraties en wat je bij de update moet doen, en de "
        "commit om in ClusterForge te zetten. Ook welke versie van Authentik en Nginx Proxy Manager draait "
        "en of er een nieuwere is (Authentik zegt het zelf, anders de laatste release op GitHub). Enkel als "
        "een beheerder kijkt, een uur onthouden; GitHub plat = niets mis. Standaard uit: aan = VaultX vraagt "
        "dan GitHub, zonder iets mee te sturen.",
        "beheer",
        requires=("systeemstatus",),
        default_enabled=False,
        env=("updates_repo", "updates_branch"),
    ),
    Plugin(
        "over-updates",
        "Over & updates",
        "Menu Over & updates (enkel instantiebeheerders): versie, commit en builddatum, de releases op "
        "GitHub met hun release-notes (enkel na Controleren), de documentatie en de knoppen Sponsor on "
        "GitHub en Buy me a coffee (alles instelbaar). Zonder ClusterForge ook Nu bijwerken: back-up, "
        "update, healthcheck en automatisch terug als het misgaat (deploy/debian/selfupdate.sh). Met "
        "ClusterForge: Beheerd door ClusterForge, geen knop.",
        "beheer",
        pages=("/over",),
        integration_groups=("over",),
        env=(
            "releases_url",
            "docs_url",
            "sponsor_url",
            "coffee_url",
            "managed_by",
            "managed_url",
            "selfupdate_request_dir",
            "selfupdate_state_dir",
        ),
    ),
    Plugin(
        "dashboard-api",
        "Dashboard-API",
        "Leesbare cijfers voor je eigen dashboard (GET /api/v1/stats met een API-sleutel).",
        "beheer",
        env=("dashboard_origins",),
    ),
)

BY_KEY: dict[str, Plugin] = {p.key: p for p in PLUGINS}

DOCS_BEGIN = "<!-- plugins:begin (gegenereerd: python -m app.cli plugins-docs --write) -->"
DOCS_END = "<!-- plugins:end -->"


def docs_table() -> str:
    """De tabel in docs/plugins.md, gegenereerd uit PLUGINS (backlog 104; een test houdt ze gelijk)."""

    def cell(text: str) -> str:
        return text.replace("|", "\\|").replace("\n", " ")

    rows = [
        "| Sleutel | Naam | Wat | Hangt af van | Achtergrondtaken | Instellingen (env) |",
        "|---------|------|-----|--------------|------------------|--------------------|",
    ]
    from app.core.config import env_names

    for p in PLUGINS:
        env = [" / ".join(f"`{n}`" for n in env_names(name)) for name in p.env]
        env += [f"Integraties: *{g}*" for g in p.integration_groups]
        rows.append(
            "| "
            + " | ".join(
                [
                    f"`{p.key}`",
                    cell(p.name) + (" *(experimenteel)*" if p.experimental else ""),
                    cell(p.description),
                    ", ".join(f"`{r}`" for r in p.requires),
                    cell(", ".join(p.background)),
                    ", ".join(env),
                ]
            )
            + " |"
        )
    return "\n".join(rows)


def docs_replace(markdown: str) -> str:
    """``markdown`` met de tabel tussen DOCS_BEGIN en DOCS_END vervangen."""
    start = markdown.index(DOCS_BEGIN) + len(DOCS_BEGIN)
    end = markdown.index(DOCS_END)
    return markdown[:start] + "\n" + docs_table() + "\n" + markdown[end:]


CATEGORIES: dict[str, str] = {
    "kluis": "Kluis",
    "kennis": "Notities en links",
    "integratie": "Integraties",
    "beheer": "Beheer",
}


# --- stand per node (cache, zoals de integratie-instellingen) ---------------------------------

_db_states: dict[str, bool] = {}
_loaded_at = float("-inf")
_lock: asyncio.Lock | None = None


def _env_disabled(settings: Settings) -> set[str]:
    return {k.strip() for k in settings.plugins_disabled if k.strip()}


def source(settings: Settings, key: str) -> str:
    if key in _db_states:
        return "vaultx"
    return "env" if key in _env_disabled(settings) else "standaard"


def is_enabled(key: str, settings: Settings | None = None) -> bool:
    plugin = BY_KEY.get(key)
    if plugin is None:
        return False
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    if key in _db_states:
        own = _db_states[key]
    elif key in _env_disabled(settings):
        own = False
    else:
        own = plugin.default_enabled
    return own and all(is_enabled(r, settings) for r in plugin.requires)


def enabled_keys(settings: Settings | None = None) -> list[str]:
    return [p.key for p in PLUGINS if is_enabled(p.key, settings)]


async def load(db: AsyncSession) -> None:
    global _db_states, _loaded_at
    from app.models import PluginState

    rows = (await db.execute(select(PluginState))).scalars().all()
    _db_states = {r.key: r.enabled for r in rows if r.key in BY_KEY}
    _loaded_at = time.monotonic()


async def refresh(settings: Settings) -> None:
    """Opnieuw laden als het tijd is; een fout (bv. tabel bestaat nog niet tijdens een update)
    houdt niets tegen: dan geldt de vorige stand of de env-variabele."""
    global _lock, _loaded_at
    from app.core.db import get_sessionmaker

    if time.monotonic() - _loaded_at < settings.integration_refresh_seconds:
        return
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        if time.monotonic() - _loaded_at < settings.integration_refresh_seconds:
            return
        try:
            async with get_sessionmaker()() as db:
                await load(db)
        except Exception as exc:  # noqa: BLE001
            log.warning("Pluginstand niet geladen: %s", type(exc).__name__)
            _loaded_at = time.monotonic()


def reset_cache() -> None:
    """Voor tests: alles terug naar de env-variabele/standaard."""
    global _db_states, _loaded_at
    _db_states = {}
    _loaded_at = float("-inf")


def require(key: str) -> Callable[[], None]:
    """FastAPI-dependency: 404 op de routes van een uitgeschakelde plugin."""

    def _check() -> None:
        if not is_enabled(key):
            raise NotFoundError(f"Plugin '{BY_KEY[key].name}' staat uit (Instellingen > Plugins)")

    _check.__name__ = f"require_plugin_{key.replace('-', '_')}"
    return _check


async def skip_round(key: str, settings: Settings) -> bool:
    """Voor achtergrondtaken: True als deze ronde niets moet doen omdat de plugin uit staat."""
    await refresh(settings)
    return not is_enabled(key, settings)


# --- overzicht en wijzigen (beheerders) -------------------------------------------------------


def overview(settings: Settings) -> list[dict]:
    out = []
    for p in PLUGINS:
        own = _db_states.get(p.key, p.key not in _env_disabled(settings) and p.default_enabled)
        blocked = [r for r in p.requires if not is_enabled(r, settings)]
        out.append(
            {
                "key": p.key,
                "name": p.name,
                "description": p.description,
                "category": p.category,
                "category_label": CATEGORIES[p.category],
                "enabled": is_enabled(p.key, settings),
                "switched_on": own,
                "requires": list(p.requires),
                "blocked_by": blocked,
                "pages": list(p.pages),
                "integration_groups": list(p.integration_groups),
                "background": list(p.background),
                "experimental": p.experimental,
                "source": source(settings, p.key),
            }
        )
    return out


async def update(
    db: AsyncSession, settings: Settings, actor, user_id: UUID | None, changes: dict[str, bool | None]
) -> list[str]:  # type: ignore[no-untyped-def]
    """Plugins aan/uit zetten. None = terug naar de env-variabele/standaard."""
    from app.models import PluginState
    from app.services.audit import AuditService

    changed: list[str] = []
    for key, value in changes.items():
        if key not in BY_KEY:
            raise InvalidOperationError(f"Onbekende plugin: {key}")
        row = await db.get(PluginState, key)
        if value is None:
            if row is not None:
                await db.delete(row)
                changed.append(key)
            continue
        if not isinstance(value, bool):
            raise InvalidOperationError(f"{BY_KEY[key].name}: aan of uit")
        if row is None:
            db.add(
                PluginState(key=key, enabled=value, updated_at=datetime.now(UTC), updated_by_user_id=user_id)
            )
            changed.append(key)
        elif row.enabled != value:
            row.enabled = value
            row.updated_at = datetime.now(UTC)
            row.updated_by_user_id = user_id
            changed.append(key)
    if changed:
        await AuditService(db).record(
            "plugin.updated",
            actor,
            target_type="plugin",
            target_id=",".join(sorted(changed))[:64],
            details={k: changes[k] for k in sorted(changed)},
        )
    await db.commit()
    await load(db)
    return changed
