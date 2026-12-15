#!/usr/bin/env python3
"""Decide whether a CI lane should run based on optional path globs.

Empty / whitespace-only FILTER_PATHS → always run (backwards compatible).
When globs are set, compare against changed files for the current event:
  - pull_request: base.sha...head.sha
  - push: before...sha (new-branch / missing before → always run)
  - other events (workflow_dispatch, …): always run

Globs use fnmatch (GitHub-style ``**``) plus literal directory-prefix matching.
Writes should-run=true|false to GITHUB_OUTPUT when that env var is set;
always prints a short decision line to stdout.
"""

from __future__ import annotations

import fnmatch
import os
import subprocess
import sys


def parse_globs(raw: str) -> list[str]:
    globs: list[str] = []
    for line in raw.replace("\r\n", "\n").replace(",", "\n").split("\n"):
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        globs.append(item)
    return globs


def path_matches(path: str, globs: list[str]) -> bool:
    """Match GitHub-style path globs (``**``, directory prefixes)."""
    normalized = path.replace("\\", "/").lstrip("./")
    for pattern in globs:
        pat = pattern.replace("\\", "/").lstrip("./")
        if not pat:
            continue
        if any(ch in pat for ch in "*?[]"):
            if fnmatch.fnmatch(normalized, pat):
                return True
            # ``foo/**`` should also match the directory node itself.
            if pat.endswith("/**") and normalized == pat[:-3].rstrip("/"):
                return True
            continue
        # Literal path or directory prefix: "services/api" / "services/api/"
        root = pat.rstrip("/")
        if normalized == root or normalized.startswith(root + "/"):
            return True
    return False


def any_match(changed: list[str], globs: list[str]) -> bool:
    return any(path_matches(path, globs) for path in changed)


def git_changed_files(base: str, head: str) -> list[str]:
    if not base or not head:
        return []
    # All-zero OID: new branch / first push — treat as "no filter base".
    if set(base) <= {"0"}:
        return []
    proc = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=ACMRTUXB", f"{base}...{head}"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        # Fall back to two-dot if three-dot fails (shallow / missing merge-base).
        proc = subprocess.run(
            ["git", "diff", "--name-only", "--diff-filter=ACMRTUXB", base, head],
            check=False,
            capture_output=True,
            text=True,
        )
    if proc.returncode != 0:
        print(
            f"path-filter: git diff failed ({proc.stderr.strip() or proc.returncode}); "
            "defaulting to run",
            file=sys.stderr,
        )
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def decide(
    *,
    paths_raw: str,
    event_name: str,
    pr_base: str,
    pr_head: str,
    push_before: str,
    push_after: str,
    changed_files: list[str] | None = None,
) -> tuple[bool, str]:
    """Return (should_run, reason)."""
    globs = parse_globs(paths_raw)
    if not globs:
        return True, "paths empty — always run (backwards compatible)"

    if event_name == "pull_request":
        changed = (
            changed_files
            if changed_files is not None
            else git_changed_files(pr_base, pr_head)
        )
        if changed_files is None and (not pr_base or not pr_head):
            return True, "pull_request missing base/head — always run"
    elif event_name == "push":
        if set(push_before or "") <= {"0"}:
            return True, "push has no before SHA — always run"
        changed = (
            changed_files
            if changed_files is not None
            else git_changed_files(push_before, push_after)
        )
    else:
        return True, f"event {event_name!r} — always run"

    if not changed:
        # Diff unavailable or empty commit range: prefer run over silent skip.
        if changed_files is None:
            return True, "no changed files from git — always run"
        return False, "no changed files matched globs"

    matched = [p for p in changed if path_matches(p, globs)]
    if matched:
        preview = ", ".join(matched[:8])
        more = f" (+{len(matched) - 8} more)" if len(matched) > 8 else ""
        return True, f"matched {len(matched)} path(s): {preview}{more}"
    return False, f"no match among {len(changed)} changed file(s) for globs {globs!r}"


def write_output(should_run: bool) -> None:
    value = "true" if should_run else "false"
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"should-run={value}\n")
    print(f"should-run={value}")


def main() -> int:
    should_run, reason = decide(
        paths_raw=os.environ.get("FILTER_PATHS", ""),
        event_name=os.environ.get("EVENT_NAME", ""),
        pr_base=os.environ.get("PR_BASE", ""),
        pr_head=os.environ.get("PR_HEAD", ""),
        push_before=os.environ.get("PUSH_BEFORE", ""),
        push_after=os.environ.get("PUSH_AFTER", ""),
    )
    print(f"path-filter: {reason}")
    write_output(should_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
