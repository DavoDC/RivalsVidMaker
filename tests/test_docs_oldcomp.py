from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read(name: str) -> str:
    return (REPO_ROOT / name).read_text(encoding="utf-8")


def test_claude_md_documents_oldcomp_run_all():
    text = _read("CLAUDE.md")
    assert "scripts/oldcomp.py run-all" in text
    assert "--dry-run" in text


def test_whole_chain_rule_in_claude_and_readme():
    for name in ("CLAUDE.md", "README.md"):
        assert "whole chain" in _read(name).lower(), name
