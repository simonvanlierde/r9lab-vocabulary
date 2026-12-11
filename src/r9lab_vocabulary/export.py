"""Write the vocabulary out as SKOS, SSSOM and label tables.

`to_graph` and `write` build the SKOS graph, `share_alike_graph` the CC BY-SA aliases,
`write_sssom` its SSSOM mapping set, and `labels` and `write_labels` the label tables.

Every scheme, and the vocabulary as a whole (`BASE`, a `dcat:Dataset`), carries release
metadata (`About`): docs/decisions/0004-versioned-iris-and-scheme-dates.md says which, and why.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import yaml
from rdflib import DCAT, DCTERMS, OWL, PROV, RDF, RDFS, SDO, SKOS, XSD, Graph, Literal, Namespace, URIRef

from r9lab_vocabulary.scheme import (
    BASE,
    CC0,
    CODE_LISTS,
    PREFIXES,
    RELATIONS,
    SOURCE,
    TERMS,
    TEXT_FIELDS,
    Match,
    Scheme,
    ancestors,
    iri,
    mappings,
    texts,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import date
    from pathlib import Path

LANG = "en"
LANGUAGE = URIRef("http://id.loc.gov/vocabulary/iso639-1/en")
TITLE = "R9lab reference vocabulary"
BIBO = Namespace("http://purl.org/ontology/bibo/")
# PyST accepts only draft, accepted and rejected; deprecation is owl:deprecated, so a deprecated concept stays accepted.
ACCEPTED = URIRef("http://purl.org/ontology/bibo/status/accepted")
LIST = "@list"  # the JSON-LD array whose order is its meaning
UNU_KEY_COMMENT = (
    "The UNU-KEY the product type falls under, from the E-waste Statistics Guidelines. The datatype names the "
    "key version. Only the code is given: the key names are under a non-commercial licence."
)
SSSOM_COLUMNS = (
    "subject_id",
    "subject_label",
    "predicate_id",
    "object_id",
    "object_label",
    "object_type",
    "object_source",
    "mapping_justification",
    "author_id",
)
# The 3rd edition (2026), which lists both the v2 keys and, in Table 19, the v1 codes.
UNU_KEY_GUIDELINES = "https://doi.org/10.5281/zenodo.18328494"
# Alias rows (docs/decisions/0011-alias-layers.md): the kind each builds, and the one layer
# outside CC0, whose rows go to their own file and never into the CC0 graph.
KINDS = {"alt": SKOS.altLabel, "hidden": SKOS.hiddenLabel, "pref": SKOS.prefLabel}
ACCEPTED_ROW = "accepted"  # the one alias status that is built
SHARE_ALIKE = "kaikki"
SHARE_ALIKE_FILE = "r9lab-vocabulary-kaikki.ttl"
CC_BY_SA = URIRef("https://creativecommons.org/licenses/by-sa/4.0/")
# REUSE header of the share-alike file, so it carries its licence wherever it is copied.
# REUSE-IgnoreStart
SHARE_ALIKE_HEADER = (
    "# SPDX-FileCopyrightText: Wiktionary contributors <https://en.wiktionary.org/>\n"
    "# SPDX-License-Identifier: CC-BY-SA-4.0\n"
)
# REUSE-IgnoreEnd


@dataclass(frozen=True)
class About:
    """What every scheme says about its release: version, the authors' ORCID iDs, landing page, and build date.

    `orcids` and `landing` are what `pipeline.citation` reads from CITATION.cff, the first iD the
    publisher; `modified` is `dct:modified`. Without them those triples are left out.
    """

    version: str
    orcids: Sequence[str] = ()
    landing: str | None = None
    modified: date | None = None
    author_names: Mapping[str, str] | None = None

    def describe(self, g: Graph, node: URIRef, title: str, created: date | None) -> None:
        """Type `node` as a schema.org term set and add its title, version, dates, creators and landing page."""
        g.add((node, RDF.type, SDO.DefinedTermSet))
        g.add((node, SDO.name, Literal(title, lang=LANG)))
        g.add((node, DCTERMS.title, Literal(title, lang=LANG)))
        g.add((node, OWL.versionInfo, Literal(self.version)))
        g.add((node, OWL.versionIRI, URIRef(f"{BASE}{self.version}/{str(node).removeprefix(BASE)}")))
        g.add((node, DCTERMS.language, LANGUAGE))
        for prop, value in ((DCTERMS.created, created), (DCTERMS.modified, self.modified)):
            if value is not None:
                g.add((node, prop, Literal(value)))
        for orcid in self.orcids:
            agent = URIRef(orcid)
            g.add((node, DCTERMS.creator, agent))
            if self.author_names and (name := self.author_names.get(orcid)):
                g.add((agent, RDF.type, SDO.Person))
                g.add((agent, SDO.name, Literal(name)))
        if self.orcids:
            g.add((node, DCTERMS.publisher, URIRef(self.orcids[0])))
        if self.landing:
            g.add((node, DCAT.landingPage, URIRef(self.landing)))


def to_graph(schemes: dict[str, Scheme], about: About, aliases: Iterable[dict[str, Any]] = ()) -> Graph:
    """The whole vocabulary as one SKOS graph, its schemes the parts of one `dcat:Dataset`, all described by `about`.

    `aliases` are `aliases.load` rows: the accepted ones of the CC0 layers are added.
    """
    g = Graph()
    namespaces = (("skos", SKOS), ("dcterms", DCTERMS), ("dcat", DCAT), ("schema", SDO), ("owl", OWL), ("bibo", BIBO))
    for prefix, ns in namespaces:
        g.bind(prefix, ns)
    for slug, scheme in schemes.items():
        g.bind(f"r9-{slug}", Namespace(scheme.iri))
    g.bind("r9lab", Namespace(TERMS))
    # The whole is as old as the oldest scheme written here.
    created = min(filter(None, (s.meta.get("created") for s in schemes.values())), default=None)
    vocab = URIRef(BASE)
    g.add((vocab, RDF.type, DCAT.Dataset))
    g.add((vocab, DCTERMS.license, CC0))
    about.describe(g, vocab, TITLE, created)
    _add_terms(g)
    for scheme in schemes.values():
        _add_scheme(g, scheme, schemes, about)
        g.add((vocab, DCTERMS.hasPart, URIRef(scheme.iri)))
    _add_aliases(g, schemes, (a for a in aliases if a["layer"] != SHARE_ALIKE))
    return g


def share_alike_graph(schemes: dict[str, Scheme], about: About, aliases: Iterable[dict[str, Any]]) -> Graph:
    """The accepted rows of the CC BY-SA layer that the CC0 layers lack, as a `dcat:Dataset` of its own.

    Empty when there are none. Its labels sit on the CC0 graph's concept IRIs, so a user who
    accepts the licence loads both files into one graph.
    """
    rows = list(aliases)
    cc0, g = Graph(), Graph()
    _add_aliases(cc0, schemes, (a for a in rows if a["layer"] != SHARE_ALIKE))
    _add_aliases(g, schemes, (a for a in rows if a["layer"] == SHARE_ALIKE))
    g -= cc0
    if not len(g):
        return g
    g.bind("skos", SKOS)
    g.bind("dcterms", DCTERMS)
    for slug, scheme in schemes.items():
        g.bind(f"r9-{slug}", Namespace(scheme.iri))
    node = URIRef(BASE + SHARE_ALIKE_FILE)
    g.add((node, RDF.type, DCAT.Dataset))
    g.add((node, DCTERMS.title, Literal(f"{TITLE}: aliases from Wiktionary", lang=LANG)))
    g.add((node, DCTERMS.license, CC_BY_SA))
    g.add((node, DCTERMS.source, URIRef("https://en.wiktionary.org/")))
    g.add((node, DCTERMS.source, URIRef("https://kaikki.org/")))
    g.add((node, DCTERMS.relation, URIRef(BASE)))
    g.add((node, OWL.versionInfo, Literal(about.version)))
    return g


def _add_aliases(g: Graph, schemes: dict[str, Scheme], rows: Iterable[dict[str, Any]]) -> None:
    """Each accepted row as its concept's `KINDS` label, tagged with its language."""
    for row in rows:
        if row["status"] == ACCEPTED_ROW:
            slug, _, cid = row["concept"].partition(":")
            g.add((URIRef(schemes[slug].iri + cid), KINDS[row["kind"]], Literal(row["label"], lang=row["lang"])))


def _add_terms(g: Graph) -> None:
    """The `unuKey` property and one datatype per key version, so a code says which list it is from."""
    prop = URIRef(TERMS + "unuKey")
    g.add((prop, RDF.type, OWL.DatatypeProperty))
    g.add((prop, RDFS.label, Literal("UNU-KEY", lang=LANG)))
    g.add((prop, RDFS.comment, Literal(UNU_KEY_COMMENT, lang=LANG)))
    for datatype, label in CODE_LISTS.values():
        dt = URIRef(TERMS + datatype)
        g.add((dt, RDF.type, RDFS.Datatype))
        g.add((dt, RDFS.label, Literal(label, lang=LANG)))
        g.add((dt, RDFS.seeAlso, URIRef(UNU_KEY_GUIDELINES)))


def _add_scheme(g: Graph, scheme: Scheme, schemes: dict[str, Scheme], about: About) -> None:
    s = URIRef(scheme.iri)
    g.add((s, RDF.type, SKOS.ConceptScheme))
    g.add((s, SKOS.prefLabel, Literal(scheme.meta["title"], lang=LANG)))
    g.add((s, BIBO.status, ACCEPTED))
    g.add((s, DCTERMS.license, CC0))
    if about.landing:
        g.add((s, PROV.wasDerivedFrom, URIRef(about.landing)))
    if desc := scheme.meta.get("description"):
        g.add((s, DCTERMS.description, Literal(desc.strip(), lang=LANG)))
        g.add((s, SKOS.definition, Literal(desc.strip(), lang=LANG)))
    about.describe(g, s, scheme.meta["title"], scheme.meta.get("created"))
    collection = scheme.meta.get("collection")
    if collection:
        coll = URIRef(f"{scheme.iri}collection")
        g.add((coll, RDF.type, SKOS.Collection))
        g.add((coll, SKOS.prefLabel, Literal(collection, lang=LANG)))
        g.add((coll, RDFS.isDefinedBy, s))
        if desc:
            g.add((coll, SKOS.definition, Literal(desc.strip(), lang=LANG)))
    for cid, c in scheme.concepts.items():
        node = URIRef(scheme.iri + cid)
        _add_concept(g, node, c, scheme)
        if collection:
            g.add((coll, SKOS.member, node))
        for relation, prefix, local in mappings(c):
            _add_mapping(g, node, relation, prefix, local, schemes)


def _add_mapping(g: Graph, node: URIRef, relation: str, prefix: str, local: str, schemes: dict[str, Scheme]) -> None:
    if prefix in CODE_LISTS:
        datatype = URIRef(TERMS + CODE_LISTS[prefix][0])
        g.add((node, URIRef(TERMS + "unuKey"), Literal(local, datatype=datatype)))
        return
    g.add((node, RELATIONS[relation], iri(schemes, prefix, local)))


def _add_concept(g: Graph, node: URIRef, c: dict[str, Any], scheme: Scheme) -> None:
    s = URIRef(scheme.iri)
    g.add((node, RDF.type, SKOS.Concept))
    g.add((node, RDF.type, SDO.DefinedTerm))
    g.add((node, SKOS.inScheme, s))
    g.add((node, RDFS.isDefinedBy, s))
    g.add((node, BIBO.status, ACCEPTED))
    g.add((node, SKOS.prefLabel, Literal(c["label"], lang=LANG)))
    _add_concept_text(g, node, c)
    if (notation := c.get("notation")) is not None:
        g.add((node, SKOS.notation, Literal(str(notation))))
    broader = c.get("broader") or []
    if not broader and not c.get("deprecated"):
        g.add((node, SKOS.topConceptOf, s))
        g.add((s, SKOS.hasTopConcept, node))
    for ref in broader:
        g.add((node, SKOS.broader, URIRef(scheme.iri + ref)))
        g.add((URIRef(scheme.iri + ref), SKOS.narrower, node))
    for ref in c.get("related") or []:
        g.add((node, SKOS.related, URIRef(scheme.iri + ref)))
    if c.get("deprecated"):
        g.add((node, OWL.deprecated, Literal("true", datatype=XSD.boolean)))
        for ref in c.get("replaced_by") or []:
            g.add((node, DCTERMS.isReplacedBy, URIRef(scheme.iri + ref)))


def _add_concept_text(g: Graph, node: URIRef, c: dict[str, Any]) -> None:
    for field, prop in TEXT_FIELDS.items():
        for text in texts(c, field):
            g.add((node, prop, Literal(text.strip(), lang=LANG)))
    if source := c.get(SOURCE, "").strip():
        if source.startswith(("http://", "https://")):
            g.add((node, DCTERMS.source, URIRef(source)))
            g.add((node, SDO.citation, Literal(source, datatype=XSD.anyURI)))
        else:
            g.add((node, DCTERMS.source, Literal(source)))


def write(
    schemes: dict[str, Scheme],
    about: About,
    out: Path,
    matches: list[Match],
    aliases: Sequence[dict[str, Any]] = (),
) -> list[Path]:
    """Write `r9lab-vocabulary.ttl`, `.jsonld`, `name-matches.csv` and, if it has labels, `SHARE_ALIKE_FILE` into `out`.

    `matches` is `checks.name_matches`: the CSV has one row per pattern and source (`bafu-2026-v1`) and its match count.
    `aliases` are `aliases.load` rows. A share-alike file left from an earlier build is removed when there is none now.
    """
    out.mkdir(parents=True, exist_ok=True)
    g = to_graph(schemes, about, aliases)
    ttl, jsonld, names = out / "r9lab-vocabulary.ttl", out / "r9lab-vocabulary.jsonld", out / "name-matches.csv"
    g.serialize(ttl, format="turtle")
    doc = _stable(json.loads(g.serialize(format="json-ld", auto_compact=True)))
    jsonld.write_text(json.dumps(doc, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    with names.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["concept", "label", "source", "pattern", "matches"])
        for slug, cid, family, ver, pattern, hits in matches:
            label = schemes[slug].concepts[cid]["label"]
            w.writerow([schemes[slug].iri + cid, label, f"{family}-{ver}", pattern, len(hits)])
    shared, share_alike = out / SHARE_ALIKE_FILE, share_alike_graph(schemes, about, aliases)
    if not len(share_alike):
        shared.unlink(missing_ok=True)
        return [ttl, jsonld, names]
    shared.write_text(SHARE_ALIKE_HEADER + share_alike.serialize(format="turtle"), encoding="utf-8")
    return [ttl, jsonld, names, shared]


def _stable(node: object) -> object:
    """JSON-LD with every array but an `@list` sorted, so `@graph` by `@id`; rdflib writes them in hash order."""
    if isinstance(node, dict):
        return {k: [_stable(v) for v in value] if k == LIST else _stable(value) for k, value in node.items()}
    if isinstance(node, list):
        return sorted((_stable(v) for v in node), key=lambda v: json.dumps(v, sort_keys=True))
    return node


def write_sssom(schemes: dict[str, Scheme], about: About, out: Path) -> Path:
    """Write `r9lab-vocabulary.sssom.tsv` into `out`: one SSSOM row per `mappings` entry.

    Every row is a person's curation, so its justification is `semapv:ManualMappingCuration`
    and the publisher, `about`'s first ORCID iD, is its author: IndexError if `about` has none.
    Mappings from or to a deprecated concept are left out: SSSOM has no field for a deprecated
    subject, and the SKOS graph keeps them.
    The YAML records no date per mapping, so there is no `mapping_date` column.
    A UNU-KEY code has no IRI, so its row is an SSSOM literal mapping: no `object_id`, the code
    as `object_label`, `object_type` `rdfs literal`, and the key version's datatype as `object_source`.
    """
    orcid = "https://orcid.org/"
    curie_map = {
        **PREFIXES,
        **{slug: s.iri for slug, s in schemes.items()},
        "orcid": orcid,
        "r9lab": TERMS,
        "semapv": "https://w3id.org/semapv/vocab/",
        "skos": str(SKOS),
    }
    meta = {
        "curie_map": curie_map,
        "mapping_set_id": f"{BASE}r9lab-vocabulary.sssom.tsv",
        "mapping_set_title": f"{TITLE} mappings",
        "mapping_set_version": about.version,
        "license": str(CC0),
    }
    author_id = f"orcid:{about.orcids[0].removeprefix(orcid)}"
    rows = sorted(
        (f"{slug}:{cid}", c["label"], f"skos:{RELATIONS[relation].fragment}", *_sssom_object(prefix, local))
        for slug, s in schemes.items()
        for cid, c in s.concepts.items()
        if not c.get("deprecated")
        for relation, prefix, local in mappings(c)
        if not (prefix in schemes and schemes[prefix].concepts[local].get("deprecated"))
    )
    path = out / "r9lab-vocabulary.sssom.tsv"
    out.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        f.writelines(f"#{line}\n" for line in yaml.safe_dump(meta, sort_keys=False).splitlines())
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(SSSOM_COLUMNS)
        w.writerows((*row, "semapv:ManualMappingCuration", author_id) for row in rows)
    return path


def _sssom_object(prefix: str, local: str) -> tuple[str, str, str, str]:
    """`object_id`, `object_label`, `object_type` and `object_source` for a mapping's target."""
    if prefix in CODE_LISTS:
        return "", local, "rdfs literal", f"r9lab:{CODE_LISTS[prefix][0]}"
    return f"{prefix}:{local}", "", "", ""


def _pilot_keys(schemes: dict[str, Scheme]) -> tuple[dict[tuple[str, str], set[str]], dict[tuple[str, str], set[str]]]:
    """Two maps of (slug, id) -> the keys of the collection members that map onto that concept.

    The first holds `exact` and `narrow` targets, whose descendants inherit the key; the second
    `close` targets, which carry it alone (SKOS closeMatch says nothing about the narrower
    concepts). A member's key is its notation, and a member carries its own key.
    """
    inherited: dict[tuple[str, str], set[str]] = {}
    own: dict[tuple[str, str], set[str]] = {}
    for slug, s in schemes.items():
        if not s.meta.get("collection"):
            continue
        for cid, c in s.concepts.items():
            if c.get("deprecated"):
                continue
            key = str(cid if c.get("notation") is None else c["notation"])
            inherited.setdefault((slug, cid), set()).add(key)
            for relation, prefix, local in mappings(c):
                target = {"exact": inherited, "narrow": inherited, "close": own}.get(relation)
                if target is not None and prefix in schemes:
                    target.setdefault((prefix, local), set()).add(key)
    return inherited, own


def labels(schemes: dict[str, Scheme], aliases: Iterable[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """Per scheme, each live concept by id: IRI, label, path, definition, scope note, examples, pilot keys, aliases.

    The editorial note and the hidden labels stay out: one is for curators, the other holds misspellings.
    `aliases` are `aliases.load` rows; `aliases` per concept maps a language to the accepted `alt`
    labels of the CC0 layers, since these tables are CC0 too, and `labels` a language to its
    accepted `pref` label.

    The path follows the first `broader` only. `pilot` holds the key of each pilot class that
    maps onto the concept, or as `exact` or `narrow` onto any of its ancestors through every
    `broader` parent; a `close` mapping marks its target alone. `pilot_any` adds the keys of
    every live concept below it, so a coarse answer such as "metal" can be scored as consistent
    with ferrous or non-ferrous rather than as wrong.
    """
    inherited, own = _pilot_keys(schemes)
    alt: dict[str, dict[str, list[str]]] = {}
    pref: dict[str, dict[str, str]] = {}
    for a in aliases:
        if a["status"] != ACCEPTED_ROW or a["layer"] == SHARE_ALIKE:
            continue
        if KINDS[a["kind"]] == SKOS.altLabel:
            alt.setdefault(a["concept"], {}).setdefault(a["lang"], []).append(a["label"])
        elif KINDS[a["kind"]] == SKOS.prefLabel:
            pref.setdefault(a["concept"], {})[a["lang"]] = a["label"]
    out = []
    for slug, s in schemes.items():
        live = sorted(cid for cid, c in s.concepts.items() if not c.get("deprecated"))
        above = {cid: {cid, *ancestors(s, cid)} for cid in live}
        pilot = {
            cid: own.get((slug, cid), set()).union(*(inherited.get((slug, a), set()) for a in above[cid]))
            for cid in live
        }
        concepts = []
        for cid in live:
            chain, node = [cid], s.concepts[cid]
            while node.get("broader"):
                chain.insert(0, node["broader"][0])
                node = s.concepts[chain[0]]
            c = s.concepts[cid]
            below = (d for d in live if cid in above[d])
            concepts.append(
                {
                    "id": cid,
                    "iri": s.iri + cid,
                    "label": c["label"],
                    "path": [s.concepts[a]["label"] for a in chain],
                    "definition": c["definition"].strip() if c.get("definition") else None,
                    "note": c["note"].strip() if c.get("note") else None,
                    "example": [e.strip() for e in texts(c, "example")],
                    "pilot": sorted(pilot[cid]),
                    "pilot_any": sorted(set().union(*(pilot[d] for d in below))),
                    "labels": dict(sorted(pref.get(f"{slug}:{cid}", {}).items())),
                    "aliases": {lang: sorted(set(v)) for lang, v in sorted(alt.get(f"{slug}:{cid}", {}).items())},
                }
            )
        out.append({"slug": slug, "title": s.meta["title"], "iri": s.iri, "concepts": concepts})
    return out


def write_labels(
    schemes: dict[str, Scheme], version: str, out: Path, aliases: Iterable[dict[str, Any]] = ()
) -> list[Path]:
    """Write `labels.json` and `labels.md` into `out`: `labels`, as data and as a table per scheme."""
    out.mkdir(parents=True, exist_ok=True)
    data = labels(schemes, aliases)
    json_path, md_path = out / "labels.json", out / "labels.md"
    json_path.write_text(
        json.dumps({"version": version, "schemes": data}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    lines = [f"# R9lab vocabulary labels {version}"]
    for s in data:
        lines += [
            "",
            f"## {s['title']}",
            "",
            "| id | label | path | definition | pilot | aliases |",
            "|---|---|---|---|---|---|",
        ]
        for c in s["concepts"]:
            names = ", ".join(f"{t} ({lang})" for lang, ts in c["aliases"].items() for t in ts)
            label = "; ".join([c["label"], *(f"{t} ({lang})" for lang, t in c["labels"].items())])
            cells = (c["id"], label, " > ".join(c["path"]), c["definition"] or "", ", ".join(c["pilot"]), names)
            lines.append("| " + " | ".join(v.replace("|", "\\|").replace("\n", " ") for v in cells) + " |")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return [json_path, md_path]
