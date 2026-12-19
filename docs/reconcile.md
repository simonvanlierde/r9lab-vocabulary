# Reconcile names against the vocabulary

`just reconcile` serves a [W3C Reconciliation Service API 0.2](https://reconciliation-api.github.io/specs/0.2/)
endpoint on <http://127.0.0.1:8742/>. OpenRefine and scripts send it free-text material,
component and product names and get back the concepts that may fit, each with a score.

Scores rank candidates for review. A high score alone does not validate a match.

## Start it

From a checkout, after `uv sync`:

```sh
just reconcile
```

It builds the graph from `vocabulary/` and reads `mappings/r9lab-tags.sssom.tsv`.
To serve a release, download its `r9lab-vocabulary.ttl` and `r9lab-tags.sssom.tsv`.
The service checks that both files name the same release, as the [PyST prototype](decisions/0009-publish-tag-mappings-to-pyst.md) does.

```sh
uv run python -m r9lab_vocabulary.reconcile serve --graph r9lab-vocabulary.ttl --tags r9lab-tags.sssom.tsv
```

`--no-tags` matches concept labels only, and `--host` and `--port` move it. `--aliases GRAPH`
adds the `skos:prefLabel`, `skos:altLabel` and `skos:hiddenLabel` triples of another graph, such as
labels in other languages kept outside the vocabulary;
[`tests/fixtures/reconcile/aliases.ttl`](../tests/fixtures/reconcile/aliases.ttl) is a small example.
The service reads every file once at start and keeps nothing between requests. Ctrl-C stops it.

## Languages

Labels in every language are matched, so with the example aliases "Kunststoff" finds the
polymer concept and "Li-ion" the lithium-ion battery. A candidate's `name` is its preferred
label in the language the request asks for: the `lang` parameter (`?lang=de` in the service URL,
or a `lang` form field beside `queries`), else the `Accept-Language` header, else English. A tag such as
`de-CH` falls back to `de`. A hidden label finds a concept but never names it.

Neither is part of Reconciliation API 0.2, which says nothing about language. `Accept-Language`
follows the 1.0 draft. The `lang` parameter is this service's own: to pick the language in
OpenRefine, add `?lang=de` to the service URL you register there.
In the 1.0 draft, a `lang` field inside a query or candidate means the language its text is
written in; this service reads no such field and sets none.

## How a name is scored

A name is folded to lower case, with each run of spaces and punctuation read as one space, so
"PC/ABS" finds the tag "pc+abs". It is then compared with each concept's preferred and alternative labels in every language, its
hidden labels (misspellings that records use) and tags with one of the three scored predicates below. The service skips
`skos:narrowMatch`, `skos:relatedMatch` and rows with no mapped concept.

| Hit | Score |
| --- | --- |
| The concept's IRI, or its preferred label | 100 |
| An alternative label (`skos:altLabel`), a reviewed synonym | 95 |
| A tag mapped with `skos:exactMatch` | 95 |
| A hidden label | 90 |
| A tag mapped with `skos:closeMatch` | 80 |
| A tag mapped with `skos:broadMatch` (the tag is narrower than the concept) | 70 |
| Any of these tags with no rater's agreement yet | 10 less |
| A near spelling of a label, or one inside the other as whole words | at most 60 |

A near spelling has a similarity of at least 0.8 (Python's `difflib`). Its score is the label's
score times 0.6 times that similarity. Each candidate's `features` say how it was found.
A query longer than 500 characters is not a name and gets no candidates, which keeps the slowest
query to milliseconds.

A candidate has `match: true` only when it scores 90 or more and no other candidate ties it.
OpenRefine accepts those on its own when "Auto-match candidates with high confidence" is ticked.
Only five kinds of hit reach 90: the IRI, the preferred label, an alternative label, a hidden
label, and an exact tag a rater agreed with. A near spelling, a close or broad tag, or a tag no rater has seen is never
accepted for you.
So "palstic", a reviewed exact tag, is accepted, but "steel" is not: its tag is a broad match,
and the service offers the generic "ferrous metal" first with the steel grades below it. A
label two schemes share, such as "ferrous metal", is accepted only when the query names a type.

Each scheme is a type. A query with `type` gets candidates from that scheme only. Deprecated
concepts are never offered.

## Agreement with two reference mappings

`uv run python tests/reconcile_accuracy.py` prints this table, and `just py-test` fails if a name in
either set is auto-matched outside its reference mapping when the query asks for materials and components.

| Set | Names with a reference concept | Top 1 | Top 5 | Auto-match agrees | Auto-match differs | Names with none | Auto-matched |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Tags, leave one out | 91 | 52 (57%) | 55 (60%) | 16 | 0 | 4 | 0 |
| Tags, leave one out, no type | 91 | 52 (57%) | 55 (60%) | 16 | 1 | 4 | 0 |
| Babbitt et al. (2020) | 39 | 14 (36%) | 17 (44%) | 4 | 0 | 31 | 0 |
| Babbitt et al. (2020), no type | 39 | 13 (33%) | 17 (44%) | 4 | 1 | 31 | 1 |
| Babbitt et al. (2020), `--no-tags` | 39 | 8 (21%) | 10 (26%) | 4 | 0 | 31 | 0 |

- **Tags, leave one out.** Each distinct tag in the tag mapping file is queried after its own
  tag rows, and any hidden label spelt the same, are taken out of the index. The answer is the
  concept the file maps it to. Preferred labels stay in, and the vocabulary was written with
  these tags in view, so this is easier than names the vocabulary has never seen.
- **Babbitt et al. (2020).** The 11 material classes and 59 assembly names in the development half
  of a public set of bills of materials for consumer electronics
  ([Figshare v4](https://doi.org/10.6084/m9.figshare.11306792.v4), CC0). A language model helped draft
  their reference concepts against materials and components. These assignments await human review.
  After normalization, 10 of the 70 names occur in the index as labels or tags. Five of the 70 occur as tags.
- The main rows ask for the materials and components types, as both answer sets do. Without a
  type, the exact labels of product types win: "graphics card", "remote control" and "speaker"
  are auto-matched to the product types of those names, where the answers give a component or
  none. Pick a type when your names are parts.
- `--aliases GRAPH` adds that graph's labels to every row and a `--no-aliases` row without them.
  The example aliases leave the main Babbitt rows unchanged and add one top-1 hit to the
  `--no-tags` row ("li-ion battery" through the alternative label "Li-ion"). They are test data,
  not reviewed, and the Babbitt names were in view when they were written, so that row is not an
  independent test.
- The counts measure agreement with the two reference mappings. Neither set establishes the error rate on new names.

## What OpenRefine can and cannot do with it

- **Search for match** finds a concept by its exact IRI or by text within a label or indexed tag.
  Suggestions that start with the text appear first. Use it when the right concept is not among the
  candidates.
- **Reconcile against type** works: OpenRefine lists the schemes as types to pick from, and the
  type field suggests schemes by title (`/suggest/type`).
- **Hover preview** shows a small card for a candidate: preferred label, alternative labels with
  their language, definition, broader concepts and scheme (`/preview?id=`). Every value is
  HTML-escaped, and the page may load no script, image or frame.
- **Links from a candidate** open the same card as a page (the manifest's `view`), so they work
  only while the service runs. The view is not the concept IRI: 0.2 clients percent-encode the id
  into the template, and the `https://w3id.org/r9lab/vocabulary/...` IRIs redirect only to the
  repository for now. The concept IRI stays the reconciled value's id.
- **Add columns from reconciled values** (data extension) fetches three properties of a matched
  concept; see below. Property suggest (`/suggest/property`) finds them by name.

## Add columns from reconciled values

The service offers three properties for every scheme (`/properties?type=<scheme IRI>` lists them):

| Property | Values |
| --- | --- |
| `http://www.w3.org/2004/02/skos/core#altLabel` | alternative labels, as text |
| `http://www.w3.org/2004/02/skos/core#notation` | the concept's code in its scheme, where it has one (pilot classes) |
| `http://www.w3.org/2004/02/skos/core#broader` | the broader concepts, as reconciled values |

Each property takes a `lang` setting, English by default. Alternative labels are those in that
language or a regional variant of it (`de` also gives `de-CH`), and broader concepts are named in
it where they have a label in it. An empty `lang` gives alternative labels in every language.
The vocabulary itself has no alternative labels yet, so values come from `--aliases`.
Send the query in an `extend` field, by POST or GET, as for `queries`:

```sh
curl -s http://127.0.0.1:8742/ --data-urlencode \
  'extend={"ids": ["https://w3id.org/r9lab/vocabulary/components/c0002"], "properties": [{"id": "http://www.w3.org/2004/02/skos/core#broader"}]}'
```

An id the service does not know gets no values. An unknown property is a 400.

## OpenRefine

Tested with OpenRefine 3.10.1.

1. Start the service, then open your project in OpenRefine.
2. On the column of names, choose **Reconcile** > **Start reconciling...**.
3. Choose **Add standard service...**, enter `http://127.0.0.1:8742/` and click **Add service**.
   OpenRefine keeps the service's description from this step: after updating the service,
   remove it and add it again.
4. Pick a scheme as the type. **Reconcile against no particular type** also works, but then a
   product type can be accepted for a part of the same name.
5. Leave **Auto-match candidates with high confidence** ticked and click **Start reconciling...**.

Cells the service matched show the concept's label. The others list their candidates with
scores. Click a candidate to accept it for that cell, or the double tick to accept it for every
cell with the same name. **Search for match** under the candidates looks up any concept by name.

## curl

Send the JSON batch in the `queries` field of an `application/x-www-form-urlencoded` POST, up to 1 MiB.
GET also accepts a `queries` parameter. A GET with no parameters returns the service manifest.
`/suggest/entity?prefix=alumin` returns suggestions; `/suggest/type` and `/suggest/property` suggest schemes and data extension properties.
`tests/test_reconcile.py` checks every response against the 0.2 JSON Schemas.

```sh
curl -s http://127.0.0.1:8742/ \
  --data-urlencode 'queries={"q0": {"query": "palstic"}, "q1": {"query": "steel", "type": "https://w3id.org/r9lab/vocabulary/materials/", "limit": 3}}'
```

## Python

```python
import json
import urllib.parse
import urllib.request

queries = {"q0": {"query": "electrical componets"}, "q1": {"query": "copper wire", "limit": 3}}
body = urllib.parse.urlencode({"queries": json.dumps(queries)}).encode()
with urllib.request.urlopen("http://127.0.0.1:8742/", body) as response:
    for key, answer in json.load(response).items():
        for c in answer["result"]:
            print(key, c["id"], c["name"], c["score"], c["match"])
```

Code that imports the package can skip HTTP:

```python
from pathlib import Path

from r9lab_vocabulary import reconcile

index = reconcile.load(None, Path("mappings/r9lab-tags.sssom.tsv"))
print(reconcile.candidates(index, {"query": "palstic"}))
```

## Hosting

The local Python service keeps its index in memory. Public hosting would require a fixed HTTPS URL,
a choice of release, and a manifest that advertises the public HTTPS address for suggestions.
The local manifest builds the suggest, preview and property proposal URLs from the request's `Host` header using `http://`.
