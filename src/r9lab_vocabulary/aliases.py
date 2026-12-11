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
    from rdflib import Graph, URIRef
    from rdflib.term import Node

    from r9lab_vocabulary.scheme import Scheme

SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "alias-file.schema.json"
TRUE = Literal("true", datatype=XSD.boolean)
# What `load` allows under its folder besides side files: decision logs, and Markdown at the top.
OTHER_FILES = ("*.md", "*/decisions/*.jsonl")


def load(directory: Path, schemes: dict[str, Scheme]) -> tuple[list[dict[str, Any]], list[str]]:
    """Every row of the side files under `directory`, each with its file's `layer`, and the errors.

    An error is a file the schema rejects, a `layer` or row `lang` that differs from the file's
    path, a concept the vocabulary does not have, or a `pref` row in the language the scheme YAML
    labels (any regional variant too), which holds that prefLabel. No `directory` means no rows.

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
        where = path
        # Through JSON, so YAML dates become the ISO strings the schema expects.
        data = json.loads(json.dumps(yaml.safe_load(path.read_text(encoding="utf-8")), default=str))
        if problems := list(validator.iter_errors(data)):
            errors += [f"{where}: {'/'.join(map(str, e.absolute_path)) or 'file'}: {e.message}" for e in problems]
            continue
        if data["layer"] != path.parent.name:
            errors.append(f"{where}: layer {data['layer']!r} is not its folder's")
        for n, row in enumerate(data["aliases"]):
            slug, _, cid = row["concept"].partition(":")
            if row["lang"] != path.stem:
                errors.append(f"{where}: aliases/{n}: lang {row['lang']!r} is not the file's")
            if cid not in getattr(schemes.get(slug), "concepts", {}):
                errors.append(f"{where}: aliases/{n}: no concept {row['concept']}")
            if KINDS[row["kind"]] == SKOS.prefLabel and row["lang"].partition("-")[0] == LANG:
                errors.append(f"{where}: aliases/{n}: pref in {row['lang']}, which the scheme YAML labels")
            rows.append(row | {"layer": data["layer"]})
    return rows, errors


def check_labels(g: Graph) -> list[str]:
    """Every SKOS label rule `g` breaks, as `scheme/id: message` (qSKOS and Skosify label checks).

    At most one `skos:prefLabel` per language on any node, side-file `pref` rows included. On a
    concept, no alt or hidden label that normalises (`norm.norm`) to its prefLabel in the same
    language, and no label both alt and hidden. Within one scheme, no normalised label in one
    language on two live concepts: a name would then find both.
    """
    errors = []
    for node in sorted(set(g.subjects(SKOS.prefLabel)), key=str):
        langs = [lang for lang, _ in _literals(g, node, SKOS.prefLabel)]
        errors += [
            f"{_name(node)}: {langs.count(lang)} prefLabels in {lang or 'no language'}"
            for lang in sorted(set(langs), key=str)
            if langs.count(lang) > 1
        ]
    seen: dict[tuple[str, str | None, str], Node] = {}
    for node in sorted(set(g.subjects(RDF.type, SKOS.Concept)), key=str):
        pref = {(lang, norm(text)) for lang, text in _literals(g, node, SKOS.prefLabel)}
        alt, hidden = set(_literals(g, node, SKOS.altLabel)), set(_literals(g, node, SKOS.hiddenLabel))
        errors += [
            f"{_name(node)}: alias {text!r}@{lang} is its prefLabel"
            for lang, text in sorted(alt | hidden, key=str)
            if (lang, norm(text)) in pref
        ]
        errors += [
            f"{_name(node)}: {text!r}@{lang} is both altLabel and hiddenLabel"
            for lang, text in sorted(alt & hidden, key=str)
        ]
        if (node, OWL.deprecated, TRUE) in g:
            continue
        labels = {(lang, norm(text)) for prop in KINDS.values() for lang, text in _literals(g, node, prop)}
        for scheme in g.objects(node, SKOS.inScheme):
            for lang, text in sorted(labels, key=str):
                other = seen.setdefault((str(scheme), lang, text), node)
                if other != node:
                    errors.append(f"{_name(node)}: label {text!r}@{lang} is also {_name(other)}'s")
    return errors


def _literals(g: Graph, node: Node, prop: URIRef) -> list[tuple[str | None, str]]:
    """(language, text) of each literal value of `prop` on `node`."""
    return [(o.language, str(o)) for o in g.objects(node, prop) if isinstance(o, Literal)]


def _name(node: object) -> str:
    return str(node).removeprefix(BASE)
