"""One Turtle file and one HTML page per vocabulary IRI."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from rdflib import RDF, SKOS, Graph, Literal, URIRef
from rdflib.compare import isomorphic

from r9lab_vocabulary import export, scheme, site
from r9lab_vocabulary.scheme import BASE

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize(
    ("iri", "path"),
    [
        (BASE, "index"),
        (f"{BASE}materials/", "materials/index"),
        (f"{BASE}materials/m0002", "materials/m0002"),
        (f"{BASE}pilot-classes/collection", "pilot-classes/collection"),
        (f"{BASE}terms#unuKey", "terms"),
    ],
)
def test_each_iri_has_one_document(iri: str, path: str):
    assert site.document(URIRef(iri)) == path


def test_the_real_vocabulary_gets_a_page_and_turtle_file_per_iri(tmp_path: Path):
    schemes = scheme.load(ROOT / "vocabulary")
    g = export.to_graph(schemes, export.About("test", modified=date(2026, 2, 1)))
    written = site.write(g, tmp_path)
    concepts = set(g.subjects(RDF.type, SKOS.Concept))
    assert len(concepts) == sum(len(s.concepts) for s in schemes.values())
    for concept in concepts:
        path = site.document(concept)
        ttl = Graph().parse(tmp_path / f"{path}.ttl")
        own = Graph()
        for p, o in g.predicate_objects(concept):
            own.add((concept, p, o))
        assert isomorphic(ttl, own), path
        page = (tmp_path / f"{path}.html").read_text(encoding="utf-8")
        assert f"<h1>{g.value(concept, SKOS.prefLabel)}</h1>" in page
        assert f'href="{Path(path).name}.ttl"' in page
    # Every triple about an IRI under BASE lands in a file.
    everything = Graph()
    for path in written:
        if path.suffix == ".ttl":
            everything += Graph().parse(path)
    expected = Graph()
    for t in g:
        if str(t[0]).startswith(BASE):
            expected.add(t)
    assert isomorphic(everything, expected)


def test_page_text_is_escaped(tmp_path: Path):
    concept = URIRef(f"{BASE}materials/m9999")
    g = Graph()
    g.add((concept, SKOS.prefLabel, Literal("<script>alert(1)</script>", lang="en")))
    site.write(g, tmp_path)
    page = (tmp_path / "materials/m9999.html").read_text(encoding="utf-8")
    assert "<script>" not in page
    assert "&lt;script&gt;" in page
