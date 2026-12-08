"""The instruction files stay an index: CLAUDE.md and every .claude/rules/*.md under the
budget scripts/pre-commit enforces, each rules file scoped by `paths:` frontmatter, and every
file the CLAUDE.md index table names actually present."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RULES = sorted((ROOT / ".claude" / "rules").glob("*.md"))
BUDGET = int(re.search(r"^INSTR_MAX=(\d+)$", (ROOT / "scripts" / "pre-commit").read_text(),
                       re.M).group(1))


@pytest.mark.parametrize("path", [ROOT / "CLAUDE.md", *RULES], ids=lambda p: p.name)
def test_instruction_file_is_under_the_budget(path):
    assert len(path.read_text()) < BUDGET


@pytest.mark.parametrize("path", RULES, ids=lambda p: p.name)
def test_rules_file_is_path_scoped(path):
    head = path.read_text().split("\n---\n", 1)[0]
    assert head.startswith("---\npaths:\n  - "), f"{path.name} has no paths: frontmatter"


def test_index_table_names_files_that_exist():
    text = (ROOT / "CLAUDE.md").read_text()
    table = text.split("## Where the rest lives", 1)[1]
    named = re.findall(r"`((?:\.claude|docs)/[^`]+)`", table)
    assert named, "the index table names no files"
    for rel in named:
        assert (ROOT / rel.rstrip("/")).exists(), rel
    assert {f".claude/rules/{p.name}" for p in RULES} <= set(named), "a rules file is not indexed"
