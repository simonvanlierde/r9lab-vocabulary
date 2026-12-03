"""Write one Turtle file and one HTML page per vocabulary IRI, for a static host to serve.

Each IRI under `BASE` gets `<path>.ttl` and `<path>.html`, where `<path>` is the IRI after
`BASE`: `materials/m0002` for a concept, `materials/index` for a scheme (its IRI ends in `/`),
`index` for the vocabulary itself. Hash IRIs share their document: `terms#unuKey` is in `terms`.
A resolver then sends a concept IRI to one of the two by the request's Accept header
(docs/decisions/0010-resolve-vocabulary-iris.md).
"""

from __future__ import annotations

from collections import defaultdict
from html import escape
from typing import TYPE_CHECKING

from rdflib import DCTERMS, RDF, SKOS, Graph, Literal, URIRef

from r9lab_vocabulary.scheme import BASE

if TYPE_CHECKING:
    from pathlib import Path

    from rdflib.term import Node

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="alternate" type="text/turtle" href="{ttl}">
</head>
<body>
<main>
{sections}
<p><a href="{ttl}">Turtle</a></p>
</main>
</body>
</html>
"""


def document(subject: Node) -> str:
    """The file path, without suffix, that holds `subject`: its IRI after `BASE`, `index` for a trailing `/`."""
    path = str(subject).removeprefix(BASE).split("#")[0]
    return path + "index" if path == "" or path.endswith("/") else path


def write(g: Graph, out: Path) -> list[Path]:
    """Write `<path>.ttl` and `<path>.html` under `out` for every subject IRI under `BASE` in `g`."""
    docs: dict[str, list[URIRef]] = defaultdict(list)
    for s in set(g.subjects()):
        if isinstance(s, URIRef) and str(s).startswith(BASE):
            docs[document(s)].append(s)
    written = []
    for path, subjects in sorted(docs.items()):
        part = Graph(namespace_manager=g.namespace_manager)
        for s in subjects:
            for p, o in g.predicate_objects(s):
                part.add((s, p, o))
        ttl, page = out / f"{path}.ttl", out / f"{path}.html"
        ttl.parent.mkdir(parents=True, exist_ok=True)
        part.serialize(ttl, format="turtle")
        name = ttl.name
        subjects.sort(key=str)
        sections = "\n".join(_section(g, s) for s in subjects)
        page.write_text(PAGE.format(title=escape(_label(g, subjects[0])), ttl=name, sections=sections), "utf-8")
        written += [ttl, page]
    return written


def _label(g: Graph, node: Node) -> str:
    for prop in (SKOS.prefLabel, DCTERMS.title):
        if (value := g.value(node, prop)) is not None:
            return str(value)
    return str(node)


def _section(g: Graph, s: URIRef) -> str:
    rows = []
    for p in sorted(set(g.predicates(s)), key=str):
        values = sorted(g.objects(s, p), key=str)
        cells = "".join(f"<dd>{_value(g, o)}</dd>" for o in values)
        rows.append(f"<dt>{escape(_short(g, p))}</dt>{cells}")
    kind = ", ".join(escape(_short(g, t)) for t in sorted(g.objects(s, RDF.type), key=str))
    fragment = str(s).partition("#")[2]
    anchor = f' id="{escape(fragment)}"' if fragment else ""
    return (
        f"<section{anchor}>"
        f"<h1>{escape(_label(g, s))}</h1>"
        f'<p><a href="{escape(str(s))}">{escape(str(s))}</a> ({kind})</p>'
        f"<dl>{''.join(rows)}</dl></section>"
    )


def _value(g: Graph, o: Node) -> str:
    if isinstance(o, Literal):
        lang = f' lang="{escape(o.language)}"' if o.language else ""
        return f"<span{lang}>{escape(str(o))}</span>"
    text = _label(g, o) if str(o).startswith(BASE) else _short(g, o)
    return f'<a href="{escape(str(o))}">{escape(text)}</a>'


def _short(g: Graph, node: Node) -> str:
    """`skos:Concept` for a bound namespace, else the full IRI (rdflib wraps unbound ones in `<>`)."""
    short = g.namespace_manager.normalizeUri(str(node))
    return str(node) if short.startswith("<") else short
