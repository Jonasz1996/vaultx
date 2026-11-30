"""Toegankelijkheid met axe-core in de e2e-tests (backlog 40).

``check(page, waar)`` faalt bij een overtreding met impact "serious" of "critical" (knop zonder
naam, veld zonder label, te weinig contrast, ...). ``E2E_AXE_REPORT=1`` toont alles, ook minder
ernstige, zonder te falen. axe-core komt uit ``frontend/node_modules`` (devDependency).
"""

from __future__ import annotations

import os
from pathlib import Path

AXE = Path(__file__).resolve().parents[1] / "frontend" / "node_modules" / "axe-core" / "axe.min.js"
BLOCKING = {"serious", "critical"}


def violations(page) -> list[dict]:
    """axe-core in de pagina (evaluate gaat buiten de CSP om; de pagina zelf blijft onder de CSP)."""
    if not page.evaluate("() => typeof window.axe !== 'undefined'"):
        page.evaluate(AXE.read_text())
    return page.evaluate(
        """async () => {
          const r = await window.axe.run(document, { resultTypes: ["violations"] });
          return r.violations.map(v => ({
            id: v.id, impact: v.impact, help: v.help,
            nodes: v.nodes.slice(0, 5).map(n => n.target.join(" ")),
          }));
        }"""
    )


def problems(page, where: str) -> list[str]:
    report = os.environ.get("E2E_AXE_REPORT") == "1"
    return [
        f"{where}: [{v['impact']}] {v['id']} ({v['help']}) {v['nodes']}"
        for v in violations(page)
        if report or v["impact"] in BLOCKING
    ]


def check(page, where: str) -> None:
    found = problems(page, where)
    if os.environ.get("E2E_AXE_REPORT") == "1":
        for line in found:
            print(line)
        return
    assert not found, "Toegankelijkheid:\n" + "\n".join(found)
