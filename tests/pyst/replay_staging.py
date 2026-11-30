"""Rehearse stage, activate and rollback with two disposable PyST stacks."""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from round_trip import PySTRefusedError, call
from stage_tags import field_iri, lookup, tag_iri

from r9lab_vocabulary.scheme import BASE

HERE = Path(__file__).resolve().parent
LABELS = {"m9001": "polymer a", "m9002": "polymer b", "m9003": "metal sample"}
REVIEWER = "orcid:0000-0000-0000-0000"


def compose(project: str, *args: str, capture: bool = False, check: bool = True) -> str:
    result = subprocess.run(  # noqa: S603 -- fixed Compose file and generated project names
        ["docker", "compose", "-f", HERE / "compose.yaml", "-p", project, *args],  # noqa: S607
        env=os.environ | {"PYST_PORT": "0"},
        text=True,
        capture_output=capture,
        check=check,
    )
    return result.stdout.strip() if capture else ""


def start(project: str, *, build: bool = False) -> str:
    compose(project, "up", "--detach", "--wait", "--wait-timeout", "45", "--build" if build else "--no-build")
    endpoint = "http://" + compose(project, "port", "pyst", "8000", capture=True)
    for _ in range(10):
        try:
            call(endpoint, "GET", "/api/v1/status/")
        except OSError, PySTRefusedError:
            time.sleep(1)
        else:
            return endpoint
    msg = f"PyST did not start for {project}"
    raise RuntimeError(msg)


def make_release(
    folder: Path, version: str, material_pc: str, *, withdraw: bool = False, fail: bool = False
) -> list[Path]:
    graph = folder / f"v{version}.ttl"
    sssom = folder / f"v{version}.sssom.tsv"
    manifest = folder / f"v{version}.json"
    turtle = f"""
@prefix : <{BASE}materials/> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix bibo: <http://purl.org/ontology/bibo/> .
@prefix status: <http://purl.org/ontology/bibo/status/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

: a skos:ConceptScheme ; skos:prefLabel "Replay materials"@en ;
    skos:definition "Synthetic replay fixture"@en ; owl:versionInfo "{version}" ;
    bibo:status status:accepted ; dct:creator <https://example.org/creator> ;
    dct:created "2026-11-28T00:00:00Z"^^xsd:dateTime .
"""
    for concept, label in LABELS.items():
        turtle += (
            f':{concept} a skos:Concept ; skos:inScheme : ; skos:prefLabel "{label}"@en ; '
            "bibo:status status:accepted .\n"
        )
    if fail:
        turtle += (
            ':zzz-invalid a skos:Concept ; skos:inScheme : ; skos:prefLabel "Invalid status probe"@en ; '
            "bibo:status <https://example.org/invalid-status> .\n"
        )
    rubber_reviewer = "" if withdraw else REVIEWER
    tags = f"""#mapping_set_version: {version}
#curie_map:
#  r9lab-tag: {BASE}tags/
#  materials: {BASE}materials/
#  orcid: https://orcid.org/
#  semapv: https://w3id.org/semapv/vocab/
#  skos: http://www.w3.org/2004/02/skos/core#
#  sssom: https://w3id.org/sssom/
subject_id\tsubject_label\tpredicate_id\tobject_id\tobject_label\tmapping_justification\treviewer_id
r9lab-tag:material/pc\tpc\tskos:exactMatch\tmaterials:{material_pc}\t{LABELS[material_pc]}\tsemapv:ManualMappingCuration\t{REVIEWER}
r9lab-tag:keyword/pc\tpc\tskos:exactMatch\tmaterials:m9003\t{LABELS["m9003"]}\tsemapv:ManualMappingCuration\t{REVIEWER}
r9lab-tag:material/rubber\trubber\tskos:broadMatch\tmaterials:m9001\t{LABELS["m9001"]}\tsemapv:ManualMappingCuration\t{rubber_reviewer}
r9lab-tag:keyword/unknown\tunknown\tskos:exactMatch\tsssom:NoTermFound\t\tsemapv:ManualMappingCuration\t{REVIEWER}
"""
    graph.write_text(turtle, encoding="utf-8")
    sssom.write_text(tags, encoding="utf-8")
    manifest.write_text(
        json.dumps(
            {
                "version": version,
                "graph_sha256": hashlib.sha256(graph.read_bytes()).hexdigest(),
                "tags_sha256": hashlib.sha256(sssom.read_bytes()).hexdigest(),
                "tags_url": f"https://example.org/releases/v{version}/r9lab-tags.sssom.tsv",
            }
        ),
        encoding="utf-8",
    )
    return [graph, sssom, manifest]


def cli(*args: str | Path, expected: int = 0) -> str:
    run = subprocess.run(  # noqa: S603 -- fixed repository script and local fixture paths
        [sys.executable, HERE / "stage_tags.py", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == expected, run.stderr
    return run.stderr


def verify(active: Path, version: str, material_pc: str, *, withdraw: bool = False) -> None:
    manifest = json.loads(active.read_text(encoding="utf-8"))
    assert manifest["version"] == version
    assert manifest["association_count"] == (2 if withdraw else 3)
    for label, field, target in [
        (" PC ", "material", material_pc),
        ("pc", "keyword", "m9003"),
        ("rubber", "material", None if withdraw else "m9001"),
        ("unknown", "keyword", None),
    ]:
        actual = lookup(manifest["endpoint"], tag_iri(label), field_iri(field), manifest["correspondences"])
        expected = f"{BASE}materials/{target}" if target else None
        assert (str(actual) if actual is not None else None) == expected, (label, field, actual)


def replay(folder: Path) -> None:
    older = folder / "older.json"
    newer = folder / "newer.json"
    active = folder / "active.json"
    older_project = f"tmp-r9lab-pyst-replay-{folder.name}-older"
    newer_project = f"tmp-r9lab-pyst-replay-{folder.name}-newer"
    try:
        old_endpoint = start(older_project, build=True)
        cli("stage", *make_release(folder, "0.1.0", "m9001"), older, "--url", old_endpoint)
        cli("activate", older, active)
        verify(active, "0.1.0", "m9001")
        saved = active.read_bytes()

        new_endpoint = start(newer_project)
        failure = cli(
            "stage", *make_release(folder, "0.1.1", "m9002", fail=True), newer, "--url", new_endpoint, expected=3
        )
        assert "POST /api/v1/concepts/: 422" in failure, failure
        assert call(new_endpoint, "GET", "/api/v1/concept_schemes/")
        assert not newer.exists()
        assert active.read_bytes() == saved
        verify(active, "0.1.0", "m9001")

        compose(newer_project, "down", "--volumes")
        new_endpoint = start(newer_project)
        cli("stage", *make_release(folder, "0.1.1", "m9002", withdraw=True), newer, "--url", new_endpoint)
        cli("activate", newer, active)
        verify(active, "0.1.1", "m9002", withdraw=True)
        cli("activate", older, active)
        assert active.read_bytes() == saved
        verify(active, "0.1.0", "m9001")
    finally:
        for project in (newer_project, older_project):
            compose(project, "down", "--volumes", check=False)


def main() -> None:
    with TemporaryDirectory(prefix="replay-") as folder:
        replay(Path(folder))
    sys.stdout.write("PyST rehearsal passed: failed staging, promotion, withdrawal, and rollback\n")


if __name__ == "__main__":
    main()
