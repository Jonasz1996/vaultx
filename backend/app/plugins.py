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
from app.core.i18n import _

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
        "NPM connections, reading and managing proxy hosts, the catalog, header login, the "
        "maintenance page and the network switch assistant.",
        "integratie",
        pages=("/npm", "/catalog"),
        background=("NPM synchronization", "app monitoring"),
        env=(
            "npm_sync_interval_minutes",
            "app_check_interval_minutes",
            "npm_http_timeout_seconds",
        ),
    ),
    Plugin(
        "authentik",
        "Authentik automation",
        (
            "Protect apps with Authentik, automatic login (OIDC per app), teams as Authentik groups, "
            "access requests, the Access matrix, who has no second factor, My apps and Authentik events. "
            "Logging in to VaultX through Authentik does not depend on this plugin."
        ),
        "integratie",
        pages=("/toegang", "/mijn-apps"),
        integration_groups=("authentik",),
        background=("expiring temporary access",),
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
        "Invite through Authentik",
        (
            "Invite someone to a team or an organization: VaultX creates an invitation in Authentik "
            "(single use, with an expiry date). Whoever opens the link creates their own Authentik "
            "account and is in the team's group right away. Needed: the VaultX enrollment flow in "
            "Authentik (a blueprint you import once) and the role VaultX uitnodigen for the token. "
            "VaultX shows the link once and never stores, logs or reports it."
        ),
        "integratie",
        requires=("authentik",),
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "ldap",
        "LDAP outpost",
        "Set up and monitor the Authentik LDAP outpost, LDAP login and the MFA step on the outpost.",
        "integratie",
        requires=("authentik",),
        background=("monitoring the LDAP outpost",),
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
        "SSO migration",
        (
            "Move your apps to Authentik one by one, with break-glass accounts, a dry run and rollback, "
            "and a cleanup list for Authentik."
        ),
        "integratie",
        pages=("/sso/migratie",),
        requires=("npm", "authentik"),
    ),
    Plugin(
        "sso-beheer",
        "SSO overview",
        (
            "Menu SSO > Overview: all apps with their real state from Authentik (method, provider, "
            "groups, does it work), the account VaultX Invuller fills in (also for apps without SSO, "
            "such as NPM) and the emergency login; change settings in Authentik with a preview first. "
            "Authentik does the SSO itself; nothing changes in the apps."
        ),
        "integratie",
        pages=("/sso",),
        requires=("sso-migratie",),
    ),
    Plugin(
        "sso-plugins",
        "SSO plugins",
        (
            "Keep your own SSO scripts per app (for example the Authentik button for OPNsense) and roll "
            "them out over SSH; you type the SSH password for each rollout and it is never stored."
        ),
        "integratie",
        pages=("/sso/plugins",),
        background=("daily check of the rolled-out SSO plugins",),
        env=("sso_plugins_check_hours",),
        experimental=True,
    ),
    Plugin(
        "ntfy",
        "Notifications (ntfy)",
        (
            "Notifications to your phone through ntfy (your own server, set in Integrations; topic "
            "vaultx by default): only VaultX's own functional notifications (logins from outside, new "
            "devices, locked accounts, emergency access, leaked passwords, sync with media, SSO plugins, "
            "apps no longer behind Authentik, full exports), each with a fixed problem ID and Resolved "
            "with the same ID; infrastructure (service down, backups, certificates) is reported by "
            "ClusterForge. A fixed priority table 1-5. The same notification at most once an hour, never "
            "secrets or personal data; ntfy being down delays nothing."
        ),
        "integratie",
        integration_groups=("ntfy",),
        background=("retrying notifications and watching the dashboard",),
        env=("ntfy_url", "ntfy_token", "ntfy_topic", "ntfy_min_priority", "ntfy_exports", "ntfy_infra"),
    ),
    Plugin(
        "app-inventaris",
        "Apps in the vault",
        "Which self-hosted apps (for example passed on by ClusterForge) don't have a vault item yet.",
        "kluis",
    ),
    Plugin(
        "invuller",
        "VaultX Invuller",
        (
            "Unlock with Authentik on a linked device, insight into automatic filling and the Browser "
            "extensions menu (downloads for Chrome/Edge and Firefox, version per browser)."
        ),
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
        "Install as an app",
        (
            "The browser can install VaultX as an app (its own window and an icon on your home screen or "
            "desktop), after logging in, from the browser's menu. On Android VaultX then appears under "
            "Share (with Links on): a shared page opens Add link in Links with the address and title "
            "already filled in (you save it yourself). No service worker: nothing is stored offline. Off "
            "= no longer installable; an installed app simply stays the web interface."
        ),
        "kluis",
    ),
    Plugin(
        "vaultx-profiel",
        "VaultX profile",
        (
            "VaultX Invuller syncs your bookmarks (bar and folders) and the extension's settings between "
            "your browsers, with VaultX as the source. End-to-end encrypted with your vault key; the "
            "server only sees an encrypted blob. The latest versions are kept so you can restore them. "
            "Switch it on per browser in the extension's window."
        ),
        "kluis",
        env=("profile_keep", "profile_max_kb"),
    ),
    Plugin(
        "passkeys",
        "Passkeys",
        (
            "Passkeys (FIDO2) that the Bitwarden apps store in your vault: show and delete them in the "
            "web vault, include them in the emergency kit, and sign in with a passkey from the vault "
            "through VaultX Invuller. The key stays end-to-end encrypted; only the browser signs."
        ),
        "kluis",
    ),
    Plugin(
        "verificatiecodes",
        "Verification codes",
        (
            "One overview in the web vault with the current verification code (TOTP) of every item, with "
            "the seconds left, search and copy with one click, like Verification codes in the Bitwarden "
            "mobile app. Off = the code is still shown with each item."
        ),
        "kluis",
    ),
    Plugin(
        "gebruikersnamen",
        "Generate usernames",
        (
            "A Generate button next to Username in the web vault editor, like Bitwarden's username "
            "generator: a random word (with numbers), a plus-addressed e-mail (you+k3x9q2ma@domain) or a "
            "catch-all address (k3x9q2ma@yourdomain), with 8 random characters or the item's website in "
            "it. Everything happens in the browser; VaultX sends nothing out and only your choice is "
            "kept in this browser. Off = a plain Username field."
        ),
        "kluis",
    ),
    Plugin(
        "domeinen",
        "Equivalent domains",
        (
            "Your own groups of domains or IP addresses that count as one site when filling, like "
            "Bitwarden's domain rules (for example example.com and 192.168.1.10): managed in My vault, "
            "sent to the Bitwarden apps when they sync and used by VaultX Invuller. Off = no groups "
            "(they are kept)."
        ),
        "kluis",
    ),
    Plugin(
        "ssh-kluis",
        "SSH vault",
        (
            "SSH keys as vault items: create a new key in the web vault (Ed25519 or RSA), get the public "
            "key and fingerprint from a pasted private key, link the key to the logins of the servers it "
            "is on, and vaultx-ssh-agent: ssh and git use the keys without them touching the disk. Off = "
            "SSH items stay visible, as in Bitwarden, and the agent stops."
        ),
        "kluis",
    ),
    Plugin(
        "push",
        "Push notifications on phones",
        (
            "The Bitwarden apps on Android and iPhone hear about a change right away, through "
            "Bitwarden's push relay (US or EU) with a free installation id and key from "
            "bitwarden.com/host. Only random ids, the kind of change and the app's push token go to "
            "Bitwarden, never names or content. Off by default. Off = nothing goes to Bitwarden and the "
            "apps sync as before."
        ),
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
        "Bitwarden apps through Authentik",
        (
            "Single sign-on (SSO) in the Bitwarden apps: the extension, the desktop app, the CLI and the "
            "mobile apps sign in through Authentik instead of with the master password; then you unlock "
            "the vault with your master password. Only for an Authentik account linked to a VaultX "
            "account with a vault (never a new account); the vault's second step still applies. Nothing "
            "changes in Authentik. Off by default. Off = only e-mail and master password, as before "
            "(that keeps working with the plugin on too)."
        ),
        "kluis",
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "inloggen-met-apparaat",
        "Log in with device",
        (
            "Like Bitwarden: on a device where you signed in before, sign in without the master "
            "password. A device where you are already signed in (the web vault, the extension, the "
            "desktop app or your phone) shows the request with the device, IP address, time and "
            "fingerprint phrase, and approves or denies it. The user key goes encrypted to the new "
            "device; VaultX never sees it. Valid for 15 minutes, usable once; the vault's second step "
            "still applies. Off by default. Off = the apps don't show the button."
        ),
        "kluis",
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "kluis-passkey",
        "Unlock the vault with a passkey",
        (
            "Like Log in with passkey in Bitwarden: a passkey with PRF (a YubiKey 5, Google Password "
            "Manager on Android, iCloud Keychain, Windows Hello on Windows 11) unlocks the web vault, "
            "Notes and the Configs vault without the master password. Linking asks for your master "
            "password and, if it is on, the vault's second step; unlocking asks for your VaultX session "
            "and the passkey with a PIN or biometrics. The browser wraps the vault key with a secret "
            "only the passkey knows; VaultX cannot open it. Only works on VaultX's domain name. Changing "
            "the master password removes the passkeys. Off by default. Off = only the master password, "
            "as before (that always keeps working)."
        ),
        "kluis",
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "gedeelde-kluizen",
        "Shared vaults",
        (
            "Share vaults with your organization like Bitwarden organizations (collections, permissions "
            "per person or team). Off = the Bitwarden apps and the web vault only see your own items; "
            "nothing is deleted."
        ),
        "kluis",
    ),
    Plugin(
        "sends",
        "Send",
        (
            "Share text, files and vault items safely with a link, also one-time (also from the "
            "Bitwarden apps)."
        ),
        "kluis",
    ),
    Plugin(
        "noodtoegang",
        "Emergency access",
        "A trusted person gets access to your vault after a waiting period.",
        "kluis",
    ),
    Plugin(
        "kluis-export",
        "Export and import with attachments",
        (
            "Export your vault in the web vault as a .zip with attachments (like Bitwarden) or as .json, "
            "with or without a password, and import such an export (also a Bitwarden export) again, "
            "attachments included. Everything happens in your browser; the server sees nothing "
            "unencrypted."
        ),
        "kluis",
    ),
    Plugin(
        "sleutelrotatie",
        "Replace your vault key",
        (
            "When you change your master password, also replace your vault's encryption key, like "
            "Bitwarden: the browser encrypts everything again (items, notes, Configs vault, Sends, "
            "emergency access, ...) and VaultX replaces it in one go, with a backup for 7 days to undo "
            "it. Off = only change the master password."
        ),
        "kluis",
    ),
    Plugin(
        "wachtwoordgezondheid",
        "Password health",
        (
            "Weak, reused and leaked passwords (Have I Been Pwned with k-anonymity), checked daily, per "
            "app and with a notification for a new leak."
        ),
        "kluis",
        integration_groups=("hibp",),
        env=("hibp_enabled",),
    ),
    Plugin(
        "tweestap-mogelijk",
        "Where can two-step login be turned on?",
        (
            "In the web vault under Health: logins without a TOTP key on a site that offers two-step "
            "login with an authenticator app, with a link to that site's guide (like Inactive two-step "
            "login in Bitwarden). The list comes from 2FA Directory: VaultX fetches it at most once a "
            "week, only when someone looks. Your browser compares it with your vault; VaultX doesn't see "
            "which sites are in it. Off by default: on = VaultX asks 2FA Directory for the list itself."
        ),
        "kluis",
        default_enabled=False,
    ),
    Plugin(
        "rotatie",
        "Rotate passwords",
        "Replace passwords through the app's API (Proxmox, NPM, OPNsense).",
        "kluis",
    ),
    Plugin(
        "notities",
        "Notes",
        "Encrypted notes like Obsidian: links, backlinks, graph, canvas, tasks, attachments.",
        "kennis",
        pages=("/notes",),
        env=(
            "vault_note_file_max_mb",
            "vault_note_storage_mb",
        ),
    ),
    Plugin(
        "configs-kluis",
        "Configs vault",
        (
            "A separate, end-to-end encrypted vault for configs, scripts, text files and templates: "
            "folders and subfolders, search in all files, syntax colors, versions with compare, import a "
            "whole folder and export everything as a zip."
        ),
        "kennis",
        pages=("/configs",),
    ),
    Plugin(
        "obsidian-sync",
        "Obsidian (VaultX Sync)",
        (
            "Download the Obsidian plugin VaultX Sync (or the vaultx-notes command for a plain folder) "
            "and sync your notes end-to-end encrypted with an Obsidian vault. Off = the notes API no "
            "longer accepts tokens from VaultX Sync or vaultx-notes."
        ),
        "kennis",
        requires=("notities",),
        env=("notes_sync_rate_per_minute",),
    ),
    Plugin(
        "dataview",
        "Dataview lite",
        (
            "Show Dataview blocks from Obsidian (LIST, TABLE and TASK with FROM, WHERE, SORT, LIMIT) in "
            "Notes; tick off tasks from TASK right there, in the note where they are. Off = you see the "
            "source, as in Obsidian without the plugin."
        ),
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "bases",
        "Obsidian Bases",
        (
            "Show Bases from Obsidian (```base blocks and embedded .base files) in Notes as a table, "
            "read-only: filters, formulas, sorting, grouping and summaries. What VaultX doesn't know "
            "(for example maps) is shown with an explanation. Off = you see the source or the attachment."
        ),
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "eigenschappen",
        "Edit properties",
        (
            "Like Properties in Obsidian: above a note, a field per frontmatter property according to "
            "its type (text, list, number, checkbox, date, date and time, tags, aliases), with the types "
            "from .obsidian/types.json. Adding and removing only rewrite the lines of that property. Off "
            "= the properties are only shown."
        ),
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "notities-publiceren",
        "Publish notes",
        (
            "A note as a read-only page through a secret link, like Obsidian Publish: your browser puts "
            "the readable version (title, text and images) on the server; the note itself stays "
            "encrypted. Links to other notes, attachments, properties and ||secret|| parts don't appear "
            "on the page. Updating keeps the same link; every link expires (after a day up to a year), "
            "can be revoked and is recorded in the audit log; VaultX only stores a hash, so you see the "
            "link once. Search engines don't index the page. Off by default: on = anyone with such a "
            "link can read that note."
        ),
        "kennis",
        requires=("notities",),
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "dagnotitie",
        "Daily note",
        (
            "Like Daily notes in Obsidian: Today in Notes opens today's note or creates it from a "
            "template, in a folder and with a name (format) of your choice. VaultX uses the same "
            "settings file as Obsidian (.obsidian/daily-notes.json, encrypted), so VaultX, VaultX Sync "
            "and Obsidian create the same note. Calendar shows a month with a dot on every day that has "
            "a daily note, like the Calendar plugin. Off = no Today button and no calendar."
        ),
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "kanban",
        "Obsidian Kanban",
        (
            "Show Kanban boards from Obsidian (a note with kanban-plugin in its properties) in Notes as "
            "a board: drag, tick off, add, edit and archive cards. VaultX writes back the same Markdown "
            "as the Kanban plugin, so Obsidian opens the board unchanged. Off = you see the Markdown, as "
            "in Obsidian without the plugin."
        ),
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "excalidraw",
        "Obsidian Excalidraw",
        (
            "Show drawings from Obsidian's Excalidraw plugin (X.excalidraw.md and the older "
            "X.excalidraw) in Notes, also embedded as ![[X.excalidraw]] and on a canvas. Read-only: the "
            "SVG or PNG that Obsidian Excalidraw saves along with it (Auto-export), otherwise a simple "
            "rendering of shapes, arrows and text, with the texts below. The drawing module only loads "
            "when a note shows a drawing. Off = you see the Markdown, as in Obsidian without the plugin."
        ),
        "kennis",
        requires=("notities",),
    ),
    Plugin(
        "links",
        "Links",
        "Bookmarks and archive like Linkwarden (collections, tags, readable version, import), and "
        "saving pages from VaultX Invuller (context menu or popup).",
        "kennis",
        pages=("/links",),
    ),
    Plugin(
        "links-rss",
        "RSS feeds in Links",
        (
            "Follow RSS and Atom feeds like in Linkwarden: one or more feeds per collection. VaultX "
            "fetches them every hour and adds new items as links tagged rss in that collection, with the "
            "text from the feed to search in (the 5 newest right away when you follow). Import feeds as "
            "OPML (folders become subcollections) and export them. Only public addresses or your own "
            "apps from NPM; an administrator may also follow a feed on the LAN. Off by default: on = "
            "VaultX fetches those feeds itself."
        ),
        "kennis",
        requires=("links",),
        background=("fetching RSS feeds (every hour)",),
        default_enabled=False,
    ),
    Plugin(
        "links-archief",
        "Readable copy in Links",
        (
            "Keep a readable copy per link, like Linkwarden: Save fetches the page and keeps only the "
            "text of the article (headings, paragraphs, lists, quotes, code, tables and links; no "
            "scripts, styles, forms or external images). So you can read it when the site is gone, and "
            "the Links search also finds words from that text. At most 2 MB per page. You choose whether "
            "new links are saved automatically (also for links from RSS feeds). Only public addresses or "
            "your own apps from NPM; an administrator may also save a page on the LAN. Off by default: "
            "on = VaultX fetches those pages itself."
        ),
        "kennis",
        requires=("links",),
        background=("saving new links if you chose that (every minute, at most 20)",),
        default_enabled=False,
    ),
    Plugin(
        "links-controle",
        "Find broken links",
        (
            "Once a week VaultX checks whether every link still answers, with the same secured fetch as "
            "the readable copy, and shows the Broken filter in Links: HTTP 404 or 410, a host that "
            "doesn't exist, or unreachable three times in a row (after a failed attempt, again the next "
            "day). Nothing is deleted automatically; Check again works per link. Only public addresses "
            "or your own apps from NPM; an administrator's link may also point to the LAN. Off by "
            "default: on = VaultX visits every link itself, and those sites see the IP address of VaultX."
        ),
        "kennis",
        requires=("links",),
        background=("checking links (at most 20 a minute, each link once a week)",),
        default_enabled=False,
    ),
    Plugin(
        "links-markeringen",
        "Highlights in Links",
        (
            "Highlight text in the readable copy of a link, like the highlights in Linkwarden: select a "
            "part, pick a color and add a note. A list per link, and Highlights in the Links sidebar "
            "searches all highlights. Works with the readable copies from a Linkwarden import or from "
            "the plugin links-archief. Everything stays in VaultX. Off = no highlights shown or made "
            "(what you highlighted is kept)."
        ),
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-dubbels",
        "Clean up duplicate links",
        (
            "Duplicates in the Links sidebar shows the links that end up at the same address: without "
            "tracking codes (utm_, fbclid, ...), www., a trailing / or the # part, and with http and "
            "https treated alike. Per group you choose which link to keep; Merge adds the tags, "
            "highlights and readable copies of the others and deletes them. Handy after a few imports. "
            "Everything stays in VaultX."
        ),
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-kaarten",
        "Card view in Links",
        (
            "Links as cards instead of a list, like in Linkwarden: per link the preview image from a "
            "Linkwarden import, or the image of the page (og:image) that VaultX keeps with a new "
            "readable copy when the plugin links-archief is on too: at most 512 KB, only PNG, JPEG or "
            "WebP, with the same secured fetch as the icons. Your browser remembers List or Cards. Off = "
            "only the list, and VaultX fetches no images of pages."
        ),
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-bestanden",
        "Store files in Links",
        (
            "Upload a PDF or image (PNG, JPEG, WebP, GIF, up to 100 MB) and keep it as a link without an "
            "address, like the uploaded files in Linkwarden: Add link > File, or drop the file on Links. "
            "The title opens the file in the browser. The browser sends it in chunks of 768 KB, so the "
            "default nginx limit is enough. The import from the Linkwarden database then also brings "
            "uploaded files along. Everything stays in VaultX. Off = no new files; stored files stay."
        ),
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-leeslijst",
        "Reading list in Links",
        (
            "Put links on Read later, like Pocket and Wallabag: Reading list in the Links sidebar shows "
            "what you haven't read yet (latest added first), and Read what you already read. A link is "
            "also marked read when you read its readable copy to the end. Also in Select, Add link and "
            "Export. Everything stays in VaultX. Off = no reading list (what is on it is kept)."
        ),
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-bladwijzerbalk",
        "Bookmarks bar in Links",
        (
            "VaultX Invuller keeps your browser's bookmarks bar in sync with a collection in Links, both "
            "ways: a folder on the bar is a subcollection, a bookmark a link, in the same order. What you"
            " add, rename, move or delete on the bar is in Links within a minute, and what you change in "
            "Links is on the bar of every browser at its next round. Tags, readable copies and highlights"
            " stay with a link. Switch it on per browser in the extension's window. Unlike the VaultX "
            "profile, the bar is not end-to-end encrypted: like the rest of Links, the server can read "
            "the addresses."
        ),
        "kennis",
        requires=("links",),
        experimental=True,
    ),
    Plugin(
        "links-samenwerken",
        "Share collections with people in Links",
        (
            "Share a collection with a user or a team of your organization, with View or Edit, like the "
            "members of a collection in Linkwarden. It also applies to the subcollections. Whoever got a "
            "collection shared sees it under Shared with me in the Links sidebar; with Edit they can "
            "add, change and delete links in it. Only the owner changes or deletes the collection and "
            "shares it further. Your reading list, pinned links and highlights stay yours. Off = nobody "
            "sees what was shared any more (the members are kept)."
        ),
        "kennis",
        requires=("links",),
    ),
    Plugin(
        "links-linkwarden",
        "Linkwarden extension",
        (
            "Save to Links with the official Linkwarden browser extension (Chrome, Edge, Firefox, "
            "Safari): in the extension choose the API Key method, with your VaultX address followed by "
            "/api/linkwarden and a key you create in Links > Linkwarden extension. VaultX speaks the "
            "part of the Linkwarden API the extension uses: choose collections and tags, save a page "
            "(also all tabs or through the right-click menu), see whether a page is already saved and "
            "upload a screenshot. A key only works for that, expires and can be revoked. The Linkwarden "
            "mobile app is experimental: it doesn't work with VaultX yet. Off by default: on = a new way "
            "to write to Links with a key."
        ),
        "kennis",
        requires=("links",),
        default_enabled=False,
        experimental=True,
    ),
    Plugin(
        "links-delen",
        "Share collections in Links",
        (
            "Share a collection through a secret link, like the public collections in Linkwarden: "
            "whoever has the link sees, without logging in, the titles, addresses, descriptions and tags "
            "of its links (and, if you choose, those of the subcollections). No readable copies, no text "
            "of the pages and not who shared it. Every link expires (after a day up to a year), can be "
            "revoked and is recorded in the audit log; VaultX only stores a hash, so you see the link "
            "once. Search engines don't index the page. Off by default: on = anyone with such a link can "
            "read that collection."
        ),
        "kennis",
        requires=("links",),
        default_enabled=False,
    ),
    Plugin(
        "config-backup",
        "Config backup",
        "Nightly export of the NPM and Authentik configuration.",
        "beheer",
        pages=("/config-exports",),
        background=("nightly config export",),
        env=(
            "config_export_enabled",
            "config_export_hour",
            "config_export_keep",
        ),
    ),
    Plugin(
        "media-sync",
        "Sync with media",
        (
            "Now and then an encrypted, read-only snapshot of vaults and notes to media; with a viewer "
            "and restore if VaultX is broken."
        ),
        "beheer",
        integration_groups=("media",),
        background=("snapshot to media",),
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
        "Expiry overview",
        (
            "Everything that expires on one page: certificates (NPM and Authentik), the Authentik token "
            "of VaultX, API keys and vault items with an expiry date (field vx:verloopt or a card). "
            "Reminders 30, 7 and 1 day ahead through ntfy, and Resolved once it is renewed (certificates "
            "are reported by ClusterForge). Of vault items the server only knows the id and the date."
        ),
        "beheer",
        pages=("/verloop",),
        background=("reminders about what expires (every hour)",),
    ),
    Plugin(
        "systeemstatus",
        "System status",
        (
            "Menu System status (instance administrators only): the doctor checks in the web interface "
            "(database, migrations, settings, Authentik, NPM, plugins, nodes, ...) with Check again, "
            "which node runs which commit, and after an update What's new in this version (the PRs from "
            "CHANGELOG.md with what to do on update, also as a notice on the dashboard until Seen). No "
            "SSH to a node needed; ClusterForge uses the same checks through GET /api/v1/health/details, "
            "also when this plugin is off."
        ),
        "beheer",
        pages=("/systeem",),
    ),
    Plugin(
        "updates",
        "Newer version",
        (
            "On System status: is there a newer VaultX on GitHub than what runs here? With the PRs it "
            "brings (from CHANGELOG.md on GitHub), their migrations and what to do on update, and the "
            "commit to set in ClusterForge. Also which version of Authentik and Nginx Proxy Manager runs "
            "and whether there is a newer one (Authentik says so itself, otherwise the latest release on "
            "GitHub). Only when an administrator looks, remembered for an hour; GitHub down = nothing "
            "wrong. Off by default: on = VaultX asks GitHub, without sending anything along."
        ),
        "beheer",
        requires=("systeemstatus",),
        default_enabled=False,
        env=("updates_repo", "updates_branch"),
    ),
    Plugin(
        "over-updates",
        "About & updates",
        (
            "Menu About & updates (instance administrators only): version, commit and build date, the "
            "releases on GitHub with their release notes (only after Check), the documentation and the "
            "buttons Sponsor on GitHub and Buy me a coffee (all configurable). Without ClusterForge also "
            "Update now: backup, update, health check and automatic rollback if it goes wrong "
            "(deploy/debian/selfupdate.sh). With ClusterForge: Managed by ClusterForge, no button."
        ),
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
        "crashrapporten",
        "Crash reports",
        (
            "Errors VaultX did not catch, in the server (a 500 in the API) and in the browser, on About & "
            "updates: how often, where and the stack, to export or report as a bug on GitHub. No request "
            "bodies, cookies, headers or query strings; text that looks like an e-mail address, token or "
            "key is removed before it is stored. At most 500 reports. Off: nothing is recorded."
        ),
        "beheer",
        requires=("over-updates",),
        default_enabled=False,
    ),
    Plugin(
        "dashboard-api",
        "Dashboard API",
        "Readable numbers for your own dashboard (GET /api/v1/stats with an API key).",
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
        "| Key | Name | What | Depends on | Background tasks | Settings (env) |",
        "|---------|------|-----|--------------|------------------|--------------------|",
    ]
    from app.core.config import env_names

    for p in PLUGINS:
        env = [" / ".join(f"`{n}`" for n in env_names(name)) for name in p.env]
        env += [f"Integrations: *{g}*" for g in p.integration_groups]
        rows.append(
            "| "
            + " | ".join(
                [
                    f"`{p.key}`",
                    cell(p.name) + (" *(experimental)*" if p.experimental else ""),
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
    "kluis": "Vault",
    "kennis": "Notes and links",
    "integratie": "Integrations",
    "beheer": "Administration",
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
            log.warning("Plugin state not loaded: %s", type(exc).__name__)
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
            raise NotFoundError(_("Plugin '{name}' is off (Settings > Plugins)", name=_(BY_KEY[key].name)))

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
            raise InvalidOperationError(_("Unknown plugin: {key}", key=key))
        row = await db.get(PluginState, key)
        if value is None:
            if row is not None:
                await db.delete(row)
                changed.append(key)
            continue
        if not isinstance(value, bool):
            raise InvalidOperationError(_("{name}: on or off", name=BY_KEY[key].name))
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
