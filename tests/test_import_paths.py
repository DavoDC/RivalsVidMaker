"""Tests import modules the way the app does. A 'src.' import loads a second copy that patches miss."""
import re
from pathlib import Path

SRC_IMPORT = re.compile(r"^\s*(?:from|import)\s+src\b", re.MULTILINE)


def test_no_test_imports_through_src():
    offenders = [path.name for path in Path(__file__).parent.rglob("*.py")
                 if SRC_IMPORT.search(path.read_text(encoding="utf-8"))]

    assert offenders == []
