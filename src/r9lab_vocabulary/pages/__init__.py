"""Write the built vocabulary as static HTML pages: `r9lab-vocabulary site`.

`write` reads the CC0 graph `rdf` wrote, plus its BAFU name-pattern counts and the ORDS review
table, and writes an index of schemes, one page per scheme with its concepts as a tree, and one
page per concept. A concept's page sits at its IRI's path under the base, plus `.html`
(`https://w3id.org/r9lab/vocabulary/materials/m0002` is `materials/m0002.html`), so one w3id rule can
send a browser to it (docs/concept-pages.md).

What the pages leave out follows ATTRIBUTION.md: UNU-KEY codes without their names, ORDS category
codes without their names, BAFU patterns and counts without the activity names, and no hidden labels
or editorial notes. The CC BY-SA aliases are in a file of their own and never read here.
"""

from __future__ import annotations

import csv
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import jinja2
from rdflib import DCAT, DCTERMS, OWL, RDF, SKOS, Graph, Literal, URIRef

from r9lab_vocabulary.scheme import BASE, CODE_LISTS, PREFIXES, RELATIONS, TERMS

if TYPE_CHECKING:
    from collections.abc import Iterable

HERE = Path(__file__).parent
# Copied into the site so its download links, and a w3id rule for RDF requests, have a target.
DOWNLOADS = ("r9lab-vocabulary.ttl", "r9lab-vocabulary.jsonld", "r9lab-vocabulary.sssom.tsv")
ORDS_CODELIST = (
    "https://media.githubusercontent.com/media/openrepair/data/2af16342c751f56e28e2f62d018f051e7f22aed0/"
    "OpenRepairData_v0.3_Product_Categories_eee.csv"
)
# Outside schemes by CURIE prefix, as the crosswalk table names them.
SCHEME_NAMES = {
    "cpc": "CPC 2.1",
    "wd": "Wikidata",
    "pmdco": "PMDco",
    "cpv": "EU CPV",
    "weee6": "WEEE Annex III category",
}
# Autonyms for the language switch; any other tag shows as itself.
LANGUAGE_NAMES = {"en": "English", "nl": "Nederlands", "fr": "Français", "de": "Deutsch", "es": "Español"}
MATCH_WORDS = {v: k for k, v in RELATIONS.items()}


@dataclass
class Concept:
    """One concept as the pages show it."""

    slug: str
    id: str
    iri: str
    labels: dict[str, str]  # language -> the label shown in it: the prefLabel, else the first altLabel
    pref: dict[str, list[str]]
    alt: dict[str, list[str]]
    definition: str | None
    source: str | None
    examples: list[str]
    note: str | None
    notation: str | None
    deprecated: bool
    broader: list[str] = field(default_factory=list)  # IRIs
    narrower: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    replaced_by: list[str] = field(default_factory=list)
    matches: list[dict[str, str | None]] = field(default_factory=list)
    names: list[dict[str, str]] = field(default_factory=list)  # BAFU patterns and their counts

    @property
    def href(self) -> str:
        """The page, from the site root."""
        return f"{self.slug}/{self.id}.html"


@dataclass
class Scheme:
    """One scheme as the pages show it, with its concepts by IRI."""

    slug: str
    iri: str
    title: str
    description: str | None
    version: str | None
    version_iri: str | None
    modified: str | None
    concepts: dict[str, Concept]

    def tree(self) -> list[dict[str, Any]]:
        """The live concepts as nested `{"c": concept, "kids": [...]}`, top concepts first, by id.

        A concept with two broader concepts shows under both. A chain that loops back stops there.
        """

        def grow(iri: str, seen: frozenset[str]) -> dict[str, Any]:
            kids = sorted(k for k in self.concepts[iri].narrower if k in self.concepts and k not in seen)
            live = [k for k in kids if not self.concepts[k].deprecated]
            return {"c": self.concepts[iri], "kids": [grow(k, seen | {k}) for k in live]}

        tops = sorted(
            i for i, c in self.concepts.items() if not c.deprecated and not any(b in self.concepts for b in c.broader)
        )
        return [grow(i, frozenset({i})) for i in tops]


def _texts(g: Graph, node: URIRef, prop: URIRef) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for o in g.objects(node, prop):
        if isinstance(o, Literal):
            out.setdefault(o.language or "en", []).append(str(o))
    return {lang: sorted(v) for lang, v in sorted(out.items())}


def _one(g: Graph, node: URIRef, prop: URIRef) -> str | None:
    """The English (or untagged) value of `prop`, if any."""
    values = [str(o) for o in g.objects(node, prop) if getattr(o, "language", None) in {"en", None}]
    return min(values) if values else None


def read_graph(g: Graph) -> list[Scheme]:
    """The vocabulary's schemes and concepts, as the pages show them, sorted by slug and id."""
    schemes = []
    for s in map(URIRef, sorted(map(str, g.subjects(RDF.type, SKOS.ConceptScheme)))):
        if not s.startswith(BASE):
            continue
        concepts = {}
        for node in map(URIRef, sorted(map(str, g.subjects(SKOS.inScheme, s)))):
            pref, alt = _texts(g, node, SKOS.prefLabel), _texts(g, node, SKOS.altLabel)
            labels = {lang: v[0] for lang, v in alt.items()} | {lang: v[0] for lang, v in pref.items()}
            source = g.value(node, DCTERMS.source)
            c = Concept(
                slug=str(s).removeprefix(BASE).strip("/"),
                id=str(node).removeprefix(str(s)),
                iri=str(node),
                labels=labels,
                pref=pref,
                alt=alt,
                definition=_one(g, node, SKOS.definition),
                source=str(source) if source is not None else None,
                examples=_texts(g, node, SKOS.example).get("en", []),
                note=_one(g, node, SKOS.scopeNote),
                notation=_one(g, node, SKOS.notation),
                deprecated=(node, OWL.deprecated, None) in g and bool(g.value(node, OWL.deprecated).toPython()),
                broader=sorted(map(str, g.objects(node, SKOS.broader))),
                narrower=sorted(map(str, g.objects(node, SKOS.narrower))),
                related=sorted(map(str, g.objects(node, SKOS.related))),
                replaced_by=sorted(map(str, g.objects(node, DCTERMS.isReplacedBy))),
                matches=_matches(g, node),
            )
            concepts[c.iri] = c
        schemes.append(
            Scheme(
                slug=str(s).removeprefix(BASE).strip("/"),
                iri=str(s),
                title=_one(g, s, SKOS.prefLabel) or str(s),
                description=_one(g, s, DCTERMS.description),
                version=_one(g, s, OWL.versionInfo),
                version_iri=str(v) if (v := g.value(s, OWL.versionIRI)) is not None else None,
                modified=str(m) if (m := g.value(s, DCTERMS.modified)) is not None else None,
                concepts=concepts,
            )
        )
    return schemes


def _matches(g: Graph, node: URIRef) -> list[dict[str, str | None]]:
    """The concept's mapping rows: match type, scheme, the code or id shown, and the target IRI if it has one."""
    rows: list[dict[str, str | None]] = []
    for prop, word in MATCH_WORDS.items():
        for o in sorted(map(str, g.objects(node, prop))):
            if o.startswith(BASE):
                rows.append({"match": word, "scheme": "R9lab", "code": o.removeprefix(BASE), "iri": o})
                continue
            prefix = next((p for p, base in PREFIXES.items() if o.startswith(base)), None)
            name = SCHEME_NAMES.get(prefix or "", "")
            rows.append(
                {"match": word, "scheme": name, "code": o.removeprefix(PREFIXES.get(prefix or "", "")), "iri": o}
            )
    # A UNU-KEY is a code only; its names are under a non-commercial licence and never shown.
    labels = {TERMS + dt: label.removesuffix(" code") for dt, label in CODE_LISTS.values()}
    rows += [
        {"match": "code", "scheme": labels.get(str(o.datatype), "UNU-KEY"), "code": str(o), "iri": None}
        for o in g.objects(node, URIRef(TERMS + "unuKey"))
        if isinstance(o, Literal)
    ]
    return sorted(rows, key=lambda r: (r["scheme"] or "", r["code"] or ""))


def _ords(path: Path, by_iri: dict[str, Concept]) -> None:
    """Add each proposed ORDS link in the review table to its product type: code and relation, never the name."""
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            c = by_iri.get(f"{BASE}products/{row['r9lab_product_id']}")
            if c is not None and row["relation"] in RELATIONS:
                c.matches.append(
                    {
                        "match": row["relation"],
                        "scheme": "ORDS v0.3 (proposed)",
                        "code": row["product_category_id"],
                        "iri": None,
                    }
                )


def _names(path: Path, by_iri: dict[str, Concept]) -> None:
    """Add each BAFU name pattern from `name-matches.csv`, with how many names it matches per version."""
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if (c := by_iri.get(row["concept"])) is not None:
                family, _, ver = row["source"].partition("-")
                year, _, release = ver.partition("-")
                c.names.append(
                    {"source": f"{family.upper()}:{year} {release}", "pattern": row["pattern"], "count": row["matches"]}
                )


def write(graph: Graph, out: Path, dist: Path, ords: Path | None = None) -> list[Path]:
    """Write the site into `out` (emptied first if it holds an earlier site) and return the pages written.

    `dist` is where `rdf` wrote, for its `name-matches.csv` and the download files; `ords` the ORDS
    review table. A missing file is skipped.
    """
    schemes = read_graph(graph)
    by_iri = {i: c for s in schemes for i, c in s.concepts.items()}
    if ords is not None and ords.exists():
        _ords(ords, by_iri)
    if (dist / "name-matches.csv").exists():
        _names(dist / "name-matches.csv", by_iri)
    langs = ["en", *sorted({lang for c in by_iri.values() for lang in c.labels} - {"en"})]
    vocab = URIRef(BASE)
    landing = graph.value(vocab, DCAT.landingPage)
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(HERE / "templates"),
        autoescape=True,
        undefined=jinja2.StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    common = {
        "langs": langs,
        "language_names": LANGUAGE_NAMES,
        "by_iri": by_iri,
        "base": BASE,
        "version": _one(graph, vocab, OWL.versionInfo),
        "repo": str(landing) if landing is not None else None,
        "ords_codelist": ORDS_CODELIST,
        "internal": internal,
        # No `<` in a script block: `</script>` would end it and `<!--` changes how it is parsed.
        "json": lambda value: json.dumps(value, ensure_ascii=False).replace("<", "\\u003c"),
    }
    if out.exists():
        # Only a folder this command wrote is emptied: `--out` pointed at anything else stops here.
        if any(out.iterdir()) and not (out / "site.js").is_file():
            msg = f"{out} is not empty and holds no earlier site; choose an empty or new folder"
            raise FileExistsError(msg)
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for asset in ("site.css", "site.js"):
        shutil.copy(HERE / asset, out / asset)
    downloads = [name for name in DOWNLOADS if (dist / name).exists()]
    for name in downloads:
        shutil.copy(dist / name, out / name)
    pages = [out / "index.html"]
    _render(env, "index.jinja", pages[0], common, root="", schemes=schemes, downloads=downloads)
    for s in schemes:
        (out / s.slug).mkdir()
        pages.append(out / s.slug / "index.html")
        _render(env, "scheme.jinja", pages[-1], common, root="../", s=s)
        for c in s.concepts.values():
            pages.append(out / c.href)
            _render(env, "concept.jinja", pages[-1], common, root="../", s=s, c=c)
    return pages


def _render(env: jinja2.Environment, template: str, path: Path, common: dict[str, Any], **context: Any) -> None:  # noqa: ANN401
    path.write_text(env.get_template(template).render(**common, **context), encoding="utf-8")


def internal(iris: Iterable[str], by_iri: dict[str, Concept]) -> list[Concept]:
    """The concepts of this vocabulary among `iris`."""
    return [by_iri[i] for i in iris if i in by_iri]
