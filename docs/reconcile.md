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

`--no-tags` matches concept labels only, and `--host` and `--port` move it. The service reads
both files once at start and keeps nothing between requests. Ctrl-C stops it.

## How a name is scored

A name is folded to lower case, with each run of spaces and punctuation read as one space, so
"PC/ABS" finds the tag "pc+abs". It is then compared with each concept's preferred label, its hidden labels (misspellings that
records use) and tags with one of the three scored predicates below. The service skips
`skos:narrowMatch`, `skos:relatedMatch` and rows with no mapped concept.

| Hit | Score |
| --- | --- |
| The concept's IRI, or its preferred label | 100 |
| A tag mapped with `skos:exactMatch` | 95 |
| A hidden label | 90 |
| A tag mapped with `skos:closeMatch` | 80 |
| A tag mapped with `skos:broadMatch` (the tag is narrower than the concept) | 70 |
| Any of these tags with no rater's agreement yet | 10 less |
| A near spelling of a label, or one inside the other as whole words | at most 60 |

A near spelling has a similarity of at least 0.8 (Python's `difflib`). Its score is the label's
score times 0.6 times that similarity. Each candidate's `features` say how it was found.

A candidate has `match: true` only when the query names a type, it scores 90 or more, and no
other candidate ties it.
OpenRefine accepts those on its own when "Auto-match candidates with high confidence" is ticked.
Only four kinds of hit reach 90: the IRI, the preferred label, a hidden label, and an exact tag a
rater agreed with. A near spelling, a close or broad tag, or a tag no rater has seen is never
accepted for you.
So "palstic" with the materials type, a reviewed exact tag, is accepted, but "steel" is not: its
tag is a broad match, and the service offers the generic "ferrous metal" first with the steel
grades below it. A query with no type gets the same ranked candidates but is never accepted,
because a product type can share its name with a part: without a type, "speaker" would find the
product type where a bill of materials means the component.

Each scheme is a type. A query with `type` gets candidates from that scheme only. Deprecated
concepts are never offered.

## Agreement with two reference mappings

`uv run python tests/reconcile_accuracy.py` prints this table, and `just py-test` fails if a name in
either set is auto-matched outside its reference mapping when the query asks for materials and
components, or is auto-matched at all without a type.

| Set | Names with a reference concept | Top 1 | Top 5 | Auto-match agrees | Auto-match differs | Names with none | Auto-matched |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Tags, leave one out | 91 | 52 (57%) | 55 (60%) | 16 | 0 | 4 | 0 |
| Tags, leave one out, no type | 91 | 52 (57%) | 55 (60%) | 0 | 0 | 4 | 0 |
| Babbitt et al. (2020) | 39 | 14 (36%) | 17 (44%) | 4 | 0 | 31 | 0 |
| Babbitt et al. (2020), no type | 39 | 13 (33%) | 17 (44%) | 0 | 0 | 31 | 0 |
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
  type, the exact labels of product types rank first: "graphics card", "remote control" and
  "speaker" find the product types of those names, where the answers give a component or none.
  That is why a query with no type is never auto-matched. Ranking is the same as before that
  rule, so the top 1 and top 5 columns did not change. Pick a type to get auto-matches.
- The counts measure agreement with the two reference mappings. Neither set establishes the error rate on new names.

## What OpenRefine can and cannot do with it

- **Search for match** finds a concept by its exact IRI or by text within a label or indexed tag.
  Suggestions that start with the text appear first. Use it when the right concept is not among the
  candidates.
- **Reconcile against type** works: OpenRefine lists the schemes as types to pick from.
- **Hover preview** shows a candidate's label, definition, scheme and broader concepts, from
  `/preview?id=<concept IRI>`. Links from a candidate to a concept page do not work: the service
  has no view endpoint.
- **Add columns from reconciled values** (data extension) and property suggest do not exist.

## OpenRefine

Tested with OpenRefine 3.10.1.

1. Start the service, then open your project in OpenRefine.
2. On the column of names, choose **Reconcile** > **Start reconciling...**.
3. Choose **Add standard service...**, enter `http://127.0.0.1:8742/` and click **Add service**.
   OpenRefine keeps the service's description from this step: after updating the service,
   remove it and add it again.
4. Pick a scheme as the type. **Reconcile against no particular type** also works, but then no
   cell is matched for you: every cell lists its candidates for you to choose.
5. Leave **Auto-match candidates with high confidence** ticked and click **Start reconciling...**.

Cells the service matched show the concept's label. The others list their candidates with
scores. Click a candidate to accept it for that cell, or the double tick to accept it for every
cell with the same name. **Search for match** under the candidates looks up any concept by name.

## curl

Send the JSON batch in the `queries` field of an `application/x-www-form-urlencoded` POST, up to 1 MiB.
GET also accepts a `queries` parameter. A GET with no parameters returns the service manifest.
`/suggest/entity?prefix=alumin` returns suggestions, and `/preview?id=<concept IRI>` a concept's
preview as HTML.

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

The local Python service keeps its index in memory. Public hosting would require a fixed HTTPS URL
and a choice of release. By default the manifest builds its suggest and preview URLs from the
request's `Host` header with `http://`. Behind a reverse proxy that ends HTTPS, start the service
with `--public-url https://vocab.example.org`, the address clients reach. The manifest then always
names that address, whatever `Host`, `X-Forwarded-Host` or `Forwarded` header a client sends, so no
client can point another user's cached service description elsewhere. The proxy must serve the
service at the root path: the manifest has no path prefix.

The service closes a connection that stays silent for 30 seconds, and refuses a POST over 1 MiB.
The preview page sends a Content-Security-Policy that allows its own inline style and nothing else.
