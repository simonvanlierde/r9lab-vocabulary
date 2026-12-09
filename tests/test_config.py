"""Pins that live in more than one file and that no hook compares."""

import re
import subprocess
from fnmatch import fnmatch
from pathlib import Path

import pytest
import yaml

from r9lab_vocabulary.review import crosswalks

ROOT = Path(__file__).parent.parent


def pins(pattern: str, *paths: str) -> set[str]:
    """Every value `pattern` captures in the files, found or not."""
    found = {m for p in paths for m in re.findall(pattern, (ROOT / p).read_text(), re.MULTILINE)}
    assert found, f"{pattern!r} matches nothing in {paths}"
    return found


def test_sssom_pin_agrees_between_ci_and_just():
    assert len(pins(r"sssom==([\d.]+)", ".github/workflows/python.yml", "just/local.just")) == 1


def test_prek_pin_agrees_between_ci_and_readme():
    ci = pins(r"PREK_VERSION: ([\d.]+)", ".github/workflows/checks.yml", ".github/workflows/advisories.yml")
    assert ci == pins(r"prek==([\d.]+)", "README.md")


def test_uv_pin_agrees_across_workflows():
    paths = sorted((ROOT / ".github/workflows").glob("*.yml"))
    text = "".join(p.read_text() for p in paths)
    versions = re.findall(r'(?m)^\s+version: "(0\.\d+\.\d+)"', text)
    # One pin per setup-uv step, so a step added without one fails here.
    assert len(versions) == text.count("astral-sh/setup-uv@")
    assert len(set(versions)) == 1


def test_tag_release_refuses_a_mismatched_version_before_touching_git(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "example"\nversion = "1.0.0"\n')
    script = ROOT / ".github/scripts/tag-release.sh"
    result = subprocess.run([script, "2.0.0"], cwd=tmp_path, capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == 1
    assert "pyproject.toml says 1.0.0 but the tag is v2.0.0" in result.stderr


@pytest.mark.parametrize(
    ("heading", "body", "exit_code"),
    [
        ("## [0.1.0] - 2026-01-01", "Some changes.", 0),
        ("## [0x1x0] - 2026-01-01", "Some changes.", 1),
        ("## [0.1.0] not a dated heading", "Some changes.", 1),
        ("## [0.1.0] - 2026-01-01", "", 1),
        ("## [0.1.0] - 2026-01-01", "### Added", 1),
        ("## [0.1.0] - 2026-01-01", "[guide]: https://example.org/", 1),
    ],
)
def test_release_notes_require_a_dated_section_with_entries(tmp_path: Path, heading: str, body: str, exit_code: int):
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(f"# Changelog\n\n{heading}\n\n{body}\n", encoding="utf-8")
    script = ROOT / ".github/scripts/release-notes.sh"
    result = subprocess.run([script, "v0.1.0", changelog], capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == exit_code
    if exit_code == 0:
        assert result.stdout.strip() == body


def test_review_port_agrees_between_image_compose_and_server():
    expose = pins(r"(?m)^EXPOSE (\d+)$", "docker/review/Dockerfile")
    compose = pins(r'(?m)^\s+- "\$\{R9LAB_PUBLISH:-[\d.]+:(\d+)\}:\d+"$', "docker/review/compose.yaml")
    container = pins(r'(?m)^\s+- "\$\{R9LAB_PUBLISH:-[\d.]+:\d+\}:(\d+)"$', "docker/review/compose.yaml")
    default = pins(r'"--port", type=int, default=(\d+)', "src/r9lab_vocabulary/review/__main__.py")
    assert expose == compose == container == default


def test_review_image_python_agrees_with_python_version():
    image = pins(r"(?m)^FROM \S+-python([\d.]+)-", "docker/review/Dockerfile")
    assert image == {(ROOT / ".python-version").read_text().strip()}


# Dependabot does not track docker here, and the review container can read .review-secret.
def test_every_pulled_image_is_pinned_by_digest():
    compose = ("docker/review/compose.yaml", "tests/pyst/compose.yaml")
    refs = pins(r"(?m)^\s*FROM (\S+)", "docker/review/Dockerfile", *compose)
    for path in compose:
        services = yaml.safe_load((ROOT / path).read_text())["services"].values()
        refs |= {s["image"] for s in services if "image" in s and "build" not in s}
    assert sorted(r for r in refs if "@sha256:" not in r) == []


def test_compose_files_publish_on_loopback_by_default():
    review = pins(r'(?m)^\s+- "\$\{R9LAB_PUBLISH:-([\d.]+):\d+\}:\d+"$', "docker/review/compose.yaml")
    pyst = pins(r'(?m)^\s+- "([\d.]+):\$\{PYST_PORT:-\d+\}:\d+"$', "tests/pyst/compose.yaml")
    assert review == pyst == {"127.0.0.1"}


# The crosswalk verdict logs hold raters' private verdicts; every crosswalk the page offers needs its rule.
@pytest.mark.parametrize(
    "secret", [".review-secret", ".env", *(str(crosswalks.log_path(Path(), c)) for c in crosswalks.CHOICES)]
)
def test_secrets_stay_out_of_git_and_the_review_image(secret: str):
    # --no-index: a rule that only works because the file is untracked still counts as missing.
    # core.excludesFile=/dev/null: only the repo's own rules count, not a global ignore file.
    git = ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "-q", "--no-index", secret]
    subprocess.run(git, cwd=ROOT, check=True)  # noqa: S603
    rules = (ROOT / "docker/review/Dockerfile.dockerignore").read_text().split()
    assert rules[0] == "*"
    assert not [r for r in rules if r.startswith("!") and fnmatch(secret, r[1:].rstrip("/"))]
