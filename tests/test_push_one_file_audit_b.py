"""Audit B — push-one-file.py must be import-safe.

Its argv parsing used to run at import time, so importing the module
(without exactly 3+ argv entries) crashed with IndexError. All work
is now in main(), guarded by __main__.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location(
        "push_one_file", str(ROOT / "push-one-file.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_import_without_argv_does_not_crash(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["push-one-file.py"])
    _load()  # must not raise IndexError


def test_main_without_args_returns_usage():
    mod = _load()
    assert mod.main([]) == 2


def test_main_pushes_via_github_cli(tmp_path, monkeypatch):
    calls = {}

    class FakeProc:
        stdout = "ok"
        stderr = ""
        returncode = 0

    def fake_run(argv, **kwargs):
        calls["argv"] = argv
        return FakeProc()

    monkeypatch.setattr("subprocess.run", fake_run)
    local = tmp_path / "f.txt"
    local.write_text("hello", encoding="utf-8")
    mod = _load()
    assert mod.main(["some/path.txt", str(local), "test message"]) == 0
    assert calls["argv"][0] == "/opt/hatch/bin/github"
    assert "some/path.txt" in calls["argv"][-1]
