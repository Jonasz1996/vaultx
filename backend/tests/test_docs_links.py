"""Backlog 47: elke relatieve link in de docs wijst naar een bestaand bestand en een bestaande kop."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    *sorted((ROOT / "docs").glob("*.md")),
    ROOT / "README.md",
    ROOT / "README.nl.md",
    ROOT / "SECURITY.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "CHANGELOG.md",
    ROOT / "BACKLOG.md",
]
# BACKLOG.md staat enkel in de ontwikkelrepo, niet in de publieke (.publicignore).
FILES = [f for f in FILES if f.exists()]
LINK = re.compile(r"\]\(([^)\s]+)\)")
# Plaatshouders die de eigenaar nog invult (geen op dit moment).
PLACEHOLDERS: set[str] = set()
FENCE = re.compile(r"^```.*?^```", re.M | re.S)
CODE = re.compile(r"`[^`\n]*`")


def anchor(heading: str) -> str:
    """Zoals GitHub: kleine letters, leestekens weg, spaties worden '-'."""
    text = re.sub(r"`|\*", "", heading.strip().lower())
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = "".join(c for c in text if c.isalnum() or c in " -_" or unicodedata.category(c).startswith("L"))
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    body = FENCE.sub("", path.read_text(encoding="utf-8"))
    out: set[str] = set()
    seen: dict[str, int] = {}
    for line in body.splitlines():
        if m := re.match(r"^#{1,6}\s+(.*)$", line):
            a = anchor(m.group(1))
            n = seen.get(a, 0)
            seen[a] = n + 1
            out.add(a if n == 0 else f"{a}-{n}")
    return out


def test_anchor_like_github():
    assert anchor("Contract (JSON-schema's)") == "contract-json-schemas"
    assert anchor("Metrics voor Prometheus: `/api/v1/metrics`") == "metrics-voor-prometheus-apiv1metrics"
    assert anchor("Send: tekst of bestand delen via een link") == "send-tekst-of-bestand-delen-via-een-link"


def test_relative_links_resolve():
    broken = []
    for f in FILES:
        body = CODE.sub("", FENCE.sub("", f.read_text(encoding="utf-8")))
        for target in LINK.findall(body):
            if target in PLACEHOLDERS:
                continue
            if re.match(r"^[a-z]+:", target) or target.startswith("#") and not target[1:]:
                continue
            path, _, frag = target.partition("#")
            dest = (f.parent / path).resolve() if path else f
            if not dest.exists():
                broken.append(f"{f.relative_to(ROOT)}: {target} (bestand ontbreekt)")
                continue
            if frag and dest.suffix == ".md" and frag not in anchors(dest):
                broken.append(f"{f.relative_to(ROOT)}: {target} (kop ontbreekt)")
    assert not broken, "\n".join(broken)


def test_docs_index_lists_every_doc():
    index = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    missing = [
        p.name for p in (ROOT / "docs").glob("*.md") if p.name != "README.md" and f"]({p.name}" not in index
    ]
    assert not missing, f"niet in docs/README.md: {missing}"


ABOUT = (
    "Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a "
    "multi-node Proxmox cluster."
)


def test_readme_keeps_about_this_project_and_same_structure():
    """Jonas 14/12: de AI-vermelding onder 'About this project' blijft altijd staan, ongewijzigd; de
    Nederlandse README heeft dezelfde opbouw."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    nl = (ROOT / "README.nl.md").read_text(encoding="utf-8")
    assert "## About this project" in readme and ABOUT in readme
    assert "## Over dit project" in nl and "ontwikkeld met de hulp van AI (Claude)" in nl

    def sections(text: str) -> int:
        return sum(1 for line in text.splitlines() if line.startswith("## "))

    assert sections(readme) == sections(nl)


def test_readme_images_exist():
    """De afbeeldingen in de README's (ook in HTML, zoals het logo en de schermafbeeldingen)."""
    missing = []
    for name in ("README.md", "README.nl.md"):
        body = (ROOT / name).read_text(encoding="utf-8")
        for src in re.findall(r'<img src="([^"]+)"', body) + re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", body):
            if not re.match(r"^[a-z]+:", src) and not (ROOT / src).exists():
                missing.append(f"{name}: {src}")
    assert not missing, "\n".join(missing)
