"""Geteste Bitwarden-versie (backlog 112): de vaste @bitwarden/cli van CI staat in
.github/bitwarden-cli-version, BITWARDEN_TESTED in backend/app/services/vault_auth.py. Dit script
hoogt ze altijd samen op, en ook de plaatsen in de docs die de geteste versie noemen (DOCS); een
test houdt alles gelijk.

    python .github/scripts/bitwarden_tested.py              # toont de geteste versie
    python .github/scripts/bitwarden_tested.py 2026.11.1    # hoogt beide op naar 2026.11.1

De workflow bitwarden-latest roept het aan als de nieuwste CLI slaagt, en opent er een PR mee.
Alleen de standaardbibliotheek: die job heeft schrijfrechten en installeert niets.
Exitcode 0 = opgehoogd of al bij, 1 = fout (geen geldige of een oudere versie, bestanden niet gelijk).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERSION_FILE = ".github/bitwarden-cli-version"
AUTH_FILE = "backend/app/services/vault_auth.py"
# Bitwarden nummert jaar.maand.patch (2026.9.1); niets anders komt in een bestand of branchnaam.
VERSION = re.compile(r"20\d\d\.\d{1,2}\.\d{1,3}")
CONSTANT = re.compile(r'^BITWARDEN_TESTED = "([^"]*)"$', re.M)
# Waar de docs de geteste versie noemen. Enkel deze plaatsen: een historische vermelding (zoals
# "CLI 2026.9.1 weigert in te loggen zonder dat endpoint") blijft staan.
_V = r"(20\d\d\.\d{1,2}\.\d{1,3})"
DOCS = {
    "README.md": re.compile(r"(Bitwarden CLI )" + _V),
    "docs/bitwarden.md": re.compile(r"(CI, nu |Getest met: \*\*Bitwarden CLI )" + _V),
    "e2e/README.md": re.compile(r"(CI draait dit met CLI |@bitwarden/cli@)" + _V),
}


class Fout(Exception):
    pass


def numbers(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("."))


def current(root: Path = ROOT) -> str:
    """De geteste versie; fout als het versiebestand en vault_auth.py niet overeenkomen."""
    pinned = (root / VERSION_FILE).read_text().strip()
    found = CONSTANT.findall((root / AUTH_FILE).read_text())
    if len(found) != 1:
        raise Fout(f'{AUTH_FILE}: verwacht precies één regel BITWARDEN_TESTED = "..."')
    if not VERSION.fullmatch(pinned) or found[0] != pinned:
        raise Fout(f"{VERSION_FILE} ({pinned!r}) en BITWARDEN_TESTED ({found[0]!r}) verschillen")
    return pinned


def doc_mentions(root: Path = ROOT) -> dict[str, list[str]]:
    """Per docbestand (dat bestaat) de versies op de plaatsen die de geteste versie noemen."""
    return {
        rel: [m.group(2) for m in pattern.finditer((root / rel).read_text())]
        for rel, pattern in DOCS.items()
        if (root / rel).is_file()
    }


def bump(version: str, root: Path = ROOT) -> bool:
    """Zet beide op `version`. False als die al de geteste versie is."""
    version = version.strip()
    if not VERSION.fullmatch(version):
        raise Fout(f"geen Bitwarden-versie: {version!r}")
    old = current(root)
    if version == old:
        return False
    if numbers(version) < numbers(old):
        raise Fout(f"{version} is ouder dan de geteste versie {old}")
    auth = root / AUTH_FILE
    auth.write_text(CONSTANT.sub(f'BITWARDEN_TESTED = "{version}"', auth.read_text(), count=1))
    (root / VERSION_FILE).write_text(f"{version}\n")
    for rel, pattern in DOCS.items():
        doc = root / rel
        if doc.is_file():
            text = doc.read_text()
            doc.write_text(pattern.sub(lambda m: m.group(1) + version, text))
    assert current(root) == version
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Geteste Bitwarden-versie tonen of ophogen")
    parser.add_argument("version", nargs="?", help="nieuwe versie, bv. 2026.11.1")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.version is None:
            print(current(args.root))
        elif bump(args.version, args.root):
            print(f"Opgehoogd naar {args.version.strip()}: {VERSION_FILE}, {AUTH_FILE} en de docs")
        else:
            print(f"{args.version.strip()} is al de geteste versie")
    except (Fout, OSError) as e:
        print(f"Fout: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
