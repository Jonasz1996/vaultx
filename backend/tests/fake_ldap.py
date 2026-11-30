"""Nep-LDAP-outpost voor tests: ldap3 MOCK_SYNC met de vorm van de Authentik LDAP-outpost.

Gebruikers onder ou=users, groepen onder ou=groups, binden met cn=<naam>,ou=users,<base DN>.
"""

from __future__ import annotations

from typing import Any

from ldap3 import MOCK_SYNC, Connection, Server


class FakeLdap:
    def __init__(self, base_dn: str = "dc=jbogaert,dc=be") -> None:
        self.base_dn = base_dn
        self.server = Server("fake-outpost")
        self.up = True
        self.calls: list[tuple[str, str]] = []
        self._seed = Connection(self.server, client_strategy=MOCK_SYNC)
        self._seed.bind()

    def add_user(
        self, name: str, password: str, *, mail: str | None = None, groups: tuple[str, ...] = (), **extra: Any
    ) -> str:
        dn = f"cn={name},ou=users,{self.base_dn}"
        attrs = {
            "objectClass": ["top", "person", "user", "goauthentik.io/ldap/user"],
            "cn": name,
            "uid": extra.pop("uid", f"uid-{name}"),
            "mail": mail or f"{name}@example.com",
            "displayName": extra.pop("displayName", name.title()),
            "userPassword": password,
            "memberOf": [f"cn={g},ou=groups,{self.base_dn}" for g in groups],
            **extra,
        }
        assert self._seed.strategy.add_entry(dn, attrs, validate=False)
        return dn

    def add_group(self, name: str) -> None:
        self._seed.strategy.add_entry(
            f"cn={name},ou=groups,{self.base_dn}",
            {"objectClass": ["top", "group"], "cn": name},
            validate=False,
        )

    def factory(self, url: str, verify_tls: bool, bind_dn: str, password: str) -> Connection:
        self.calls.append((url, bind_dn))
        if not self.up:
            raise OSError("connection refused")
        return Connection(self.server, user=bind_dn, password=password, client_strategy=MOCK_SYNC)
