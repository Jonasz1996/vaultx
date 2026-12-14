"""Elke auditactie heeft een zin in de webinterface (backlog 152), in elke taal.

`frontend/src/auditText.ts` zet een auditregel om in een korte zin ("Configs exporteren: 8
bestanden"); de zinnen zelf staan in `frontend/src/i18n/locales/<taal>/audit.json`. Een actie zonder
zin toont enkel de code. Deze test zoekt elke actie die de backend kan schrijven, ook die enkel als
*geweigerd* voorkomen (zie tests/audit_actions.py), en eist een zin; dat elke actie in elke taal een
zin heeft, kijkt `auditText.test.ts` na.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.audit_actions import backend_actions

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
TEXT = FRONTEND / "auditText.ts"
# De soorten en acties van NPM beheren staan in het taalbestand (de bron, Engels).
WORDS = FRONTEND / "i18n" / "locales" / "en" / "audit.json"


def _block(ts: str, start: str) -> str:
    body = ts[ts.index(start) :]
    return body[: body.index("\n};")]


def _phrases() -> tuple[set[str], set[str], set[str]]:
    """De acties met een zin, en de soorten en acties die npmManage() kent."""
    ts = TEXT.read_text()
    actions = set(
        re.findall(r'^\s+"([^"]+)":', _block(ts, "const ACTIONS: Record<string, Phrase> = {"), re.M)
    )
    words = json.loads(WORDS.read_text())
    return actions, set(words["npmKinds"]), set(words["npmActions"])


def _has_phrase(action: str, phrases: set[str], kinds: set[str], verbs: set[str]) -> bool:
    if action in phrases:
        return True
    if action.startswith("npm_manage."):  # npm_manage.<actie> en npm_manage.<soort>.<actie>
        parts = action.split(".")[1:]
        if len(parts) == 1:
            return parts[0] in verbs
        return len(parts) == 2 and parts[0] in kinds and parts[1] in verbs
    return False


def test_scanner_finds_every_route():
    """De scanner volgt hulpfuncties, Literal-types, modellen en f-strings (steekproef)."""
    actions, unresolved = backend_actions()
    assert not unresolved, (
        "Auditacties waarvan de waarde niet te volgen is. Geef een vaste tekst mee, of zet de "
        "uitdrukking met haar waarden in DYNAMIC in tests/audit_actions.py:\n" + "\n".join(unresolved)
    )
    for action, route in {
        "vault.item.create": "vaste tekst via een hulpfunctie (_record)",
        "vault.attachment.upload": "private hulpfunctie van een andere service (self.orgs._record)",
        "links.link.create": "parameter van LinksService._audit",
        "access_request.expire": "x if y else z in een f-string",
        "notes.sync_throttled": "geïmporteerde constante",
        "sso_plugin.uninstall": "Pydantic-veld met pattern (RolloutIn.action)",
        "npm_host.unprotect": "Literal-type (ProtectionAction)",
        "npm_manage.proxy_host.create": "DYNAMIC (wijziging uit de database)",
        "sso_plugin.host_key": "enkel geweigerd (_admin)",
    }.items():
        assert action in actions, f"{action} niet gevonden ({route})"
    assert len(actions) > 200


def test_every_audit_action_has_a_phrase():
    actions, _ = backend_actions()
    phrases, kinds, verbs = _phrases()
    missing = sorted(a for a in actions if not _has_phrase(a, phrases, kinds, verbs))
    assert not missing, "Auditacties zonder zin in frontend/src/auditText.ts (+ audit.json):\n" + "\n".join(
        f"  {a}  ({', '.join(actions[a][:2])})" for a in missing
    )
