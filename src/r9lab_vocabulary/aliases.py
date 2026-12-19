"""Alias side files and the SKOS label rules the built graph must keep.

docs/decisions/0011-alias-layers.md is the contract: aliases live in
`vocabulary/aliases/<layer>/<lang>.yaml`, one layer per licence, and only accepted rows are built.
`load` reads and validates the files, `export` builds the accepted rows into SKOS, and `check_labels`
checks the labels of the graph that comes out.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from jsonschema import Draft202012Validator
from rdflib import OWL, RDF, SKOS, XSD, Literal

from r9lab_vocabulary.export import KINDS, LANG
from r9lab_vocabulary.norm import norm
from r9lab_vocabulary.scheme import BASE

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from rdflib import Graph, URIRef
    from rdflib.term import Node

    from r9lab_vocabulary.scheme import Scheme

SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "alias-file.schema.json"
TRUE = Literal("true", datatype=XSD.boolean)
# What `load` allows under its folder besides side files: decision logs, and Markdown at the top.
OTHER_FILES = ("*.md", "*/decisions/*.jsonl")
ALL, ALIAS = tuple(KINDS.values()), (SKOS.altLabel, SKOS.hiddenLabel)


def load(directory: Path, schemes: dict[str, Scheme]) -> tuple[list[dict[str, Any]], list[str]]:
    """Every row of the side files under `directory`, each with its file's `layer`, and the errors.

    An error is a file that is not YAML or that the schema rejects, a `layer` or row `lang` that
    differs from the file's path, a concept the vocabulary does not have, or a `pref` row in the
    language the scheme YAML labels (any regional variant too), which holds that prefLabel. Every
    error is listed. A row with one is left out of the rows, and a file with one outside its rows
    gives none. Each row keeps its `where`
    (`<file>: aliases/<n>`), so `check_labels` can name it. No `directory` means no rows.

    Any file under `directory` that is neither a side file nor in `OTHER_FILES` is an error too, so a
    `.yml` or nested side file is not skipped unread.
    """
    validator = Draft202012Validator(
        json.loads(SCHEMA.read_text(encoding="utf-8")), format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    rows: list[dict[str, Any]] = []
    side = sorted(directory.glob("*/*.yaml"))
    errors = [
        f"{path}: not a <layer>/<lang>.yaml side file"
        for path in sorted(directory.rglob("*"))
        if path.is_file()
        and path not in side
        and not any(path.relative_to(directory).full_match(p) for p in OTHER_FILES)
    ]
    for path in side:
        try:
            # Through JSON, so YAML dates become the ISO strings the schema expects.
            data = json.loads(json.dumps(yaml.safe_load(path.read_text(encoding="utf-8")), default=str))
        except yaml.MarkedYAMLError as e:
            at = f"line {e.problem_mark.line + 1}: " if e.problem_mark else ""
            errors.append(f"{path}: not YAML: {at}{e.problem or e.context}")
            continue
        problems = list(validator.iter_errors(data))
        errors += [f"{path}: {'/'.join(map(str, e.absolute_path)) or 'file'}: {e.message}" for e in problems]
        # A schema error inside one row leaves out that row only, so the label checks still see the others.
        at = [tuple(e.absolute_path) for e in problems]
        if any(len(p) < 2 or p[:1] != ("aliases",) for p in at):
            continue
        bad = {p[1] for p in at}
        if data["layer"] != path.parent.name:
            errors.append(f"{path}: layer {data['layer']!r} is not its folder's")
        for n, row in enumerate(data["aliases"]):
            if n in bad:
                continue
            slug, _, cid = row["concept"].partition(":")
            where = f"{path}: aliases/{n}"
            problems = [
                *([f"lang {row['lang']!r} is not the file's"] if row["lang"] != path.stem else []),
                *(["no such concept"] if cid not in getattr(schemes.get(slug), "concepts", {}) else []),
                *(
                    [f"pref in {row['lang']}, which the scheme YAML labels"]
                    if KINDS[row["kind"]] == SKOS.prefLabel and row["lang"].partition("-")[0] == LANG
                    else []
                ),
            ]
            errors += [f"{where}: {row['concept']}: {p}" for p in problems]
            if not problems:
                rows.append(row | {"layer": data["layer"], "where": where})
    return rows, errors


def check_labels(g: Graph, rows: Iterable[dict[str, Any]] = ()) -> list[str]:
    """Every SKOS label rule `g` breaks, as `scheme/id: message` (qSKOS and Skosify label checks).

    A break that a `load` row in `rows` takes part in starts with that row's `where`, one error per
    such row; a break of the scheme YAML alone has none.

    At most one `skos:prefLabel` per language on any node, side-file `pref` rows included. On a
    concept, no alt or hidden label that normalises (`norm.norm`) to its prefLabel in the same
    language, and no label both alt and hidden. Within one scheme, no normalised label in one
    language on two live concepts: a name would then find both.
    """
    errors: list[str] = []
    error = _reporter(rows, errors)
    for node in sorted(set(g.subjects(SKOS.prefLabel)), key=str):
        langs = [lang for lang, _ in _literals(g, node, SKOS.prefLabel)]
        for lang in sorted({lang for lang in langs if langs.count(lang) > 1}, key=str):
            error(node, lang, None, f"{langs.count(lang)} prefLabels in {lang or 'no language'}", (SKOS.prefLabel,))
    seen: dict[tuple[str, str | None, str], Node] = {}
    for node in sorted(set(g.subjects(RDF.type, SKOS.Concept)), key=str):
        pref = {(lang, norm(text)) for lang, text in _literals(g, node, SKOS.prefLabel)}
        alt, hidden = set(_literals(g, node, SKOS.altLabel)), set(_literals(g, node, SKOS.hiddenLabel))
        for lang, text in sorted((a for a in alt | hidden if (a[0], norm(a[1])) in pref), key=str):
            error(node, lang, norm(text), f"alias {text!r}@{lang} is its prefLabel", ALIAS)
        for lang, text in sorted(alt & hidden, key=str):
            error(node, lang, norm(text), f"{text!r}@{lang} is both altLabel and hiddenLabel", ALIAS)
        if (node, OWL.deprecated, TRUE) in g:
            continue
        labels = {(lang, norm(text)) for prop in KINDS.values() for lang, text in _literals(g, node, prop)}
        for scheme in g.objects(node, SKOS.inScheme):
            for lang, text in sorted(labels, key=str):
                other = seen.setdefault((str(scheme), lang, text), node)
                if other != node:
                    error(node, lang, text, f"label {text!r}@{lang} is also {_name(other)}'s")
    return errors


def _reporter(rows: Iterable[dict[str, Any]], errors: list[str]) -> Callable[..., None]:
    """`error(node, lang, text, message, props)`, which adds `message` to `errors` once per `rows` row it is about.

    A row is about it when it has a `where` and its concept, language, kind (one of `props`) and
    normalised label (any, if `text` is None) match.
    """
    found: dict[tuple[str, str | None], list[tuple[URIRef, str, str]]] = {}
    for r in rows:
        if where := r.get("where"):
            slug, _, cid = r["concept"].partition(":")
            found.setdefault((f"{slug}/{cid}", r["lang"]), []).append((KINDS[r["kind"]], norm(r["label"]), where))

    def error(node: Node, lang: str | None, text: str | None, message: str, props: tuple[URIRef, ...] = ALL) -> None:
        name = _name(node)
        where = [w for p, t, w in found.get((name, lang), []) if p in props and text in (None, t)]
        errors.extend([f"{w}: {name}: {message}" for w in where] or [f"{name}: {message}"])

    return error


def _literals(g: Graph, node: Node, prop: URIRef) -> list[tuple[str | None, str]]:
    """(language, text) of each literal value of `prop` on `node`."""
    return [(o.language, str(o)) for o in g.objects(node, prop) if isinstance(o, Literal)]


def _name(node: object) -> str:
    return str(node).removeprefix(BASE)
