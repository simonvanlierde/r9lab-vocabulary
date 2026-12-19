"""The release scripts in .github/scripts, run against a throwaway origin."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

import pytest
from conftest import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TAG_RELEASE = ROOT / ".github" / "scripts" / "tag-release.sh"
OLDER = "## [0.9.0] - 2025-12-01\n\n- First.\n"


def _tag_release(tmp_path: Path, git: Callable[..., None], changelog: str) -> tuple[subprocess.CompletedProcess, dict]:
    """Run tag-release.sh 1.0.0 in a clone whose main holds `changelog` and an allowed signers file for a fresh key."""
    origin, clone, key = tmp_path / "origin.git", tmp_path / "clone", tmp_path / "key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)  # noqa: S603, S607
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    git(tmp_path, "clone", "--quiet", str(origin), str(clone))
    (clone / "CHANGELOG.md").write_text(f"# Changelog\n\n{changelog}")
    (clone / ".github").mkdir()
    (clone / ".github" / "allowed_signers").write_text(f"t@example.org {(tmp_path / 'key.pub').read_text()}")
    git(clone, "add", "CHANGELOG.md", ".github/allowed_signers")
    git(clone, "commit", "--quiet", "-m", "chore: release 1.0.0")
    git(clone, "push", "--quiet", "origin", "main")

    # HOME points at tmp_path so no user signing key or config is read.
    config = {"user.name": "t", "user.email": "t@example.org", "gpg.format": "ssh", "user.signingkey": str(key)}
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    env["GIT_CONFIG_COUNT"] = str(len(config))
    for i, (k, v) in enumerate(config.items()):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = k, v
    run = subprocess.run(  # noqa: S603
        ["bash", str(TAG_RELEASE), "1.0.0"],  # noqa: S607
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return run, env


def _tags(repo: Path, env: dict) -> str:
    tags = ["git", "tag", "--list"]
    return subprocess.run(tags, cwd=repo, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603


@pytest.mark.parametrize(
    "changelog",
    [f"## [1.0.0] - 2026-01-01\n\n{OLDER}", OLDER],
    ids=["empty section", "no section"],
)
def test_tag_release_refuses_a_changelog_without_notes(
    tmp_path: Path, git: Callable[..., None], changelog: str
) -> None:
    """A missing or empty section fails before any tag is made, not in the release workflow after the push."""
    run, env = _tag_release(tmp_path, git, changelog)
    assert run.returncode == 1
    assert "no 1.0.0 section with entries" in run.stderr
    assert _tags(tmp_path / "clone", env) == ""


def test_tag_release_signs_and_pushes_a_tag_with_notes(tmp_path: Path, git: Callable[..., None]) -> None:
    """With a filled section the script signs, verifies and pushes the tag."""
    run, env = _tag_release(tmp_path, git, f"## [1.0.0] - 2026-01-01\n\n- Second.\n\n{OLDER}")
    assert run.returncode == 0, run.stderr
    assert _tags(tmp_path / "origin.git", env) == "v1.0.0\n"
