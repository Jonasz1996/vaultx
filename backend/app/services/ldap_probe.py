"""Een LDAP-bind en -zoekopdracht tegen de LDAP-outpost van Authentik (testknop en login).

Blokkerend (ldap3); de service roept het aan via asyncio.to_thread. Tests geven een eigen
connection factory mee (ldap3 MOCK_SYNC), zodat er geen echte LDAP-server nodig is.
"""

from __future__ import annotations

import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from ldap3 import ALL_ATTRIBUTES, NONE, SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

from app.core.i18n import _

TIMEOUT = 8

# (url, verify_tls, bind_dn, password) -> een verbonden, nog niet gebonden Connection.
ConnectionFactory = Callable[[str, bool, str, str], Connection]


def default_connection(url: str, verify_tls: bool, bind_dn: str, password: str) -> Connection:
    parts = urlsplit(url)
    use_ssl = parts.scheme == "ldaps"
    tls = Tls(validate=ssl.CERT_REQUIRED if verify_tls else ssl.CERT_NONE) if use_ssl else None
    server = Server(
        parts.hostname or "",
        port=parts.port or (636 if use_ssl else 389),
        use_ssl=use_ssl,
        tls=tls,
        get_info=NONE,
        connect_timeout=TIMEOUT,
    )
    return Connection(
        server, user=bind_dn, password=password, receive_timeout=TIMEOUT, raise_exceptions=False
    )


def valid_ldap_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018
    except ValueError:
        return False
    return parts.scheme in ("ldap", "ldaps") and bool(parts.hostname) and parts.path in ("", "/")


@dataclass(slots=True)
class LdapResult:
    ok: bool
    message: str
    users: int = 0
    groups: int = 0
    sample_users: list[str] = field(default_factory=list)
    sample_groups: list[str] = field(default_factory=list)
    user_ok: bool | None = None
    user_message: str | None = None
    entry: dict[str, Any] | None = None
    # Backlog 189: het bind-account kon binden, ook als het daarna niets ziet (ok is dan False).
    bound: bool = False


def _first(values: Any) -> str | None:
    if isinstance(values, list):
        return str(values[0]) if values else None
    return str(values) if values not in (None, "") else None


def user_dn(username: str, base_dn: str) -> str:
    from ldap3.utils.dn import escape_rdn

    return f"cn={escape_rdn(username)},ou=users,{base_dn}"


def bind_test(
    factory: ConnectionFactory,
    url: str,
    verify_tls: bool,
    bind_dn: str,
    password: str,
    base_dn: str,
    username: str | None = None,
    user_password: str | None = None,
) -> LdapResult:
    """Bind als het bind-account, tel gebruikers en groepen, en test optioneel een gebruiker."""
    try:
        conn = factory(url, verify_tls, bind_dn, password)
        if not conn.bind():
            desc = (conn.result or {}).get("description") or _("bind refused")
            return LdapResult(False, _("Bind as {bind_dn} refused ({desc}).", bind_dn=bind_dn, desc=desc))
        try:
            conn.search(
                f"ou=users,{base_dn}", "(objectClass=user)", SUBTREE, attributes=["cn"], size_limit=500
            )
            users = [
                _first(e["attributes"].get("cn")) or e["dn"]
                for e in conn.response or []
                if e.get("type") == "searchResEntry"
            ]
            conn.search(
                f"ou=groups,{base_dn}", "(objectClass=group)", SUBTREE, attributes=["cn"], size_limit=500
            )
            groups = [
                _first(e["attributes"].get("cn")) or e["dn"]
                for e in conn.response or []
                if e.get("type") == "searchResEntry"
            ]
        finally:
            conn.unbind()
    except LDAPException as exc:
        return LdapResult(
            False,
            _(
                "LDAP outpost not reachable on {url}: {name__}: {exc}",
                url=url,
                name__=exc.__class__.__name__,
                exc=exc,
            )[:500],
        )
    except OSError as exc:
        return LdapResult(False, _("LDAP outpost not reachable on {url}: {exc}", url=url, exc=exc)[:500])
    res = LdapResult(
        True,
        _("Bind succeeded; {value} users and {value2} groups visible.", value=len(users), value2=len(groups)),
        users=len(users),
        groups=len(groups),
        sample_users=sorted(u for u in users if u)[:10],
        sample_groups=sorted(g for g in groups if g)[:10],
        bound=True,
    )
    if not users:
        res.ok = False
        res.message = _(
            "Bind succeeded, but the bind account sees no users. Does it have the search rights on "
            "the LDAP provider?"
        )
    if username:
        ok, msg, entry = user_bind(factory, url, verify_tls, base_dn, username, user_password or "")
        res.user_ok, res.user_message, res.entry = ok, msg, entry
    return res


@dataclass(slots=True)
class BindOutcome:
    status: str  # ok | refused | down
    message: str
    entry: dict[str, Any] | None = None


def login_bind(
    factory: ConnectionFactory, url: str, verify_tls: bool, base_dn: str, username: str, password: str
) -> BindOutcome:
    """Bind als een gewone gebruiker en lees zijn eigen gegevens (mail, naam, groepen, uid).

    Een gebruiker zonder zoekrechten ziet in de Authentik-outpost enkel zichzelf; dat volstaat.
    """
    if not password:
        return BindOutcome("refused", _("No password given."))
    dn = user_dn(username, base_dn)
    try:
        conn = factory(url, verify_tls, dn, password)
        if not conn.bind():
            return BindOutcome("refused", _("Signing in as {username} refused.", username=username))
        try:
            flt = f"(&(objectClass=user)(cn={escape_filter_chars(username)}))"
            conn.search(f"ou=users,{base_dn}", flt, SUBTREE, attributes=ALL_ATTRIBUTES, size_limit=2)
            entries = [e for e in conn.response or [] if e.get("type") == "searchResEntry"]
        finally:
            conn.unbind()
    except (LDAPException, OSError) as exc:
        return BindOutcome("down", _("LDAP outpost not reachable: {exc}", exc=exc)[:300])
    entry = dict(entries[0]["attributes"]) if entries else {}
    return BindOutcome("ok", _("{username} can sign in through LDAP.", username=username), entry)


def find_username(
    factory: ConnectionFactory,
    url: str,
    verify_tls: bool,
    base_dn: str,
    bind_dn: str,
    password: str,
    mail: str,
) -> str | None:
    """Gebruikersnaam (cn) bij een e-mailadres, met het bind-account. None als er niet precies één is."""
    try:
        conn = factory(url, verify_tls, bind_dn, password)
        if not conn.bind():
            return None
        try:
            flt = f"(&(objectClass=user)(mail={escape_filter_chars(mail)}))"
            conn.search(f"ou=users,{base_dn}", flt, SUBTREE, attributes=["cn"], size_limit=2)
            found = [
                _first(e["attributes"].get("cn"))
                for e in conn.response or []
                if e.get("type") == "searchResEntry"
            ]
        finally:
            conn.unbind()
    except (LDAPException, OSError):
        return None
    return found[0] if len(found) == 1 else None


def reachable(factory: ConnectionFactory, url: str, verify_tls: bool) -> tuple[bool, str]:
    """Antwoordt de outpost (verbinding en, bij ldaps://, TLS), zonder te binden? Voor ``doctor`` als er
    geen bind-account is (backlog 189)."""
    try:
        conn = factory(url, verify_tls, "", "")
        try:
            conn.open()
        finally:
            conn.unbind()
    except (LDAPException, OSError) as exc:
        return False, _(
            "LDAP outpost not reachable on {url}: {name__}: {exc}",
            url=url,
            name__=exc.__class__.__name__,
            exc=exc,
        )[:500]
    return True, _("LDAP outpost answers on {url}", url=url)


def user_bind(
    factory: ConnectionFactory, url: str, verify_tls: bool, base_dn: str, username: str, password: str
) -> tuple[bool, str, dict[str, Any] | None]:
    """Testknop: kan deze gebruiker binden?"""
    res = login_bind(factory, url, verify_tls, base_dn, username, password)
    return res.status == "ok", res.message, res.entry
