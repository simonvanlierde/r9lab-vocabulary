# r9lab-vocabulary

[![python](https://github.com/simonvanlierde/r9lab-vocabulary/actions/workflows/python.yml/badge.svg)](https://github.com/simonvanlierde/r9lab-vocabulary/actions/workflows/python.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/simonvanlierde/r9lab-vocabulary/badge)](https://scorecard.dev/viewer/?uri=github.com/simonvanlierde/r9lab-vocabulary)
[![Software Heritage](https://archive.softwareheritage.org/badge/origin/https://github.com/simonvanlierde/r9lab-vocabulary/)](https://archive.softwareheritage.org/browse/origin/?origin_url=https://github.com/simonvanlierde/r9lab-vocabulary)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

The R9lab reference vocabulary names the products, components and materials in repair and disassembly records, as
SKOS concept schemes. Each concept maps to CPC 2.1, UNU-KEYs, WEEE categories, PMDco, Wikidata and BAFU, so a record
tagged here can be joined to those schemes.

Status: experimental, with no release yet. Concept ids will be stable from the first release, v0.1.0, on; labels,
mappings and the product types may still change. The `https://w3id.org/r9lab/vocabulary/` IRIs currently redirect to
this repository. [ADR 0010](docs/decisions/0010-resolve-vocabulary-iris.md) proposes how they will resolve to
individual resources.

## Install

You need [uv](https://docs.astral.sh/uv/). Run the latest version from GitHub without installing it:

```sh
uvx --from git+https://github.com/simonvanlierde/r9lab-vocabulary r9lab-vocabulary --help
```

To keep it installed, run `uv tool install git+https://github.com/simonvanlierde/r9lab-vocabulary`.

## Try it

The commands read the vocabulary from `vocabulary/` in the current directory, so start from a clone. The name matcher
needs no download. Clone the repository and start it:

```sh
git clone https://github.com/simonvanlierde/r9lab-vocabulary
cd r9lab-vocabulary
uvx --from git+https://github.com/simonvanlierde/r9lab-vocabulary r9lab-vocabulary reconcile serve
```

It prints `166 concepts; serving http://127.0.0.1:8742/` and runs until Ctrl-C. In a second terminal, match two
free-text names, one of them misspelled:

```sh
curl -s http://127.0.0.1:8742/ --data-urlencode 'queries={"q0": {"query": "palstic"}, "q1": {"query": "lithium ion battery"}}'
```

Each name gets a ranked list of concepts with their IRIs and scores. "palstic" matches the polymer class. A candidate
is a `match` only when its score is high and no other candidate ties it. The scores rank candidates; no match here
has been validated. The [reconciliation guide](docs/reconcile.md) explains the scores and shows OpenRefine and Python
use.

## What is in it

Four SKOS concept schemes, written by hand in [`vocabulary/`](vocabulary/) and built into one
graph:

| Scheme | Concepts | Scope |
| --- | --- | --- |
| [Material classes](vocabulary/materials.yaml) | 59 | Ashby's six material families: metal, polymer, elastomer, glass, ceramic, hybrid |
| [Component classes](vocabulary/components.yaml) | 59 | Batteries, circuit boards, electronic modules, display, cable, magnet, motor, teardown hardware and internal assemblies |
| [Product types](vocabulary/products.yaml) | 37 | Six product families and 31 types, including four added for repair data |
| [Pilot classes](vocabulary/pilot-classes.yaml) | 11 | The eleven coarse material classes a pilot study sorts photographed parts into, kept as a `skos:Collection` |

Each concept maps (`skos:exactMatch`, `closeMatch`, `broadMatch`, `narrowMatch`,
`relatedMatch`) to the CPC 2.1 subclasses on [vocab.sentier.dev](https://vocab.sentier.dev),
PMDco v3.1.2, Wikidata and EU CPV codes. The CPV code is the one R9lab stores, padded to its 8
digits (R9lab's 302131 is `cpv:30213100`). The graph records UNU-KEY codes as typed literals
such as `r9lab:unuKey "0303"^^r9lab:UNUKEYv1`. Some codes are proxies that need item evidence
before reporting, including internal PC parts, fans and passive power strips. Routers need item evidence before assigning a UNU-KEY.
See the [source checks](docs/crosswalks/source-checks.md#unu-key) and
[ADR 0007](docs/decisions/0007-outside-codes-without-iris.md).

Product types can link to Annex III categories of the WEEE Directive 2012/19/EU
(`weee6:1` to `weee6:6`). Luminaires need item dimensions to select a category. Materials
and components also carry candidate patterns for names in outside lists that have no ids, such
as BAFU activity names (`names: {bafu: [...]}`). Each pattern is checked against every pinned version of its list,
today BAFU:2025 v2 and BAFU:2026 v1, and written out as `dist/name-matches.csv` with a match
count per version. A pattern is a Python regular expression matched case-insensitively anywhere
in the name (`re.search`).

[`mappings/r9lab-tags.sssom.tsv`](mappings/r9lab-tags.sssom.tsv) maps each R9lab
`Material:` or `Keyword:` tag, in lower case and typos included, to a concept, as
[SSSOM](https://mapping-commons.github.io/sssom/): `skos:exactMatch`, `closeMatch`, or
`broadMatch` when the tag is narrower than the concept. A tag with no concept maps to
`sssom:NoTermFound`. Each tag's `subject_id` is `r9lab-tag:`, the field it was typed in, and the
URL-encoded tag (`r9lab-tag:material/pc%2Babs`, under `https://w3id.org/r9lab/vocabulary/tags/`), so
"pc" as a material and as a product keyword are two tags ([ADR 0008](docs/decisions/0008-tag-ids-carry-their-field.md)).
A tag that could be one of several concepts, such as "rubber", maps with `broadMatch` to the concept
over all of them. A tag whose concept depends on the record, such as "fan blades", maps to
`sssom:NoTermFound` until each record is sorted; [the tag proposals](docs/tag-concept-proposals.md)
say how. Joined on `concept` with `dist/name-matches.csv`, it gives each
tag its BAFU activity names.

People review the tag mappings on a local page; [curating the vocabulary](docs/curating.md#review-the-tag-mappings) explains how.

Concept ids are opaque and never reused: a concept that goes away is marked `deprecated`,
with `replaced_by`, and stays in the file. The UNU-KEY names are under a non-commercial
licence, so only their codes are kept.

Each scheme, and the vocabulary as a whole (`https://w3id.org/r9lab/vocabulary/`, a
`dcat:Dataset` made of the schemes), says who made it, when, and which release it is, with a
version IRI such as `https://w3id.org/r9lab/vocabulary/0.1.0/materials/`.
[ADR 0004](docs/decisions/0004-versioned-iris-and-scheme-dates.md) lists the fields and where
each comes from.
The [publication audit](docs/publication-audit.md) records the SKOS, VocPub and FAIR checks.

## Build the files

Once v0.1.0 is out, each [release](https://github.com/simonvanlierde/r9lab-vocabulary/releases) will carry the
files listed below, except `name-matches.csv`, plus `mappings/r9lab-tags.sssom.tsv`. Until then, build them from a
clone with [just](https://just.systems) and the [development setup](DEVELOPMENT.md#set-up):

```sh
just update      # fetch the pinned CPC 2.1, PMDco and BAFU files, then write dist/
just names       # print every name each pattern matches (--summary for counts)
just wikidata    # print every Wikidata link beside the item's current label
just diff v0.1.0 # what changed since a release, as Markdown for its notes
```

`just diff <tag>` reads `vocabulary/` at the tag and lists the concepts added, deprecated and
removed since, and those whose mappings or label changed. It exits 1 when a concept id at the
tag is gone: deprecate a concept with `replaced_by`, never delete it.

`just update` runs `just pipeline` and then `just rdf`, and prints how the match counts in
`dist/name-matches.csv` changed. `just rdf` alone needs the pipeline output. It writes:

- `dist/r9lab-vocabulary.ttl` and `dist/r9lab-vocabulary.jsonld`: the SKOS graph.
  `just pyst-round-trip` loads it into a throwaway [PyST](https://github.com/cauldron/py-semantic-taxonomy)
  in Docker, reads every scheme and concept back and fails on a statement lost or added.
  `tests/pyst/round_trip.py` says how the graph is reshaped for PyST's API.
- `dist/name-matches.csv`: each name pattern with its match count per version.
- `dist/r9lab.shacl.ttl`: the vocabulary's own SHACL shapes. Check a copy of the graph with
  `pyshacl -s r9lab.shacl.ttl r9lab-vocabulary.ttl`.
- `dist/r9lab-vocabulary.sssom.tsv`: every mapping as an [SSSOM](https://mapping-commons.github.io/sssom/)
  row, for tools that read crosswalks without parsing SKOS. `just sssom-validate` checks it
  with sssom-py. Mappings from or to a deprecated concept are left out; the SKOS graph keeps
  them. The file has no `mapping_date` column, because the YAML records no date per mapping.
  A UNU-KEY row is an SSSOM 1.0 literal mapping, with the code in `object_label` and no `object_id`.
- `dist/labels.json` and `dist/labels.md`: per scheme, each non-deprecated concept by id with
  its IRI, label, label path from its top concept, definition, and the keys of the pilot
  classes it falls under (`pilot`), plus the keys of every concept below it (`pilot_any`). A model prompt can quote them. `labels.json` also carries
  each scope note and example; the editorial note stays out. Evaluation answers are not kept
  in this repository.

The shapes require an English `prefLabel` and an `inScheme` on every concept, IRIs as mapping
targets, a replacement in use for a deprecated concept, and the release metadata above on every
scheme. The tests run them, with [skohub-shapes](https://github.com/skohub-io/skohub-shapes)'
SKOS rules (`tests/fixtures/skohub-skos.shacl.ttl`), on the graph `vocabulary/` builds.

`just rdf` refuses to write anything while a rule is broken: an unknown `broader`, a cycle,
a duplicate label, an `exactMatch` that is also a `broadMatch`, a CPC code or PMDco id
missing from the pinned files, a WEEE category other than 1 to 6, or a name pattern that matches no live name in a version.
The scheme slugs `tags` and `terms` are taken by other IRIs under the base.

Every `r9lab-vocabulary` command exits 0 on success and 1 on a broken rule, or for `wikidata` a
missing or redirected item. Exit 2 is a bad argument (an unknown `names --source`, a `diff` ref
with no `vocabulary/`), and 3 means the pipeline output is missing: run `just pipeline`.

## Documentation

- [Curating the vocabulary](docs/curating.md): writing a concept's text, sorting a part, reviewing the tag mappings
  and adding a name list.
- [Reconciliation guide](docs/reconcile.md), [review protocol](docs/review-protocol.md) and
  [accessibility](docs/accessibility.md).
- [Decisions](docs/decisions/) and the [publication audit](docs/publication-audit.md).

## Proposals for review

- [Open Repair Data Standard crosswalk](docs/crosswalks/ords.md)
- [CIRPASS-2 Digital Product Passport crosswalk](docs/crosswalks/cirpass-2.md)
- [UNU-KEY and BAFU source checks](docs/crosswalks/source-checks.md)
- [PyST tag mappings](docs/decisions/0009-publish-tag-mappings-to-pyst.md) and [toolkit scope](docs/toolkit-scope.md)

`just crosswalk-check` validates the ORDS and CIRPASS-2 review tables. The
proposals have their own validation and stay outside the vocabulary release exports.

## Contributing

[DEVELOPMENT.md](DEVELOPMENT.md) has the setup, the checks, the pipeline and the release steps. Questions and bugs:
see [CONTRIBUTING.md](.github/CONTRIBUTING.md).

## License

The code is under [Apache-2.0](LICENSE). The vocabulary in `vocabulary/` and the files built
from it are dedicated to the public domain under [CC0 1.0](LICENSES/CC0-1.0.txt).
[ATTRIBUTION.md](ATTRIBUTION.md) lists what it links to and on what terms.
