"""Unit tests for scripts/ci/path_filter.py (opt-in lane path filtering)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _ROOT / "scripts" / "ci" / "path_filter.py"
_ACTION_COPY = _ROOT / ".github" / "actions" / "path-filter" / "path_filter.py"


def _load():
    spec = importlib.util.spec_from_file_location("path_filter", _SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pf = _load()


def test_action_copy_matches_scripts_source():
    """Bundled composite copy must stay identical to scripts/ci/path_filter.py."""
    assert _SCRIPT.read_bytes() == _ACTION_COPY.read_bytes()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", []),
        ("   \n  # comment\n", []),
        ("services/api/**\nservices/web/**", ["services/api/**", "services/web/**"]),
        ("a/**, b/**", ["a/**", "b/**"]),
    ],
)
def test_parse_globs(raw: str, expected: list[str]):
    assert pf.parse_globs(raw) == expected


@pytest.mark.parametrize(
    ("path", "globs", "matched"),
    [
        ("services/api/src/x.py", ["services/api/**"], True),
        ("services/web/src/x.ts", ["services/api/**"], False),
        ("services/api/foo", ["services/api/"], True),
        ("services/api", ["services/api"], True),
        ("services/api/x", ["services/api"], True),
        (".github/workflows/ci.yml", [".github/**"], True),
        ("README.md", [".github/**"], False),
    ],
)
def test_path_matches(path: str, globs: list[str], matched: bool):
    assert pf.path_matches(path, globs) is matched


def test_empty_paths_always_run():
    ok, reason = pf.decide(
        paths_raw="",
        event_name="pull_request",
        pr_base="aaa",
        pr_head="bbb",
        push_before="",
        push_after="",
        changed_files=["README.md"],
    )
    assert ok is True
    assert "always run" in reason


def test_paths_set_unrelated_files_skip():
    ok, reason = pf.decide(
        paths_raw="services/api/**",
        event_name="pull_request",
        pr_base="aaa",
        pr_head="bbb",
        push_before="",
        push_after="",
        changed_files=["services/web/src/App.tsx", "README.md"],
    )
    assert ok is False
    assert "no match" in reason


def test_paths_set_matching_files_run():
    ok, reason = pf.decide(
        paths_raw="services/api/**\n.github/**",
        event_name="pull_request",
        pr_base="aaa",
        pr_head="bbb",
        push_before="",
        push_after="",
        changed_files=["services/api/pyproject.toml"],
    )
    assert ok is True
    assert "matched" in reason


def test_push_zero_before_always_run():
    ok, reason = pf.decide(
        paths_raw="services/api/**",
        event_name="push",
        pr_base="",
        pr_head="",
        push_before="0" * 40,
        push_after="abc",
        changed_files=None,
    )
    assert ok is True
    assert "no before" in reason


def test_workflow_dispatch_always_run():
    ok, reason = pf.decide(
        paths_raw="services/api/**",
        event_name="workflow_dispatch",
        pr_base="",
        pr_head="",
        push_before="",
        push_after="",
        changed_files=["README.md"],
    )
    assert ok is True
    assert "workflow_dispatch" in reason


def test_write_output(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    pf.write_output(False)
    pf.write_output(True)
    text = out.read_text(encoding="utf-8")
    assert "should-run=false" in text
    assert "should-run=true" in text
