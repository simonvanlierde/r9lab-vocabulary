"""Local staging must reject mismatched release assets before it contacts PyST."""

import hashlib
import importlib
import json
import subprocess
import sys
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.request import HTTPHandler, ProxyHandler, Request
from urllib.response import addinfourl

import pytest
from rdflib import OWL, RDF, SKOS, Graph, Literal, URIRef
from rdflib.namespace import DCTERMS

from r9lab_vocabulary.export import ACCEPTED, BIBO
from r9lab_vocabulary.scheme import BASE

SCRIPT = Path(__file__).parent / "pyst" / "stage_tags.py"


def release_inputs(
    tmp_path: Path, graph_version: str, mapping_version: str, tag_digest: str | None = None
) -> list[Path]:
    graph = tmp_path / "graph.ttl"
    graph.write_text(
        f"""
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
<https://w3id.org/r9lab/vocabulary/materials/> a skos:ConceptScheme ;
    owl:versionInfo "{graph_version}" .
""",
        encoding="utf-8",
    )
    tags = tmp_path / "tags.tsv"
    tags.write_text(
        f"""#mapping_set_version: {mapping_version}
#curie_map:
#  r9lab-tag: https://w3id.org/r9lab/vocabulary/tags/
subject_id\tsubject_label\tpredicate_id\tobject_id\tobject_label\tmapping_justification\treviewer_id
""",
        encoding="utf-8",
    )
    source_manifest = tmp_path / "release.json"
    source_manifest.write_text(
        json.dumps(
            {
                "version": "0.1.0",
                "graph_sha256": hashlib.sha256(graph.read_bytes()).hexdigest(),
                "tags_sha256": tag_digest or hashlib.sha256(tags.read_bytes()).hexdigest(),
                "tags_url": "https://example.org/releases/v0.1.0/r9lab-tags.sssom.tsv",
            }
        ),
        encoding="utf-8",
    )
    return [graph, tags, source_manifest]


@pytest.mark.parametrize(
    ("graph_version", "mapping_version", "tag_digest", "message"),
    [
        ("0.1.0", "0.1.0", "0" * 64, "SHA-256 mismatch for tags.tsv"),
        ("0.1.0", "0.1.1", None, "SSSOM mapping_set_version disagrees"),
        ("0.1.1", "0.1.0", None, "vocabulary scheme version disagrees"),
    ],
)
def test_stage_rejects_mixed_release_assets(
    tmp_path: Path, graph_version: str, mapping_version: str, tag_digest: str | None, message: str
) -> None:
    inputs = release_inputs(tmp_path, graph_version, mapping_version, tag_digest)
    staged = tmp_path / "staged.json"
    result = subprocess.run(  # noqa: S603 -- fixed repository script and fixture paths
        [sys.executable, SCRIPT, "stage", *inputs, staged, "--url", "http://127.0.0.1:1"],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 1
    assert message in result.stderr
    assert not staged.exists()


@pytest.mark.parametrize(
    "edits",
    [
        {"tags_sha256": "2" * 64},
        {"graph_sha256": "2" * 64},
        {"tags_url": "https://example.com/releases/v0.1.0/r9lab-tags.sssom.tsv"},
        {"version": "0.1.1", "tags_url": "https://example.org/releases/v0.1.1/r9lab-tags.sssom.tsv"},
        {"endpoint": "http://127.0.0.1:2"},
    ],
)
def test_activate_rejects_edited_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edits: dict[str, str]
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    adapter = importlib.import_module("stage_tags")
    graph = Graph()
    monkeypatch.setattr(adapter, "read_back", lambda _base: graph)
    monkeypatch.setattr(adapter, "read_associations", lambda _base: (graph, [], []))
    endpoint = "http://127.0.0.1:1"
    metadata = {
        "version": "0.1.0",
        "tags_url": "https://example.org/releases/v0.1.0/r9lab-tags.sssom.tsv",
        "graph_sha256": "0" * 64,
        "tags_sha256": "1" * 64,
    }
    manifest = metadata | {
        "endpoint": endpoint,
        "correspondences": [],
        "association_count": 0,
        "snapshot_fingerprint": adapter.fingerprint(graph, graph, adapter.Release.parse(metadata), endpoint),
    }
    staged = tmp_path / "staged.json"
    active = tmp_path / "active.json"
    staged.write_text(json.dumps(manifest), encoding="utf-8")
    adapter.activate_snapshot(staged, active)
    original = active.read_bytes()
    staged.write_text(json.dumps(manifest | edits), encoding="utf-8")
    with pytest.raises(adapter.StageError, match="snapshot endpoint no longer matches"):
        adapter.activate_snapshot(staged, active)
    assert active.read_bytes() == original


@pytest.mark.parametrize("dangling_symlink", [False, True])
def test_stage_checks_output_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, dangling_symlink: bool
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    adapter = importlib.import_module("stage_tags")
    inputs = release_inputs(tmp_path, "0.1.0", "0.1.0")
    staged = tmp_path / "missing directory" / "staged.json"
    if dangling_symlink:
        staged = tmp_path / "staged.json"
        staged.symlink_to(tmp_path / "missing.json")
    monkeypatch.setattr(
        sys, "argv", [str(SCRIPT), "stage", *map(str, inputs), str(staged), "--url", "http://127.0.0.1:1"]
    )
    monkeypatch.setattr(adapter, "stage", lambda *_args: pytest.fail("PyST was called before reserving the output"))
    assert adapter.main() == (1 if dangling_symlink else 3)
    assert ("staged manifest already exists" if dangling_symlink else "missing directory") in capsys.readouterr().err
    assert not staged.exists()


def test_round_trip_checks_concepts_before_writing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    runner = importlib.import_module("round_trip")
    graph = Graph()
    scheme = URIRef(f"{BASE}materials/")
    concept = URIRef(f"{scheme}m9001")
    for predicate, value in [
        (RDF.type, SKOS.ConceptScheme),
        (SKOS.prefLabel, Literal("Replay materials", lang="en")),
        (SKOS.definition, Literal("Synthetic fixture", lang="en")),
        (BIBO.status, ACCEPTED),
        (DCTERMS.creator, URIRef("https://example.org/creator")),
        (DCTERMS.created, Literal("2026-11-28")),
        (OWL.versionInfo, Literal("0.1.0")),
    ]:
        graph.add((scheme, predicate, value))
    graph.add((concept, RDF.type, SKOS.Concept))
    graph.add((concept, SKOS.inScheme, scheme))
    graph.add((concept, BIBO.status, ACCEPTED))
    monkeypatch.setattr(runner, "call", lambda *_args: pytest.fail("PyST was called before checking the concepts"))
    with pytest.raises(ValueError, match=r"missing .*prefLabel"):
        runner.load(graph, "http://127.0.0.1:1")


def test_staging_transport_uses_no_proxy_or_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("http_proxy", "http://example.org:8080")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    runner = importlib.import_module("round_trip")
    redirects = []

    class RedirectReply(addinfourl):
        msg = "Found"

    def request(_handler: HTTPHandler, req: Request) -> addinfourl:
        redirects.append(req.full_url)
        if len(redirects) > 1:
            pytest.fail("staging transport followed a redirect")
        response_headers = Message()
        response_headers["Location"] = "http://example.org/status"
        return RedirectReply(BytesIO(b""), response_headers, req.full_url, 302)

    monkeypatch.setattr(HTTPHandler, "http_open", request)
    assert all(not handler.proxies for handler in runner.OPENER.handlers if isinstance(handler, ProxyHandler))
    with pytest.raises(runner.PySTRefusedError, match="302"):
        runner.call("http://127.0.0.1:1", "GET", "/api/v1/status/")
    assert redirects == ["http://127.0.0.1:1/api/v1/status/"]


def test_stage_refuses_an_extra_scheme(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    adapter = importlib.import_module("stage_tags")
    graph = Graph()
    other_scheme = URIRef(f"{BASE}unexpected/")
    actual = Graph().add((other_scheme, RDF.type, SKOS.ConceptScheme))
    monkeypatch.setattr(adapter, "call", lambda *_args: [])
    monkeypatch.setattr(adapter, "load", lambda *_args: None)
    monkeypatch.setattr(adapter, "load_associations", lambda *_args: None)
    monkeypatch.setattr(adapter, "read_back", lambda _base: actual)
    monkeypatch.setattr(adapter, "read_associations", lambda _base: (Graph(), [], []))
    release = adapter.Release("0.1.0", "0" * 64, "1" * 64, "https://example.org/releases/v0.1.0/r9lab-tags.sssom.tsv")
    with pytest.raises(adapter.StageError, match="vocabulary differs"):
        adapter.stage(graph, graph, release, "http://127.0.0.1:1")


def test_activate_preserves_pointer_when_filtered_lookup_breaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    adapter = importlib.import_module("stage_tags")
    tag = adapter.tag_iri("pc")
    assoc = URIRef(f"{BASE}pyst/association")
    correspondence = URIRef(f"{BASE}pyst/correspondence")
    target = URIRef(f"{BASE}materials/m0026")
    vocabulary = Graph().add((tag, SKOS.inScheme, adapter.VIEW["strings/"]))
    associations = Graph()
    associations.add((assoc, adapter.XKOS.sourceConcept, tag))
    associations.add((assoc, adapter.XKOS.sourceConcept, adapter.field_iri("material")))
    associations.add((assoc, adapter.XKOS.targetConcept, target))
    records = [{"@id": str(assoc)}]
    correspondences = [{"@id": str(correspondence)}]
    monkeypatch.setattr(adapter, "read_back", lambda _base: vocabulary)
    monkeypatch.setattr(adapter, "read_associations", lambda _base: (associations, correspondences, records))
    monkeypatch.setattr(adapter, "lookup", lambda *_args: None)
    endpoint = "http://127.0.0.1:1"
    metadata = {
        "version": "0.1.0",
        "tags_url": "https://example.org/releases/v0.1.0/r9lab-tags.sssom.tsv",
        "graph_sha256": "0" * 64,
        "tags_sha256": "1" * 64,
    }
    manifest = metadata | {
        "endpoint": endpoint,
        "correspondences": [str(correspondence)],
        "association_count": 1,
        "snapshot_fingerprint": adapter.fingerprint(
            vocabulary, associations, adapter.Release.parse(metadata), endpoint
        ),
    }
    staged = tmp_path / "staged.json"
    active = tmp_path / "active.json"
    staged.write_text(json.dumps(manifest), encoding="utf-8")
    active.write_text("previous snapshot\n", encoding="utf-8")
    with pytest.raises(adapter.StageError, match="field-qualified lookup"):
        adapter.activate_snapshot(staged, active)
    assert active.read_text(encoding="utf-8") == "previous snapshot\n"
