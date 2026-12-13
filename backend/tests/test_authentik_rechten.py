"""Backlog 236: één blueprint met elk Authentik-recht dat VaultX gebruikt.

``deploy/authentik/vaultx-rechten.yaml`` moet elk recht bevatten dat de code, de docs en de
e2e-tests noemen, en de tabel in ``docs/toegang.md`` moet er per rol precies mee overeenkomen. Of de
namen in echte Authentik bestaan en volstaan, test CI met ``e2e/authentik_rechten_e2e.py``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from app.services import authentik_app_mfa, authentik_mfa

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT = ROOT / "deploy" / "authentik" / "vaultx-rechten.yaml"
TABLE_DOC = ROOT / "docs" / "toegang.md"
TABLE_HEADING = "## Rechten van VaultX in Authentik"

# Een recht van Authentik is <app_label>.<codename>. De auditacties van VaultX lijken erop
# (authentik_group.sync, authentik_recovery.view) maar hebben geen werkwoord met een onderstreping.
_VERBS = "view|add|change|delete|reset|remove|search|assign|unassign|set|enable|disable"
PERM = re.compile(rf"\bauthentik_[a-z0-9_]+\.(?:{_VERBS})_[a-z0-9_]+\b")
# In de docs staat een recht soms kort na een volledige naam in dezelfde alinea: `view_group`.
SHORT = re.compile(r"`((?:view|add|change|delete|reset|remove)_[a-z0-9_]+)`")
# Geeft VaultX zelf aan het bind-account van de LDAP-outpost (op één provider), niet aan zijn token.
NOT_FOR_THE_TOKEN = {"authentik_providers_ldap.search_full_directory"}
BASE, RECOVERY, LDAP = "VaultX", "VaultX herstellink", "VaultX LDAP-outpost"
INVITE = "VaultX uitnodigen"
# Rechten waarmee het token iemand kan overnemen of zichzelf meer rechten kan geven: nooit in de
# basisrol, die de groep van het serviceaccount meteen krijgt.
POWERFUL = {
    "authentik_core.reset_user_password",
    "authentik_core.add_user",
    "authentik_core.delete_user",
    "authentik_core.view_token_key",
    "authentik_rbac.add_role",
    "authentik_rbac.change_role",
    "authentik_rbac.assign_role_permissions",
    "authentik_core.enable_group_superuser",
    "authentik_core.impersonate",
}


class _Loader(yaml.SafeLoader):
    """Leest de tags van Authentik (``!KeyOf vaultx-rol``) als (tag, waarde)."""


def _tag(loader: yaml.SafeLoader, suffix: str, node: yaml.Node) -> tuple[str, Any]:
    if isinstance(node, yaml.ScalarNode):
        return suffix, loader.construct_scalar(node)
    return suffix, loader.construct_sequence(node)  # type: ignore[arg-type]


_Loader.add_multi_constructor("!", _tag)


def blueprint() -> dict[str, Any]:
    return yaml.load(BLUEPRINT.read_text(encoding="utf-8"), Loader=_Loader)  # noqa: S506 - eigen SafeLoader


def roles() -> dict[str, list[str]]:
    return {
        e["identifiers"]["name"]: list(e["attrs"]["permissions"])
        for e in blueprint()["entries"]
        if e["model"] == "authentik_rbac.role"
    }


def union() -> set[str]:
    return {p for perms in roles().values() for p in perms}


def rights_in_text(text: str) -> set[str]:
    """Volledige namen, plus korte namen na een volledige naam in dezelfde alinea (zelfde app)."""
    found: set[str] = set()
    for block in re.split(r"\n\s*\n", text):
        full = list(PERM.finditer(block))
        found.update(m.group(0) for m in full)
        for short in SHORT.finditer(block):
            before = [m for m in full if m.start() < short.start()]
            if before:
                found.add(f"{before[-1].group(0).split('.')[0]}.{short.group(1)}")
    return found


def rights_named_by_code() -> set[str]:
    named = set()
    for path in (ROOT / "backend" / "app").rglob("*.py"):
        named |= set(PERM.findall(path.read_text(encoding="utf-8")))
    # Opgebouwd in de code, niet als tekst: de toestellen van de MFA-kaart en wat Tweede factor per app leest.
    named |= {authentik_mfa.device_right(kind, label) for kind, label, _ in authentik_mfa.KINDS}
    named |= {right for _, _, right in authentik_app_mfa.READS}
    return named


def table() -> dict[str, set[str]]:
    text = TABLE_DOC.read_text(encoding="utf-8")
    assert TABLE_HEADING in text, f"{TABLE_DOC.name} mist de sectie {TABLE_HEADING!r}"
    section = text.split(TABLE_HEADING, 1)[1].split("\n## ", 1)[0]
    per_role: dict[str, set[str]] = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] in ("Functie", "---"):
            continue
        rights = set(PERM.findall(cells[2]))
        assert rights, f"rij zonder rechten: {line}"
        per_role.setdefault(cells[1], set()).update(rights)
    return per_role


def test_blueprint_roles_group_and_serviceaccount() -> None:
    bp = blueprint()
    assert bp["version"] == 1
    assert bp["metadata"]["labels"]["blueprints.goauthentik.io/instantiate"] == "false"
    found = roles()
    assert set(found) == {BASE, RECOVERY, LDAP, INVITE}
    for name, perms in found.items():
        assert perms, name
        assert len(perms) == len(set(perms)), f"dubbel in {name}"
        for perm in perms:
            assert PERM.fullmatch(perm), f"{name}: {perm} is geen recht van Authentik"
    # De macht van een beheerder enkel in de rollen die je er bewust bij zet.
    assert not POWERFUL & set(found[BASE]), POWERFUL & set(found[BASE])
    assert set(found[RECOVERY]) == {"authentik_core.view_user", "authentik_core.reset_user_password"}
    assert "authentik_core.reset_user_password" not in found[LDAP]
    # Backlog 261: enkel uitnodigingen; de flow (met een expressiebeleid = code in Authentik) importeert
    # een beheerder zelf (deploy/authentik/vaultx-uitnodiging.yaml).
    assert set(found[INVITE]) == {
        "authentik_flows.view_flow",
        "authentik_core.view_group",
        "authentik_stages_invitation.view_invitation",
        "authentik_stages_invitation.add_invitation",
        "authentik_stages_invitation.delete_invitation",
    }
    assert not {p for p in found[BASE] if p.startswith("authentik_stages_invitation.")}

    entries = {e["model"]: e for e in bp["entries"] if e["model"] != "authentik_rbac.role"}
    ids = {e.get("id"): e["identifiers"].get("name") for e in bp["entries"] if e.get("id")}
    group = entries["authentik_core.group"]
    assert group["state"] == "created" and group["identifiers"] == {"name": "vaultx-serviceaccount"}
    # Enkel de basisrol; een import mag rollen die Jonas erbij zette niet weghalen (state: created).
    assert [ids[ref] for tag, ref in group["attrs"]["roles"]] == [BASE]
    assert not group["attrs"].get("is_superuser")
    user = entries["authentik_core.user"]
    assert user["state"] == "created" and user["identifiers"] == {"username": "vaultx-serviceaccount"}
    assert user["attrs"]["type"] == "service_account"
    assert [ids[ref] for tag, ref in user["attrs"]["groups"]] == ["vaultx-serviceaccount"]
    # Geen wachtwoord, sleutel of token in de repo: het token maak je zelf in Authentik.
    assert not {"password", "password_hash", "key", "permissions"} & set(user["attrs"])
    assert {e["model"] for e in bp["entries"]} == {
        "authentik_rbac.role",
        "authentik_core.group",
        "authentik_core.user",
    }


def test_every_right_the_code_names_is_in_the_blueprint() -> None:
    missing = rights_named_by_code() - NOT_FOR_THE_TOKEN - union()
    assert not missing, f"de code noemt rechten die niet in {BLUEPRINT.name} staan: {sorted(missing)}"


def test_every_right_the_docs_name_is_in_the_blueprint() -> None:
    missing: dict[str, set[str]] = {}
    for path in sorted((ROOT / "docs").glob("*.md")):
        extra = rights_in_text(path.read_text(encoding="utf-8")) - NOT_FOR_THE_TOKEN - union()
        if extra:
            missing[path.name] = extra
    assert not missing, f"docs noemen rechten die niet in {BLUEPRINT.name} staan: {missing}"


def test_every_right_the_e2e_tests_grant_is_in_the_blueprint() -> None:
    named = set()
    for path in (ROOT / "e2e").glob("*.py"):
        named |= set(PERM.findall(path.read_text(encoding="utf-8")))
    missing = named - NOT_FOR_THE_TOKEN - union()
    assert not missing, sorted(missing)


def test_table_in_toegang_matches_the_blueprint_per_role() -> None:
    assert table() == {name: set(perms) for name, perms in roles().items()}


def test_short_names_take_the_app_of_the_full_name_before_them_in_the_paragraph() -> None:
    line = "`authentik_core.view_user`, `view_group`,\n`add_user_to_group` en `change_oauth2provider`"
    assert rights_in_text(line) == {
        "authentik_core.view_user",
        "authentik_core.view_group",
        "authentik_core.add_user_to_group",
        "authentik_core.change_oauth2provider",  # zelfde app als ervoor: zo leest de test de docs
    }
    assert rights_in_text("`authentik_core.view_user`\n\n`change_oauth2provider` is niet nodig") == {
        "authentik_core.view_user"
    }
    # Auditacties van VaultX tellen niet als recht.
    assert rights_in_text("`authentik_group.sync`, `authentik_recovery.view`, `authentik_sso.inc`") == set()
