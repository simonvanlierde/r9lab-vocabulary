"""Load the built SKOS graph into a running PyST and check that every statement comes back.

Usage: `python tests/pyst/round_trip.py dist/r9lab-vocabulary.ttl [--url http://127.0.0.1:8741]`.
`round-trip.sh` (`just pyst-round-trip`, and CI) starts the PyST in `compose.yaml` with the
Typesense in `search.yaml`, runs this and stops it. Exits 1 on
invalid input or a round-trip mismatch, 2 when PyST refuses a write.

PyST takes no file: a scheme, each concept and the relationships are separate API calls,
in that order. Two PyST rules need a reshape on the way in, which the read back undoes:

- A scheme may not list `skos:hasTopConcept`; each top concept's `skos:topConceptOf` says it.
- An editorial note must be a resource with `rdf:value`, `dcterms:creator` and
  `dcterms:issued`. The YAML has no date or author per note, so the loader takes the scheme's
  creators and `dcterms:modified`. These two are PyST's, not the vocabulary's.

`skos:narrower` goes in as the `skos:broader` it mirrors, which PyST requires, and comes back
from the `skos:broader` read back. Only the schemes and concepts are compared: PyST has no
place for the `dcat:Dataset` node or the `skos:Collection`. Search then has to find every
concept by its English prefLabel, which shows PyST indexed the load in Typesense. The concept
must be among the hits, not the top one: a pilot class can share a label with a concept in
another scheme ("ferrous metal", "permanent magnet") and rank above it. A separate
probe checks conditional XKOS associations and their correspondence links.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from rdflib import OWL, RDF, SKOS, BNode, Graph, Literal, Namespace
from rdflib.namespace import DCTERMS

from r9lab_vocabulary.export import BIBO

TOKEN = "round-trip"  # noqa: S105 -- PyST_auth_token of the throwaway PyST in compose.yaml
RELATIONS = [SKOS[p] for p in ("broader", "exactMatch", "closeMatch", "broadMatch", "narrowMatch", "relatedMatch")]


class PySTRefusedError(Exception):
    pass


class RefuseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), RefuseRedirect())


def loopback(value: str) -> str:
    url = urllib.parse.urlsplit(value)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or url.port is None or url.netloc != f"127.0.0.1:{url.port}":
        msg = "use an HTTP endpoint on 127.0.0.1 with an explicit port"
        raise argparse.ArgumentTypeError(msg)
    if url.path not in {"", "/"} or url.query or url.fragment:
        msg = "use the PyST base URL"
        raise argparse.ArgumentTypeError(msg)
    return f"http://127.0.0.1:{url.port}"


def call(base: str, method: str, path: str, body: object = None) -> object:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json", "X-PyST-Auth-Token": TOKEN}
    try:
        base = loopback(base)
    except argparse.ArgumentTypeError, ValueError:
        open_request = urllib.request.urlopen
    else:
        open_request = OPENER.open
    req = urllib.request.Request(base + path, data, headers, method=method)  # noqa: S310 -- base is --url
    try:
        with open_request(req, timeout=10) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as err:
        with err:
            msg = f"{method} {path}: {err.code} {err.read().decode()[:2000]}"
        raise PySTRefusedError(msg) from err


def node_docs(g: Graph) -> dict[str, dict]:
    """Each node as PyST reads it: expanded JSON-LD, one object per subject."""
    return {d["@id"]: d for d in json.loads(g.serialize(format="json-ld"))}


def require_fields(doc: dict, *predicates: object) -> None:
    missing = [str(predicate) for predicate in predicates if not doc.get(str(predicate))]
    if missing:
        msg = f"{doc['@id']} is missing {', '.join(missing)}"
        raise ValueError(msg)


def concept_doc(doc: dict, schemes: dict[str, dict], scheme_iri: str) -> dict:
    skip = {str(SKOS.narrower), *map(str, RELATIONS)}
    doc = {key: value for key, value in doc.items() if key not in skip}
    require_fields(doc, SKOS.prefLabel, SKOS.inScheme, BIBO.status)
    scheme_iris = {node.get("@id") for node in doc[str(SKOS.inScheme)]}
    if not scheme_iris <= schemes.keys():
        msg = f"{doc['@id']} has an unknown concept scheme"
        raise ValueError(msg)
    labels = {label.get("@value") for label in doc[str(SKOS.prefLabel)]}
    if None in labels:
        msg = f"{doc['@id']} has a non-literal prefLabel"
        raise ValueError(msg)
    # PyST refuses a notation equal to a prefLabel. The check reports such a notation lost.
    notations = [node for node in doc.pop(str(SKOS.notation), []) if node.get("@value") not in labels]
    if notations:
        doc[str(SKOS.notation)] = notations
    if notes := doc.get(str(SKOS.editorialNote)):
        scheme = schemes[scheme_iri]
        require_fields(scheme, DCTERMS.modified)
        doc[str(SKOS.editorialNote)] = [
            {
                str(RDF.value): [note],
                str(DCTERMS.creator): scheme[str(DCTERMS.creator)],
                str(DCTERMS.issued): scheme[str(DCTERMS.modified)],
            }
            for note in notes
        ]
    return doc


def load(g: Graph, base: str) -> None:
    docs = node_docs(g)
    schemes = {str(scheme): docs[str(scheme)] for scheme in sorted(g.subjects(RDF.type, SKOS.ConceptScheme), key=str)}
    for doc in schemes.values():
        require_fields(
            doc, SKOS.prefLabel, SKOS.definition, BIBO.status, DCTERMS.creator, DCTERMS.created, OWL.versionInfo
        )
        doc.pop(str(SKOS.hasTopConcept), None)
    concepts = [
        concept_doc(docs[str(concept)], schemes, str(g.value(concept, SKOS.inScheme)))
        for concept in sorted(g.subjects(RDF.type, SKOS.Concept), key=str)
    ]
    for doc in schemes.values():
        call(base, "POST", "/api/v1/concept_schemes/", doc)
    for doc in concepts:
        call(base, "POST", "/api/v1/concepts/", doc)

    # One relationship per object: PyST refuses an object holding two.
    rels = {(s, p, o) for p in RELATIONS for s, o in g.subject_objects(p)}
    rels |= {(o, SKOS.broader, s) for s, o in g.subject_objects(SKOS.narrower)}
    body = [{"@id": str(s), str(p): [{"@id": str(o)}]} for s, p, o in sorted(rels)]
    if body:
        call(base, "POST", "/api/v1/relationships/", body)


def read_back(base: str) -> Graph:
    docs = call(base, "GET", "/api/v1/concept_schemes/")
    assert isinstance(docs, list)
    concepts = call(base, "GET", "/api/v1/concepts/")
    assert isinstance(concepts, list)
    docs += concepts
    for concept in concepts:
        q = urllib.parse.urlencode({"iri": concept["@id"]})
        rels = call(base, "GET", f"/api/v1/relationships/?{q}")
        assert isinstance(rels, list)
        docs += rels
    back = Graph().parse(data=json.dumps(docs), format="json-ld")

    for s, note in list(back.subject_objects(SKOS.editorialNote)):
        if isinstance(note, BNode):
            back.remove((s, SKOS.editorialNote, note))
            for value in back.objects(note, RDF.value):
                back.add((s, SKOS.editorialNote, value))
            back.remove((note, None, None))
    for s, o in list(back.subject_objects(SKOS.broader)):
        back.add((o, SKOS.narrower, s))
    for s, o in list(back.subject_objects(SKOS.topConceptOf)):
        back.add((o, SKOS.hasTopConcept, s))
    return back


def check_search(g: Graph, base: str) -> bool:
    """Whether PyST search returns every concept among the hits for its English prefLabel."""
    searched = found = 0
    for concept in sorted(set(g.subjects(RDF.type, SKOS.Concept)), key=str):
        for label in g.objects(concept, SKOS.prefLabel):
            if isinstance(label, Literal) and label.language == "en":
                searched += 1
                q = urllib.parse.urlencode({"query": str(label), "language": "en", "semantic": "false"})
                hits = call(base, "GET", f"/api/v1/concepts/search/?{q}")
                assert isinstance(hits, list)
                ids = [hit["id_"] for hit in hits]
                if str(concept) in ids:
                    found += 1
                    if ids[0] != str(concept):
                        sys.stdout.write(f"found, not as the top hit: {label!s} -> <{concept}> (top <{ids[0]}>)\n")
                else:
                    sys.stderr.write(f"not found by search: {label!s} -> <{concept}>\n")
    sys.stdout.write(f"{found} of {searched} concepts found by search for their English label\n")
    return searched > 0 and found == searched


def check_conditional_associations(base: str) -> bool:
    xkos = Namespace("http://rdf-vocabulary.ddialliance.org/xkos#")
    fixture = Graph().parse(
        format="turtle",
        data="""
        @prefix : <https://example.org/r9lab-pyst-test/> .
        @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
        @prefix xkos: <http://rdf-vocabulary.ddialliance.org/xkos#> .
        @prefix dct: <http://purl.org/dc/terms/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix bibo: <http://purl.org/ontology/bibo/> .
        @prefix status: <http://purl.org/ontology/bibo/status/> .
        @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

        :tags a skos:ConceptScheme ; skos:prefLabel "Tags"@en ; skos:definition "Tag strings"@en ;
            bibo:status status:accepted ; dct:creator :creator ;
            dct:created "2026-11-28T00:00:00Z"^^xsd:dateTime ; owl:versionInfo "0.1.0" .
        :fields a skos:ConceptScheme ; skos:prefLabel "Fields"@en ; skos:definition "Tag fields"@en ;
            bibo:status status:accepted ; dct:creator :creator ;
            dct:created "2026-11-28T00:00:00Z"^^xsd:dateTime ; owl:versionInfo "0.1.0" .
        :targets a skos:ConceptScheme ; skos:prefLabel "Targets"@en ; skos:definition "Tag targets"@en ;
            bibo:status status:accepted ; dct:creator :creator ;
            dct:created "2026-11-28T00:00:00Z"^^xsd:dateTime ; owl:versionInfo "0.1.0" .
        :pc a skos:Concept ; skos:inScheme :tags ; skos:prefLabel "pc"@en ;
            bibo:status status:accepted .
        :material a skos:Concept ; skos:inScheme :fields ; skos:prefLabel "material"@en ;
            bibo:status status:accepted .
        :keyword a skos:Concept ; skos:inScheme :fields ; skos:prefLabel "keyword"@en ;
            bibo:status status:accepted .
        :polycarbonate a skos:Concept ; skos:inScheme :targets ; skos:prefLabel "polycarbonate"@en ;
            bibo:status status:accepted .
        :computer a skos:Concept ; skos:inScheme :targets ; skos:prefLabel "personal computer"@en ;
            bibo:status status:accepted .

        :correspondence a xkos:Correspondence ; skos:prefLabel "Tag mappings"@en ;
            xkos:compares :tags, :fields, :targets ; dct:references :r9lab-tags.sssom.tsv ;
            bibo:status status:accepted ; dct:creator :creator ;
            dct:created "2026-11-28T00:00:00Z"^^xsd:dateTime ; owl:versionInfo "0.1.0" .
        :material-pc a xkos:ConceptAssociation ; xkos:sourceConcept :pc, :material ;
            xkos:targetConcept :polycarbonate .
        :keyword-pc a xkos:ConceptAssociation ; xkos:sourceConcept :pc, :keyword ;
            xkos:targetConcept :computer .
        """,
    )
    load(fixture, base)
    docs = node_docs(fixture)
    correspondence = next(fixture.subjects(RDF.type, xkos.Correspondence))
    call(base, "POST", "/api/v1/correspondences/", docs[str(correspondence)])
    associations = list(fixture.subjects(RDF.type, xkos.ConceptAssociation))
    for association in associations:
        call(base, "POST", "/api/v1/associations/", docs[str(association)])

    members = [{"@id": str(association)} for association in associations]
    call(base, "POST", "/api/v1/made_ofs/", {"@id": str(correspondence), str(xkos.madeOf): members})
    query = urllib.parse.urlencode(
        {
            "correspondence_iri": str(correspondence),
            "source_concept_iri": "https://example.org/r9lab-pyst-test/pc",
            "kind": "conditional",
        }
    )
    results = call(base, "GET", f"/api/v1/associations/?{query}")
    assert isinstance(results, list)
    linked = call(base, "GET", f"/api/v1/correspondences/{correspondence}")
    back = Graph().parse(format="json-ld", data=json.dumps([linked, *results]))
    predicates = (xkos.compares, xkos.madeOf, xkos.sourceConcept, xkos.targetConcept, DCTERMS.references)
    wanted = {row for row in fixture if row[1] in predicates}
    wanted.update((correspondence, xkos.madeOf, association) for association in associations)
    received = {row for row in back if row[1] in predicates}
    if wanted != received or len(results) != len(associations):
        for label, rows in (("lost", wanted - received), ("added", received - wanted)):
            for subject, predicate, target in sorted(rows):
                sys.stderr.write(f"{label}: <{subject}> <{predicate}> {target}\n")
        sys.stderr.write("Conditional tag associations did not round-trip\n")
        return False
    return True


def compare(g: Graph, back: Graph) -> tuple[set, set]:
    """The statements about schemes and concepts lost and added on the way through PyST."""
    subjects = {
        subject
        for graph in (g, back)
        for cls in (SKOS.ConceptScheme, SKOS.Concept)
        for subject in graph.subjects(RDF.type, cls)
    }

    def about(graph: Graph) -> set:
        return {(s, p, norm(o)) for s, p, o in graph if s in subjects}

    sent, got = about(g), about(back)
    return sent - got, got - sent


def norm(o: object) -> object:
    """A literal by its value, so a re-serialized date or a default text direction is no loss."""
    if isinstance(o, Literal):
        return (str(o.toPython()), o.language, o.datatype)
    return o


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("graph", help="the built Turtle or JSON-LD, such as dist/r9lab-vocabulary.ttl")
    parser.add_argument("--url", default="http://127.0.0.1:8741", help="PyST's base URL")
    args = parser.parse_args()

    g = Graph().parse(args.graph)
    for _ in range(180):  # PyST starts once Typesense has its embedding model, which it may download first
        try:
            call(args.url, "GET", "/api/v1/status/")
            break
        except OSError:
            time.sleep(1)
    try:
        load(g, args.url)
        back = read_back(args.url)
    except PySTRefusedError as err:
        sys.stderr.write(f"PyST refused: {err}\n")
        return 2
    except ValueError as err:
        sys.stderr.write(f"invalid PyST input: {err}\n")
        return 1

    lost, added = compare(g, back)
    for label, rows in (("lost", lost), ("added", added)):
        for s, p, o in sorted(rows, key=str):
            sys.stderr.write(f"{label}: <{s}> <{p}> {o}\n")
    schemes = len(set(back.subjects(RDF.type, SKOS.ConceptScheme)))
    concepts = len(set(back.subjects(RDF.type, SKOS.Concept)))
    kept = len(compare(g, Graph())[0]) - len(lost)
    sys.stdout.write(
        f"{schemes} schemes, {concepts} concepts, {kept} statements back; {len(lost)} lost, {len(added)} added\n"
    )
    if lost or added:
        return 1
    try:
        if not (check_search(g, args.url) and check_conditional_associations(args.url)):
            return 1
    except PySTRefusedError as err:
        sys.stderr.write(f"PyST refused: {err}\n")
        return 2
    sys.stdout.write("2 conditional tag associations and their correspondence back\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
