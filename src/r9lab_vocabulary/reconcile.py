"""A W3C Reconciliation Service API 0.2 endpoint over the vocabulary, for OpenRefine and scripts.

`python -m r9lab_vocabulary.reconcile serve` serves it on 127.0.0.1:8742. It reads a release's
graph (`--graph r9lab-vocabulary.ttl`, or the graph `vocabulary/` builds) and tag mapping file
(`--tags r9lab-tags.sssom.tsv`) once at start, and keeps nothing between requests.

A query is matched against each concept's preferred label, its hidden labels (misspellings) and
the tags mapped to it. `SCORES` and `TAG_SCORES` set how much each kind of hit is worth. A candidate is a
`match` only when the query names a type, its score is at least `MATCH_AT` and no other candidate
ties it. So a broad tag such as "steel", a label two schemes share, or a product type named like a
part is offered but never accepted for the user.
Scores rank candidates; they are not probabilities and no match here has been validated.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import html
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit, urlunsplit

import yaml
from rdflib import OWL, RDF, SKOS, Graph, URIRef
from rdflib.exceptions import Error as RDFError

from r9lab_vocabulary import export, scheme
from r9lab_vocabulary.checks import read_sssom
from r9lab_vocabulary.curate import PUBLISHED, PUBLISHED_META

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from email.message import Message

# What a hit on each kind of label scores, out of 100. A tag hit takes its SSSOM predicate's
# score, less UNREVIEWED when no rater agreed with the row.
SCORES = {
    "id": 100,
    "prefLabel": 100,
    "hiddenLabel": 90,
}
TAG_SCORES = {
    "skos:exactMatch": 95,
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
SUGGEST_LIMIT = 10
PORT = 8742
# A form POST larger than this is refused. A batch of 10 queries, as OpenRefine sends, is under 2 KiB.
MAX_BODY = 1 << 20
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"
# The form field, or query string parameter, a batch comes in.
QUERIES = "queries"
SUGGEST = "/suggest/entity"
PREFIX = "prefix"
PREVIEW = "/preview"
PREVIEW_ID = "id"
# The iframe OpenRefine shows a preview in, in pixels.
PREVIEW_SIZE = {"width": 400, "height": 200}
PROXY_SCHEMES = {"http", "https"}
# A host name or IPv4 address, or an IPv6 address in brackets, with an optional port.
HOST = re.compile(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?")


def norm(text: str) -> str:
    """`text` in Unicode NFKC, folded to lower case, with each run of spaces and punctuation as one space."""
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


@dataclass
class Index:
    """Every concept in use, by IRI, and the labels that find it."""

    concepts: dict[str, dict[str, Any]] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    # norm(label) -> [(concept IRI, how it was found, score)]
    labels: dict[str, list[tuple[str, str, int]]] = field(default_factory=dict)
    # concept IRI -> the IRIs of its broader concepts in use
    broader: dict[str, list[str]] = field(default_factory=dict)
    version: str = ""

    def add(self, label: str, iri: str, how: str, score: int) -> None:
        """Index `label` as finding `iri`, if that concept is in use."""
        if iri in self.concepts:
            self.labels.setdefault(norm(label), []).append((iri, how, score))


def build(graph: Graph, tags: Iterable[dict[str, str]] = (), curie_map: dict[str, str] | None = None) -> Index:
    """The index of `graph`'s concepts that are not deprecated, and of the tag rows that map to them."""
    index = Index(version=str(graph.value(URIRef(scheme.BASE), OWL.versionInfo, any=False) or ""))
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
        index.broader[c] = sorted(b for b in map(str, graph.objects(URIRef(c), SKOS.broader)) if b in index.concepts)
        index.add(index.concepts[c]["name"], c, "prefLabel", SCORES["prefLabel"])
        for hidden in graph.objects(URIRef(c), SKOS.hiddenLabel):
            index.add(str(hidden), c, "hiddenLabel", SCORES["hiddenLabel"])
    _add_tags(index, tags, curie_map or {})
    return index


def _add_tags(index: Index, tags: Iterable[dict[str, str]], prefixes: dict[str, str]) -> None:
    for row in tags:
        prefix, _, local = row["object_id"].partition(":")
        score = TAG_SCORES.get(row["predicate_id"])
        if prefix not in prefixes or score is None:
            continue  # sssom:NoTermFound, or a predicate with no score
        reviewed = bool(row.get("reviewer_id"))
        how = f"tag {row['predicate_id']}" + ("" if reviewed else ", unreviewed")
        index.add(row["subject_label"], prefixes[prefix] + local, how, score - (0 if reviewed else UNREVIEWED))


def load(graph_path: Path | None, tags_path: Path | None) -> Index:
    """The index of a release's graph file (Turtle or JSON-LD), or of the graph `vocabulary/` builds, and tag file."""
    if graph_path is None:
        graph = export.to_graph(scheme.load(Path("vocabulary")), export.About(version("r9lab-vocabulary")))
    else:
        graph = Graph().parse(graph_path)
    index = build(graph)
    if graph_path is not None and not any(c["type"][0]["id"] in index.types for c in index.concepts.values()):
        msg = f"{graph_path}: the vocabulary graph needs a live concept in a concept scheme"
        raise ValueError(msg)
    if tags_path is None:
        return index
    meta, rows = read_sssom(tags_path)
    if not isinstance(meta, dict) or meta.get("mapping_set_id") != PUBLISHED_META["mapping_set_id"]:
        msg = f"{tags_path}: mapping_set_id must identify the R9lab tag mappings ({PUBLISHED_META['mapping_set_id']})"
        raise ValueError(msg)
    tag_version = meta.get("mapping_set_version")
    if not index.version or index.version != tag_version:
        msg = f"{tags_path}: mapping_set_version {tag_version!r} must match graph version {index.version!r}"
        raise ValueError(msg)
    prefixes = meta.get("curie_map")
    if not isinstance(prefixes, dict) or not all(isinstance(v, str) for v in prefixes.values()):
        msg = f"{tags_path}: curie_map must map prefixes to IRI strings"
        raise ValueError(msg)
    if missing := {"object_id", "predicate_id", "subject_label"} - set(rows.fieldnames or ()):
        msg = f"{tags_path}: missing tag columns {', '.join(sorted(missing))}"
        raise ValueError(msg)
    _add_tags(index, rows, prefixes)
    return index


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
    # Without a type, a product type can win over a part of the same name, so nothing is accepted.
    unique = bool(types) and (len(ranked) < 2 or ranked[1][1][0] < top)
    limit = query.get("limit")
    limit = limit if type(limit) is int and limit > 0 else DEFAULT_LIMIT  # not a bool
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


def suggest(index: Index, prefix: str, type_: str | None = None, cursor: int = 0) -> dict[str, Any]:
    """Suggest an exact concept IRI or search labels and mapped tags for `prefix`.

    OpenRefine's "Search for match" calls this as the user types.
    """
    q = norm(prefix)
    found: dict[str, int] = {}
    if (iri := prefix.strip()) in index.concepts:
        found[iri] = -1
    for label, hits_ in index.labels.items():
        if q and q in label:
            for iri, _, _ in hits_:
                found[iri] = min(found.get(iri, 1), 0 if label.startswith(q) else 1)
    eligible = (iri for iri in found if not type_ or index.concepts[iri]["type"][0]["id"] == type_)
    ranked = sorted(eligible, key=lambda iri: (found[iri], index.concepts[iri]["name"], iri))
    return {
        "result": [
            {k: index.concepts[iri][k] for k in ("id", "name", "description")}
            | {"notable": index.concepts[iri]["type"]}
            for iri in ranked[cursor : cursor + SUGGEST_LIMIT]
        ]
    }


def preview(index: Index, iri: str) -> str | None:
    """A small HTML page with the concept's label, definition, scheme and broader concepts, or None."""
    concept = index.concepts.get(iri)
    if concept is None:
        return None
    e = html.escape
    broader = ", ".join(e(index.concepts[b]["name"]) for b in index.broader.get(iri, []))
    rows = [f"<h1>{e(concept['name'])}</h1>", f"<p>{e(concept['description'])}</p>"]
    rows.append(f"<p>Scheme: {e(concept['type'][0]['name'])}</p>")
    if broader:
        rows.append(f"<p>Broader: {broader}</p>")
    style = "body{font:14px/1.4 sans-serif;margin:8px}h1{font-size:16px;margin:0 0 4px}p{margin:4px 0}"
    return (
        f'<!doctype html><html><head><meta charset="utf-8"><title>{e(concept["name"])}</title>'
        f"<style>{style}</style></head><body>{''.join(rows)}</body></html>"
    )


def manifest(index: Index, base_url: str) -> dict[str, Any]:
    """The service manifest: the API version, the identifier and schema spaces, each scheme as a type, and suggest."""
    return {
        "versions": ["0.2"],
        "name": "R9lab vocabulary" + (f" {index.version}" if index.version else ""),
        "identifierSpace": scheme.BASE,
        "schemaSpace": str(SKOS.Concept),
        "documentation": "https://github.com/simonvanlierde/r9lab-vocabulary/blob/main/docs/reconcile.md",
        "serviceVersion": version("r9lab-vocabulary"),
        "defaultTypes": [{"id": iri, "name": name} for iri, name in sorted(index.types.items())],
        # OpenRefine offers "Search for match" only with an entity suggest service, and needs its full URL.
        "suggest": {"entity": {"service_url": base_url, "service_path": SUGGEST}},
        "preview": {"url": base_url + PREVIEW + "?id={{id}}", **PREVIEW_SIZE},
    }


def whole(text: str) -> int | None:
    """Parse ASCII digits, capping long values beyond any possible body or result list."""
    if not text.isascii() or not text.isdigit():
        return None
    digits = text.lstrip("0") or "0"
    return sys.maxsize if len(digits) > len(str(sys.maxsize)) else int(digits)


def _invalid_constant(text: str) -> None:
    msg = f"{text} is not a JSON number"
    raise ValueError(msg)


def _post_error(length: int | None, content_type: str) -> tuple[int, dict[str, str]] | None:
    if length is None:
        return 411, {"error": "a POST needs a Content-Length"}
    if length > MAX_BODY:
        return 413, {"error": f"a POST holds at most {MAX_BODY} bytes; send the batch in parts"}
    if content_type != FORM_CONTENT_TYPE:
        return 415, {"error": "send an application/x-www-form-urlencoded body with a queries field"}
    return None


def _preview_response(index: Index, params: dict[str, list[str]]) -> tuple[int, dict[str, Any] | str]:
    if PREVIEW_ID not in params:
        return 400, {"error": "preview needs an id"}
    page = preview(index, params[PREVIEW_ID][0])
    return (200, page) if page is not None else (404, {"error": "no such concept"})


def _suggest_response(index: Index, params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    cursor = whole(params.get("cursor", ["0"])[0])
    if PREFIX not in params or cursor is None:
        return 400, {"error": "suggest needs a prefix, and a cursor that is a whole number"}
    return 200, suggest(index, params[PREFIX][0], params.get("type", [None])[0], cursor)


def respond(
    index: Index, path: str, params: dict[str, list[str]], base_url: str, *, post: bool = False
) -> tuple[int, dict[str, Any] | str]:
    """The status and body, JSON or a preview's HTML, for a request to `path` with form or query string `params`."""
    if path == PREVIEW:
        return _preview_response(index, params)
    if path == SUGGEST:
        return _suggest_response(index, params)
    if path not in {"", "/"}:
        return 404, {"error": f"no such path: {path}"}
    if not post and QUERIES not in params:
        return 200, manifest(index, base_url)
    try:
        batch = json.loads(params.get(QUERIES, [""])[0], parse_constant=_invalid_constant)
    except ValueError, RecursionError:
        batch = None
    if not isinstance(batch, dict) or not all(isinstance(query, dict) for query in batch.values()):
        return 400, {"error": "queries must be a JSON object of queries by id"}
    return 200, reconcile(index, batch)


def _forwarded(value: str | None) -> str:
    # A proxy appends to a header the client already sent, so only the last value is the proxy's own.
    return (value or "").rpartition(",")[2].strip()


def base_url(headers: Message, direct_host: str, *, trust_proxy: bool) -> str:
    """The scheme and host clients reach this service at, for the URLs in the manifest.

    Only behind a trusted proxy are X-Forwarded-Proto and X-Forwarded-Host read. Without that,
    any client could make the manifest point elsewhere. Invalid values fall back to the direct ones.
    """
    scheme_, host = "http", headers.get("Host") or direct_host
    if trust_proxy:
        proto, forwarded_host = (
            _forwarded(headers.get("X-Forwarded-Proto")).lower(),
            _forwarded(headers.get("X-Forwarded-Host")),
        )
        if proto in PROXY_SCHEMES:
            scheme_ = proto
        if HOST.fullmatch(forwarded_host):
            host = forwarded_host
    return urlunsplit((scheme_, host, "", "", ""))


def handler(index: Index, *, trust_proxy: bool = False) -> type[BaseHTTPRequestHandler]:
    """A request handler answering GET and form POST, with CORS on every response, as 0.2 requires."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - stdlib keyword argument
            """Omit request lines, including any query text from OpenRefine."""

        trust_proxy: bool

        def send(self, status: int, body: object) -> None:
            page = isinstance(body, str)
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{'text/html' if page else 'application/json'}; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def answer(self, path: str, form: str | bytes, *, post: bool = False) -> None:
            try:
                fields = form.decode() if isinstance(form, bytes) else form
                params = parse_qs(fields, keep_blank_values=True, errors="strict")
            except UnicodeDecodeError:
                self.send(400, {"error": "form fields must be UTF-8"})
                return
            # Host comes from the client, but only names this service back to it in the manifest.
            direct = "{}:{}".format(*self.connection.getsockname()[:2])
            base = base_url(self.headers, direct, trust_proxy=self.trust_proxy)
            self.send(*respond(index, path, params, base, post=post))

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            self.answer(url.path, url.query)

        def do_POST(self) -> None:
            length = whole(self.headers.get("Content-Length", ""))
            if error := _post_error(length, self.headers.get_content_type()):
                self.send(*error)
                return
            self.answer(urlsplit(self.path).path, self.rfile.read(length), post=True)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

    Handler.trust_proxy = trust_proxy
    return Handler


class Server(ThreadingHTTPServer):
    """The threaded server, with a listen backlog that holds a burst of parallel requests."""

    # The stdlib default of 5 resets connections when a client opens a few dozen at once.
    request_queue_size = 64


def main(argv: list[str] | None = None) -> int:
    """`serve` the endpoint until Ctrl-C."""
    parser = argparse.ArgumentParser(prog="python -m r9lab_vocabulary.reconcile", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="serve the endpoint until Ctrl-C")
    serve.add_argument(
        "--graph", type=Path, help="a release's r9lab-vocabulary.ttl or .jsonld (default: build vocabulary/)"
    )
    serve.add_argument("--tags", type=Path, default=PUBLISHED, help="the tag mapping file")
    serve.add_argument("--no-tags", action="store_true", help="match concept labels only")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=PORT)
    serve.add_argument(
        "--trust-proxy",
        action="store_true",
        help="take the manifest URLs from X-Forwarded-Proto and X-Forwarded-Host, set by a proxy in front",
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    try:
        index = load(args.graph, None if args.no_tags else args.tags)
    except FileNotFoundError as e:
        sys.stderr.write(f"error: {e.filename}: missing\n")
        return 2
    except (ValueError, SyntaxError, RDFError, yaml.YAMLError, csv.Error, KeyError) as e:
        sys.stderr.write(f"error: {e}\n")
        return 2
    except OSError as e:
        sys.stderr.write(f"error: {e}\n")
        return 3
    try:
        with Server((args.host, args.port), handler(index, trust_proxy=args.trust_proxy)) as server:
            sys.stderr.write(f"{len(index.concepts)} concepts; serving http://{args.host}:{server.server_port}/\n")
            with contextlib.suppress(KeyboardInterrupt):
                server.serve_forever()
    except OSError as e:
        sys.stderr.write(f"error: cannot serve on {args.host}:{args.port}: {e}\n")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
