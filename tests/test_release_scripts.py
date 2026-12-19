"""The release scripts in .github/scripts, run against a throwaway origin."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

from conftest import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TAG_RELEASE = ROOT / ".github" / "scripts" / "tag-release.sh"


def test_tag_release_refuses_an_empty_changelog_section(tmp_path: Path, git: Callable[..., None]) -> None:
    """A heading with no entries fails before any tag is made, not in the release workflow after the push."""
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    git(tmp_path, "clone", "--quiet", str(origin), str(clone))
    (clone / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [1.0.0] - 2026-01-01\n\n## [0.9.0] - 2025-12-01\n\n- First.\n"
    )
    git(clone, "add", "CHANGELOG.md")
    git(clone, "commit", "--quiet", "-m", "chore: release 1.0.0")
    git(clone, "push", "--quiet", "origin", "main")

    # HOME points at the empty tmp_path so no user signing key or config is read.
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    run = subprocess.run(  # noqa: S603
        ["bash", str(TAG_RELEASE), "1.0.0"],  # noqa: S607
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert "no usable 1.0.0 section" in run.stderr
    tags = subprocess.run(["git", "tag", "--list"], cwd=clone, env=env, capture_output=True, text=True, check=True)  # noqa: S607
    assert tags.stdout == ""
