"""A W3C Reconciliation Service API 0.2 endpoint over the vocabulary, for OpenRefine and scripts.

`python -m r9lab_vocabulary.reconcile serve` serves it on 127.0.0.1:8742. It reads a release's
graph (`--graph r9lab-vocabulary.ttl`, or the graph `vocabulary/` builds) and tag mapping file
(`--tags r9lab-tags.sssom.tsv`) once at start, and keeps nothing between requests.

A query is matched against each concept's preferred and alternative labels in every language, its
hidden labels (misspellings), and the tags mapped to it. `--aliases` adds the labels of another
graph, such as language-tagged `skos:altLabel`s kept outside the vocabulary. A candidate's `name` is
its preferred label in the language the request asks for (a `lang` parameter, else the
Accept-Language header), else in English.

`SCORES` and `TAG_SCORES` set how much each kind of hit is worth. A candidate is a `match` only
when its score is at least `MATCH_AT` and no other candidate ties it, so a broad tag such as
"steel", or a label two schemes share, is offered but never accepted for the user. Scores rank
candidates; they are not probabilities and no match here has been validated.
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
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import yaml
from rdflib import OWL, RDF, SKOS, Graph, Node, URIRef
from rdflib.exceptions import Error as RDFError

from r9lab_vocabulary import export, scheme
from r9lab_vocabulary.checks import read_sssom
from r9lab_vocabulary.curate import PUBLISHED, PUBLISHED_META

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

# What a hit on each kind of label scores, out of 100. A tag hit takes its SSSOM predicate's
# score, less UNREVIEWED when no rater agreed with the row.
SCORES = {
    "id": 100,
    "prefLabel": 100,
    # An alternative label is a reviewed synonym, the same claim as a reviewed exact tag.
    "altLabel": 95,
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
# A query longer than this, in characters, is not a name and gets no candidates.
MAX_QUERY = 500
DEFAULT_LIMIT = 5
SUGGEST_LIMIT = 10
PORT = 8742
# A form POST larger than this is refused. A batch of 10 queries, as OpenRefine sends, is under 2 KiB.
MAX_BODY = 1 << 20
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"
# The form field, or query string parameter, a batch comes in.
QUERIES = "queries"
SUGGEST = "/suggest/entity"
SUGGEST_TYPE = "/suggest/type"
SUGGEST_PROPERTY = "/suggest/property"
PREFIX = "prefix"
PREVIEW = "/preview"
PREVIEW_ID = "id"
# The iframe OpenRefine shows a preview in, in pixels.
PREVIEW_SIZE = {"width": 400, "height": 200}
# The preview may only show its own inline style: no scripts, images, frames or forms.
PREVIEW_POLICY = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
PROPOSE = "/properties"
TYPE = "type"
# The form field, or query string parameter, a data extension query comes in.
EXTEND = "extend"
# What data extension can fetch for a concept: property IRI -> (name, description).
PROPERTIES = {
    str(SKOS.altLabel): ("alternative label", "Synonyms, in the language of the lang setting"),
    str(SKOS.notation): ("notation", "The concept's code in its scheme, where it has one"),
    str(SKOS.broader): ("broader concept", "The concepts directly above this one in its scheme"),
}
LANG_SETTING = {
    "type": "text",
    "name": "lang",
    "label": "Language",
    "default": export.LANG,
    "help_text": "A language tag, such as nl or de-CH, for alternative labels and broader names; empty for all",
}


def norm(text: str) -> str:
    """`text` in Unicode NFKC, folded to lower case, with each run of spaces and punctuation as one space."""
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


@dataclass
class Index:
    """Every concept in use, by IRI, and the labels that find it."""

    concepts: dict[str, dict[str, Any]] = field(default_factory=dict)
    # concept IRI -> {language tag: preferred label}; "" for a label without a language
    names: dict[str, dict[str, str]] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    # norm(label) -> [(concept IRI, how it was found, score)]
    labels: dict[str, list[tuple[str, str, int]]] = field(default_factory=dict)
    # concept IRI -> the IRIs of its broader concepts in use
    broader: dict[str, list[str]] = field(default_factory=dict)
    # concept IRI -> [(language tag, alternative label)], "" for no language
    alt: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    notations: dict[str, list[str]] = field(default_factory=dict)
    version: str = ""

    def add(self, label: str, iri: str, how: str, score: int) -> None:
        """Index `label` as finding `iri`, if that concept is in use."""
        if iri in self.concepts:
            self.labels.setdefault(norm(label), []).append((iri, how, score))


def build(graph: Graph, tags: Iterable[dict[str, str]] = (), curie_map: dict[str, str] | None = None) -> Index:
    """The index of `graph`'s concepts that are not deprecated, and of the tag rows that map to them."""
    index = Index(version=str(graph.value(URIRef(scheme.BASE), OWL.versionInfo, any=False) or ""))
    for s in graph.subjects(RDF.type, SKOS.ConceptScheme):
        index.types[str(s)] = pick(_names(graph, s), [export.LANG])
    for c in graph.subjects(RDF.type, SKOS.Concept):
        if graph.value(c, OWL.deprecated):  # an xsd:boolean Literal, false when "false"
            continue
        in_scheme = str(graph.value(c, SKOS.inScheme))
        index.names[str(c)] = _names(graph, c)
        index.concepts[str(c)] = {
            "id": str(c),
            "name": pick(index.names[str(c)], [export.LANG]),
            "description": str(graph.value(c, SKOS.definition) or ""),
            "type": [{"id": in_scheme, "name": index.types.get(in_scheme, in_scheme)}],
        }
    for c in index.concepts:
        node = URIRef(c)
        index.broader[c] = sorted(b for b in map(str, graph.objects(node, SKOS.broader)) if b in index.concepts)
        index.alt[c] = sorted({(_lang(lab), str(lab)) for lab in graph.objects(node, SKOS.altLabel)})
        index.notations[c] = sorted(map(str, graph.objects(node, SKOS.notation)))
        for kind in ("prefLabel", "altLabel", "hiddenLabel"):
            for label in sorted({str(lab) for lab in graph.objects(URIRef(c), SKOS[kind])}):
                index.add(label, c, kind, SCORES[kind])
    _add_tags(index, tags, curie_map or {})
    return index


def _lang(label: Node) -> str:
    return str(getattr(label, "language", None) or "")


def _names(graph: Graph, node: Node) -> dict[str, str]:
    """`node`'s preferred labels by language tag, "" for none; of two in one language, the first in sort order."""
    labels = sorted(graph.objects(node, SKOS.prefLabel), key=str, reverse=True)
    return {_lang(label): str(label) for label in labels}


def pick(names: dict[str, str], langs: list[str]) -> str:
    """The label in the first of `langs` that `names` has, else English, else no language, else any.

    A tag such as "de-CH" falls back to its base language, "de", before the next tag.
    """
    for lang in [*langs, export.LANG]:
        for tag in (lang, lang.partition("-")[0]):
            if tag in names:
                return names[tag]
    return names.get("", names[min(names)]) if names else ""


def accepted(header: str) -> list[str]:
    """The language tags of an Accept-Language header, most wanted first; "*" and q=0 left out."""
    ranked = []
    for i, part in enumerate(header.split(",")):
        tag, _, params = part.strip().partition(";")
        q = params.strip().removeprefix("q=")
        try:
            weight = float(q) if params else 1.0
        except ValueError:
            continue
        if tag not in {"", "*"} and weight > 0:
            ranked.append((-weight, i, tag.strip().lower()))
    return [tag for *_, tag in sorted(ranked)]


def _add_tags(index: Index, tags: Iterable[dict[str, str]], prefixes: dict[str, str]) -> None:
    for row in tags:
        prefix, _, local = row["object_id"].partition(":")
        score = TAG_SCORES.get(row["predicate_id"])
        if prefix not in prefixes or score is None:
            continue  # sssom:NoTermFound, or a predicate with no score
        reviewed = bool(row.get("reviewer_id"))
        how = f"tag {row['predicate_id']}" + ("" if reviewed else ", unreviewed")
        index.add(row["subject_label"], prefixes[prefix] + local, how, score - (0 if reviewed else UNREVIEWED))


def load(graph_path: Path | None, tags_path: Path | None, aliases_path: Path | None = None) -> Index:
    """The index of a release's graph file (Turtle or JSON-LD), or of the graph `vocabulary/` builds, and tag file.

    `aliases_path` is a graph whose `skos:prefLabel`, `skos:altLabel` and `skos:hiddenLabel` triples
    are indexed as if the vocabulary graph held them.
    """
    if graph_path is None:
        graph = export.to_graph(scheme.load(Path("vocabulary")), export.About(version("r9lab-vocabulary")))
    else:
        graph = Graph().parse(graph_path)
    if aliases_path is not None:
        _add_labels(graph, Graph().parse(aliases_path))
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


def _add_labels(graph: Graph, aliases: Graph) -> None:
    for p in (SKOS.prefLabel, SKOS.altLabel, SKOS.hiddenLabel):
        for triple in aliases.triples((None, p, None)):
            graph.add(triple)


def hits(index: Index, text: str) -> Iterator[tuple[str, str, int, float]]:
    """Each (concept IRI, how it was found, score, similarity) that `text` finds, a concept maybe more than once."""
    if text.strip() in index.concepts:
        yield text.strip(), "id", SCORES["id"], 1.0
    q = norm(text)
    for iri, how, score in index.labels.get(q, ()):
        yield iri, how, score, 1.0
    padded, counts = f" {q} ", Counter(q)
    # Label lengths whose real_quick_ratio() with q, a bound on ratio(), reaches MIN_SIMILARITY.
    # Divided as ratio() divides, so a pair exactly at the bar is not lost to rounding.
    lengths = {n for n in range(len(q) * 2 + 1) if 2.0 * min(n, len(q)) / ((n + len(q)) or 1) >= MIN_SIMILARITY}
    for label, found in index.labels.items():
        # Whole words of one inside the other ("copper wire", "copper") count however short the overlap.
        inside = f" {label} " in padded or padded in f" {label} "
        if label == q or not (inside or (len(label) in lengths and near(counts, label))):
            continue
        similarity = SequenceMatcher(None, q, label).ratio()
        if similarity >= MIN_SIMILARITY or inside:
            for iri, how, score in found:
                yield iri, f"near {how}", round(score * FUZZY / 100 * similarity), round(similarity, 3)


@cache
def _counts(label: str) -> Counter[str]:
    return Counter(label)


def near(counts: Counter[str], label: str) -> bool:
    """Whether `label` may be MIN_SIMILARITY similar to the query whose characters are `counts`.

    This is `difflib`'s `quick_ratio()`, an upper bound on `ratio()` from the characters both
    share, and much cheaper: `ratio()` against every label used to take most of a query's time.
    """
    label_counts = _counts(label)  # labels only: caching queries would grow without bound
    shared = sum(min(n, label_counts[ch]) for ch, n in counts.items())
    return 2.0 * shared / (counts.total() + len(label)) >= MIN_SIMILARITY


def candidates(index: Index, query: dict[str, Any], langs: list[str] | None = None) -> list[dict[str, Any]]:
    """One reconciliation query's candidates, best first, cut to its `limit`, named in the first of `langs` found."""
    text = query.get("query")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_QUERY:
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
    limit = limit if type(limit) is int and limit > 0 else DEFAULT_LIMIT  # not a bool
    return [
        {
            **index.concepts[iri],
            "name": pick(index.names.get(iri, {}), langs or []) or index.concepts[iri]["name"],
            "score": score,
            "match": i == 0 and unique and score >= MATCH_AT,
            "features": [{"id": how, "value": similarity}],
        }
        for i, (iri, (score, how, similarity)) in enumerate(ranked[:limit])
    ]


def reconcile(index: Index, batch: dict[str, Any], langs: list[str] | None = None) -> dict[str, Any]:
    """A reconciliation result batch: each query's id with its candidates, named in the first of `langs` they have."""
    return {key: {"result": candidates(index, q if isinstance(q, dict) else {}, langs)} for key, q in batch.items()}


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


def _listed(items: Iterable[dict[str, str]], prefix: str, cursor: int) -> dict[str, Any]:
    """A suggest response of the `items` whose name holds `prefix`, or whose id is it, from `cursor` on."""
    q = norm(prefix)
    found = [item for item in items if q in norm(item["name"]) or prefix.strip() == item["id"]]
    return {"result": found[cursor : cursor + SUGGEST_LIMIT]}


def suggest_types(index: Index, prefix: str, cursor: int = 0) -> dict[str, Any]:
    """The schemes whose title holds `prefix`, for OpenRefine's type field."""
    schemes = sorted(index.types.items(), key=lambda kv: (kv[1], kv[0]))
    return _listed(({"id": iri, "name": name} for iri, name in schemes), prefix, cursor)


def _properties() -> list[dict[str, str]]:
    return [{"id": iri, "name": name, "description": about} for iri, (name, about) in PROPERTIES.items()]


def suggest_properties(prefix: str, cursor: int = 0) -> dict[str, Any]:
    """The data extension properties whose name holds `prefix`."""
    return _listed(_properties(), prefix, cursor)


def propose(index: Index, type_: str, limit: int | None = None) -> dict[str, Any]:
    """The properties data extension offers for concepts of scheme `type_`: the same for every scheme."""
    found = _properties() if type_ in index.types else []
    return {"type": type_, "properties": found[:limit]} | ({} if limit is None else {"limit": limit})


def _within(tag: str, lang: str) -> bool:
    """Whether language tag `tag` is `lang` or a variant of it; every tag is within ""."""
    return not lang or tag.lower() == lang or tag.lower().startswith(lang + "-")


def _values(index: Index, iri: str, prop: str, lang: str) -> list[dict[str, str]]:
    if iri not in index.concepts:
        return []
    if prop == str(SKOS.altLabel):
        return [{"str": label} for tag, label in index.alt[iri] if _within(tag, lang)]
    if prop == str(SKOS.notation):
        return [{"str": notation} for notation in index.notations[iri]]
    return [{"id": b, "name": pick(index.names[b], [lang] if lang else [])} for b in index.broader[iri]]


def _setting(prop: dict[str, Any]) -> str:
    lang = prop.get("settings", {}).get(LANG_SETTING["name"], export.LANG)
    return lang.strip().lower() if isinstance(lang, str) else export.LANG


def extend(index: Index, query: dict[str, Any]) -> dict[str, Any]:
    """A data extension response: each id's values of each asked property, [] for an id not in use.

    `query` must be valid: see `_extension_error`.
    """
    props = {p["id"]: _setting(p) for p in query["properties"]}
    return {
        "meta": [{"id": prop, "name": PROPERTIES[prop][0]} for prop in props],
        "rows": {iri: {prop: _values(index, iri, prop, lang) for prop, lang in props.items()} for iri in query["ids"]},
    }


def _extension_error(query: dict[str, Any]) -> str | None:
    ids, props = query.get("ids"), query.get("properties")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        return "extend needs ids, a list of concept IRIs"
    if not isinstance(props, list) or not all(isinstance(p, dict) for p in props):
        return "extend needs properties, a list of objects with an id"
    for p in props:
        if not isinstance(p.get("id"), str) or p["id"] not in PROPERTIES:
            return f"no such property: {p.get('id')}; ask {PROPOSE} for the properties"
        if not isinstance(p.get("settings", {}), dict):
            return "a property's settings must be a JSON object"
    return None


def preview(index: Index, iri: str, langs: list[str] | None = None) -> str | None:
    """A small HTML page with the concept's label, alternative labels, definition and broader concepts, or None.

    Every value is escaped: labels can come from an `--aliases` graph no one reviewed.
    """
    concept = index.concepts.get(iri)
    if concept is None:
        return None
    e = html.escape
    name = pick(index.names[iri], langs or [])
    rows = [f"<h1>{e(name)}</h1>", f"<p>{e(concept['description'])}</p>"]
    if alt := index.alt[iri]:
        labels = ", ".join(f"{e(label)} ({e(tag)})" if tag else e(label) for tag, label in alt)
        rows.append(f"<p>Also: {labels}</p>")
    if broader := index.broader[iri]:
        names = "".join(f"<li>{e(pick(index.names[b], langs or []))}</li>" for b in broader)
        rows.append(f"<p>Broader:</p><ul>{names}</ul>")
    rows.append(f"<p>Scheme: {e(concept['type'][0]['name'])}</p>")
    style = "body{font:14px/1.4 sans-serif;margin:8px}h1{font-size:16px;margin:0 0 4px}p,ul{margin:4px 0}"
    return (
        f'<!doctype html><html><head><meta charset="utf-8"><title>{e(name)}</title>'
        f"<style>{style}</style></head><body>{''.join(rows)}</body></html>"
    )


def manifest(index: Index, base_url: str) -> dict[str, Any]:
    """The service manifest: the API version, the identifier and schema spaces, each scheme as a type, and services."""
    suggest_paths = {"entity": SUGGEST, "type": SUGGEST_TYPE, "property": SUGGEST_PROPERTY}
    preview_url = base_url + PREVIEW + "?" + PREVIEW_ID + "={{id}}"
    return {
        "versions": ["0.2"],
        "name": "R9lab vocabulary" + (f" {index.version}" if index.version else ""),
        "identifierSpace": scheme.BASE,
        "schemaSpace": str(SKOS.Concept),
        "documentation": "https://github.com/simonvanlierde/r9lab-vocabulary/blob/main/docs/reconcile.md",
        "serviceVersion": version("r9lab-vocabulary"),
        "defaultTypes": [{"id": iri, "name": name} for iri, name in sorted(index.types.items())],
        # Clients percent-encode the id into the template, so a bare "{{id}}" would not give the concept IRI.
        "view": {"url": preview_url},
        "preview": {"url": preview_url, **PREVIEW_SIZE},
        # OpenRefine offers "Search for match" only with an entity suggest service, and needs its full URL.
        "suggest": {kind: {"service_url": base_url, "service_path": path} for kind, path in suggest_paths.items()},
        "extend": {
            "propose_properties": {"service_url": base_url, "service_path": PROPOSE},
            "property_settings": [LANG_SETTING],
        },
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


def _preview_response(index: Index, params: dict[str, list[str]], langs: list[str]) -> tuple[int, dict[str, Any] | str]:
    if PREVIEW_ID not in params:
        return 400, {"error": "preview needs an id"}
    page = preview(index, params[PREVIEW_ID][0], langs)
    return (200, page) if page is not None else (404, {"error": "no such concept"})


def _suggest_response(index: Index, path: str, params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    cursor = whole(params.get("cursor", ["0"])[0])
    if PREFIX not in params or cursor is None:
        return 400, {"error": "suggest needs a prefix, and a cursor that is a whole number"}
    prefix = params[PREFIX][0]
    if path == SUGGEST_TYPE:
        return 200, suggest_types(index, prefix, cursor)
    if path == SUGGEST_PROPERTY:
        return 200, suggest_properties(prefix, cursor)
    return 200, suggest(index, prefix, params.get(TYPE, [None])[0], cursor)


def _propose_response(index: Index, params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    limit = whole(params.get("limit", ["0"])[0])
    if TYPE not in params or limit is None:
        return 400, {"error": "a property proposal needs a type, and a limit that is a whole number"}
    return 200, propose(index, params[TYPE][0], limit or None)


def _extend_response(index: Index, params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    try:
        query = json.loads(params[EXTEND][0], parse_constant=_invalid_constant)
    except ValueError, RecursionError:
        query = None
    if not isinstance(query, dict):
        return 400, {"error": "extend must be a JSON object with ids and properties"}
    if error := _extension_error(query):
        return 400, {"error": error}
    return 200, extend(index, query)


def respond(
    index: Index,
    path: str,
    params: dict[str, list[str]],
    base_url: str,
    *,
    post: bool = False,
    accept_language: str = "",
) -> tuple[int, dict[str, Any] | str]:
    """The status and body, JSON or a preview's HTML, for a request to `path` with form or query string `params`.

    Candidates and previews are named in the `lang` parameter's language, else in the Accept-Language header's.
    """
    langs = [params["lang"][0].strip().lower()] if params.get("lang", [""])[0].strip() else accepted(accept_language)
    if path == PREVIEW:
        return _preview_response(index, params, langs)
    if path in {SUGGEST, SUGGEST_TYPE, SUGGEST_PROPERTY}:
        return _suggest_response(index, path, params)
    if path == PROPOSE:
        return _propose_response(index, params)
    if path not in {"", "/"}:
        return 404, {"error": f"no such path: {path}"}
    return _root_response(index, params, base_url, langs, post=post)


def _root_response(
    index: Index, params: dict[str, list[str]], base_url: str, langs: list[str], *, post: bool
) -> tuple[int, dict[str, Any]]:
    """A data extension, the manifest, or a reconciliation batch, by the fields of a request to the root."""
    if EXTEND in params:
        return _extend_response(index, params)
    if not post and QUERIES not in params:
        return 200, manifest(index, base_url)
    try:
        batch = json.loads(params.get(QUERIES, [""])[0], parse_constant=_invalid_constant)
    except ValueError, RecursionError:
        batch = None
    if not isinstance(batch, dict) or not all(isinstance(query, dict) for query in batch.values()):
        return 400, {"error": "queries must be a JSON object of queries by id"}
    return 200, reconcile(index, batch, langs)


class Server(ThreadingHTTPServer):
    """A threading HTTP server whose listen queue holds a burst of parallel requests."""

    # socketserver's default of 5 reset connections when 24 parallel requests met a busy host.
    request_queue_size = 128


def handler(index: Index) -> type[BaseHTTPRequestHandler]:
    """A request handler answering GET and form POST, with CORS on every response, as 0.2 requires."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - stdlib keyword argument
            """Omit request lines, including any query text from OpenRefine."""

        def send(self, status: int, body: object) -> None:
            page = isinstance(body, str)
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{'text/html' if page else 'application/json'}; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("X-Content-Type-Options", "nosniff")
            if page:
                self.send_header("Content-Security-Policy", PREVIEW_POLICY)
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
            host = self.headers.get("Host") or "{}:{}".format(*self.connection.getsockname()[:2])
            accept_language = self.headers.get("Accept-Language", "")
            self.send(*respond(index, path, params, f"http://{host}", post=post, accept_language=accept_language))

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            self.answer(url.path, url.query)

        def do_POST(self) -> None:
            length = whole(self.headers.get("Content-Length", ""))
            if error := _post_error(length, self.headers.get_content_type()):
                self.send(*error)
                return
            url = urlsplit(self.path)
            # OpenRefine posts to the URL it was given, so a `?lang=` there must count too.
            form = self.rfile.read(length) + (b"&" + url.query.encode() if url.query else b"")
            self.answer(url.path, form, post=True)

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
    serve.add_argument("--tags", type=Path, default=PUBLISHED, help="the tag mapping file")
    serve.add_argument("--no-tags", action="store_true", help="match concept labels only")
    serve.add_argument("--aliases", type=Path, help="a graph of extra prefLabel, altLabel and hiddenLabel triples")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    try:
        index = load(args.graph, None if args.no_tags else args.tags, args.aliases)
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
        with Server((args.host, args.port), handler(index)) as server:
            sys.stderr.write(f"{len(index.concepts)} concepts; serving http://{args.host}:{server.server_port}/\n")
            with contextlib.suppress(KeyboardInterrupt):
                server.serve_forever()
    except OSError as e:
        sys.stderr.write(f"error: cannot serve on {args.host}:{args.port}: {e}\n")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
