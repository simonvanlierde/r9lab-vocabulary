"""A W3C Reconciliation Service API 0.2 endpoint over the vocabulary, for OpenRefine and scripts.

`python -m r9lab_vocabulary.reconcile serve` serves it on 127.0.0.1:8742. It reads a release's
graph (`--graph r9lab-vocabulary.ttl`, or the graph `vocabulary/` builds) and tag mapping file
(`--tags r9lab-tags.sssom.tsv`) once at start, and keeps nothing between requests.

A query is matched against each concept's preferred label, its hidden labels (misspellings) and
the tags mapped to it. `SCORES` sets how much each kind of hit is worth. A candidate is a
`match` only when its score is at least `MATCH_AT` and no other candidate ties it, so a broad
tag such as "steel", or a label two schemes share, is offered but never accepted for the user.
Scores rank candidates; they are not probabilities and no match here has been validated.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import sys
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from rdflib import OWL, RDF, SKOS, Graph, URIRef

from r9lab_vocabulary import export, scheme
from r9lab_vocabulary.checks import read_sssom

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

# What a hit on each kind of label scores, out of 100. A tag hit takes its SSSOM predicate's
# score, less UNREVIEWED when no rater agreed with the row.
SCORES = {
    "id": 100,
    "prefLabel": 100,
    "skos:exactMatch": 95,
    "hiddenLabel": 90,
    "skos:closeMatch": 80,
    "skos:broadMatch": 70,
}
UNREVIEWED = 10
# A near spelling of a label, or one inside the other, scores that label's score times FUZZY
# percent times their similarity, so never above FUZZY.
FUZZY = 60
MIN_SIMILARITY = 0.8
MATCH_AT = 90
DEFAULT_LIMIT = 5
PORT = 8742
# The form field, or query string parameter, a batch comes in.
QUERIES = "queries"


def norm(text: str) -> str:
    """`text` folded to lower case, with runs of spaces, hyphens and underscores as one space."""
    return re.sub(r"[\s_-]+", " ", text.casefold()).strip()


@dataclass
class Index:
    """Every concept in use, by IRI, and the labels that find it."""

    concepts: dict[str, dict[str, Any]] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    # norm(label) -> [(concept IRI, how it was found, score)]
    labels: dict[str, list[tuple[str, str, int]]] = field(default_factory=dict)
    version: str = ""

    def add(self, label: str, iri: str, how: str, score: int) -> None:
        """Index `label` as finding `iri`, if that concept is in use."""
        if iri in self.concepts:
            self.labels.setdefault(norm(label), []).append((iri, how, score))


def build(graph: Graph, tags: Iterable[dict[str, str]] = (), curie_map: dict[str, str] | None = None) -> Index:
    """The index of `graph`'s concepts that are not deprecated, and of the tag rows that map to them."""
    index = Index(version=str(graph.value(URIRef(scheme.BASE), OWL.versionInfo) or ""))
    for s in graph.subjects(RDF.type, SKOS.ConceptScheme):
        index.types[str(s)] = str(graph.value(s, SKOS.prefLabel))
    for c in graph.subjects(RDF.type, SKOS.Concept):
        if graph.value(c, OWL.deprecated):  # an xsd:boolean Literal, false when "false"
            continue
        in_scheme = str(graph.value(c, SKOS.inScheme))
        index.concepts[str(c)] = {
            "id": str(c),
            "name": str(graph.value(c, SKOS.prefLabel)),
            "description": str(graph.value(c, SKOS.definition) or ""),
            "type": [{"id": in_scheme, "name": index.types.get(in_scheme, in_scheme)}],
        }
    for c in index.concepts:
        index.add(index.concepts[c]["name"], c, "prefLabel", SCORES["prefLabel"])
        for hidden in graph.objects(URIRef(c), SKOS.hiddenLabel):
            index.add(str(hidden), c, "hiddenLabel", SCORES["hiddenLabel"])
    prefixes = curie_map or {}
    for row in tags:
        prefix, _, local = row["object_id"].partition(":")
        score = SCORES.get(row["predicate_id"])
        if prefix not in prefixes or score is None:
            continue  # sssom:NoTermFound, or a predicate with no score
        reviewed = bool(row.get("reviewer_id"))
        how = f"tag {row['predicate_id']}" + ("" if reviewed else ", unreviewed")
        index.add(row["subject_label"], prefixes[prefix] + local, how, score - (0 if reviewed else UNREVIEWED))
    return index


def load(graph_path: Path | None, tags_path: Path | None) -> Index:
    """The index of a release's graph file (Turtle or JSON-LD), or of the graph `vocabulary/` builds, and tag file."""
    if graph_path is None:
        graph = export.to_graph(scheme.load(Path("vocabulary")), export.About(version("r9lab-vocabulary")))
    else:
        graph = Graph().parse(graph_path)
    if tags_path is None:
        return build(graph)
    meta, rows = read_sssom(tags_path)
    return build(graph, rows, meta.get("curie_map"))


def hits(index: Index, text: str) -> Iterator[tuple[str, str, int, float]]:
    """Each (concept IRI, how it was found, score, similarity) that `text` finds, a concept maybe more than once."""
    if text.strip() in index.concepts:
        yield text.strip(), "id", SCORES["id"], 1.0
    q = norm(text)
    for label, found in index.labels.items():
        similarity = 1.0 if label == q else SequenceMatcher(None, q, label).ratio()
        # Whole words of one inside the other ("copper wire", "copper") count however short the overlap.
        inside = f" {label} " in f" {q} " or f" {q} " in f" {label} "
        for iri, how, score in found:
            if label == q:
                yield iri, how, score, 1.0
            elif similarity >= MIN_SIMILARITY or inside:
                yield iri, f"near {how}", round(score * FUZZY / 100 * similarity), round(similarity, 3)


def candidates(index: Index, query: dict[str, Any]) -> list[dict[str, Any]]:
    """One reconciliation query's candidates, best first, cut to its `limit`."""
    text = query.get("query")
    if not isinstance(text, str) or not text.strip():
        return []  # a query by properties alone: the vocabulary has none to match
    raw = query.get("type")
    types = {t for t in ([raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []) if isinstance(t, str)}
    best: dict[str, tuple[int, str, float]] = {}
    for iri, how, score, similarity in hits(index, text):
        if (not types or index.concepts[iri]["type"][0]["id"] in types) and (score, how) > best.get(iri, (-1, ""))[:2]:
            best[iri] = (score, how, similarity)
    ranked = sorted(best.items(), key=lambda kv: (-kv[1][0], index.concepts[kv[0]]["name"], kv[0]))
    top = ranked[0][1][0] if ranked else 0
    unique = len(ranked) < 2 or ranked[1][1][0] < top
    limit = query.get("limit")
    limit = limit if isinstance(limit, int) and limit > 0 else DEFAULT_LIMIT
    return [
        {
            **index.concepts[iri],
            "score": score,
            "match": i == 0 and unique and score >= MATCH_AT,
            "features": [{"id": how, "value": similarity}],
        }
        for i, (iri, (score, how, similarity)) in enumerate(ranked[:limit])
    ]


def reconcile(index: Index, batch: dict[str, Any]) -> dict[str, Any]:
    """A reconciliation result batch: each query's id with its candidates."""
    return {key: {"result": candidates(index, q if isinstance(q, dict) else {})} for key, q in batch.items()}


def manifest(index: Index) -> dict[str, Any]:
    """The service manifest: the API version, the identifier and schema spaces, and each scheme as a type."""
    return {
        "versions": ["0.2"],
        "name": "R9lab vocabulary" + (f" {index.version}" if index.version else ""),
        "identifierSpace": scheme.BASE,
        "schemaSpace": str(SKOS.Concept),
        "documentation": "https://github.com/simonvanlierde/r9lab-vocabulary/blob/main/docs/reconcile.md",
        "serviceVersion": version("r9lab-vocabulary"),
        "defaultTypes": [{"id": iri, "name": name} for iri, name in sorted(index.types.items())],
    }


def handler(index: Index) -> type[BaseHTTPRequestHandler]:
    """A request handler answering GET and form POST on `/`, with CORS on every response, as 0.2 requires."""

    class Handler(BaseHTTPRequestHandler):
        def send(self, status: int, body: object) -> None:
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def answer(self, params: dict[str, list[str]]) -> None:
            if QUERIES not in params:
                self.send(200, manifest(index))
                return
            try:
                batch = json.loads(params[QUERIES][0])
            except json.JSONDecodeError as e:
                self.send(400, {"error": f"queries is not JSON: {e}"})
                return
            if not isinstance(batch, dict):
                self.send(400, {"error": "queries must be a JSON object of queries by id"})
                return
            self.send(200, reconcile(index, batch))

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path not in {"", "/"}:
                self.send(404, {"error": f"no such path: {url.path}"})
                return
            self.answer(parse_qs(url.query))

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            self.answer(parse_qs(self.rfile.read(length).decode()))

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

    return Handler


def main(argv: list[str] | None = None) -> int:
    """`serve` the endpoint until Ctrl-C."""
    parser = argparse.ArgumentParser(prog="python -m r9lab_vocabulary.reconcile", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="serve the endpoint until Ctrl-C")
    serve.add_argument(
        "--graph", type=Path, help="a release's r9lab-vocabulary.ttl or .jsonld (default: build vocabulary/)"
    )
    serve.add_argument("--tags", type=Path, default=Path("mappings/r9lab-tags.sssom.tsv"), help="the tag mapping file")
    serve.add_argument("--no-tags", action="store_true", help="match concept labels only")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    try:
        index = load(args.graph, None if args.no_tags else args.tags)
    except FileNotFoundError as e:
        sys.stderr.write(f"error: {e.filename}: missing\n")
        return 2
    server = ThreadingHTTPServer((args.host, args.port), handler(index))
    sys.stderr.write(f"{len(index.concepts)} concepts; serving http://{args.host}:{server.server_port}/\n")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
