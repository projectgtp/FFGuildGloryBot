"""Static parse check: every .py file in the project must parse.

No imports, no network, no running the bot. Run: python -m pytest tests/
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_all_python_files_parse():
    py_files = sorted(p for p in ROOT.rglob("*.py") if ".git" not in p.parts)
    assert py_files, "no .py files found"
    failures = []
    for path in py_files:
        try:
            ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            failures.append(f"{path.relative_to(ROOT)}: {exc}")
    assert not failures, "parse failures:\n" + "\n".join(failures)


def test_protect_not_present_as_code():
    assert not (ROOT / "protect.py").exists(), "protect.py must stay quarantined"
    assert (ROOT / "quarantine" / "protect.py.QUARANTINED.txt").exists()
