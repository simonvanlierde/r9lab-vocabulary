# Reconcile names against the vocabulary

`just reconcile` serves a [W3C Reconciliation Service API 0.2](https://reconciliation-api.github.io/specs/0.2/)
endpoint on <http://127.0.0.1:8742/>. OpenRefine and scripts send it free-text material,
component and product names and get back the concepts that may fit, each with a score.

The scores rank candidates. They are not probabilities, and no match the service returns has
been checked by a person. Treat each one as a suggestion until you have read it.

## Start it

From a checkout, after `uv sync`:

```sh
just reconcile
```

It builds the graph from `vocabulary/` and reads `mappings/r9lab-tags.sssom.tsv`. To serve a
release instead, download its `r9lab-vocabulary.ttl` and `r9lab-tags.sssom.tsv` and run:

```sh
uv run python -m r9lab_vocabulary.reconcile serve --graph r9lab-vocabulary.ttl --tags r9lab-tags.sssom.tsv
```

`--no-tags` matches concept labels only, and `--host` and `--port` move it. The service reads
both files once at start and keeps nothing between requests. Ctrl-C stops it.

## How a name is scored

A name is folded to lower case, with each run of spaces and punctuation read as one space, so
"PC/ABS" finds the tag "pc+abs". It is then compared with each concept's preferred label, its hidden labels (misspellings that
records use) and every tag in the tag mapping file.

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

A candidate has `match: true` only when it scores 90 or more and no other candidate ties it.
OpenRefine accepts those on its own when "Auto-match candidates with high confidence" is ticked.
Only four kinds of hit reach 90: the IRI, the preferred label, a hidden label, and an exact tag a
rater agreed with. A near spelling, a close or broad tag, or a tag no rater has seen is never
accepted for you.
So "palstic", a reviewed exact tag, is accepted, but "steel" is not: its tag is a broad match,
and the service offers the generic "ferrous metal" first with the steel grades below it. A
label two schemes share, such as "ferrous metal", is accepted only when the query names a type.

Each scheme is a type. A query with `type` gets candidates from that scheme only. Deprecated
concepts are never offered.

## How often it is right

`uv run python tests/reconcile_accuracy.py` prints this table, and `just py-test` fails if a name in
either set is auto-matched to a wrong concept when it asks for materials and components.

| Set | Names with a concept | Top 1 | Top 5 | Auto-matched right | Auto-matched wrong | Names with none | Auto-matched |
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
  ([doi:10.6084/m9.figshare.11306792](https://doi.org/10.6084/m9.figshare.11306792), CC0). The
  answers were drafted with a language model, against materials and components only, and no
  person has reviewed them. Five of the 70 names are also tags in the tag file.
- The main rows ask for the materials and components types, as both answer sets do. Without a
  type, the exact labels of product types win: "graphics card", "remote control" and "speaker"
  are auto-matched to the product types of those names, where the answers give a component or
  none. Pick a type when your names are parts.
- These are small sets with one reader's answers. Take the numbers as a rough guide to how often
  you will need to pick a candidate by hand, not as a measured error rate.

## What OpenRefine can and cannot do with it

- **Search for match** works: the service offers entity suggest, which finds a concept by the
  start of any of its labels or tags as you type. Use it when the right concept is not among the
  candidates.
- **Reconcile against type** works: OpenRefine lists the schemes as types to pick from.
- **Hover preview** and links from a candidate to a concept page do not: the service has no
  preview or view endpoint. Read the concept's definition in `dist/labels.md` or the Turtle.
- **Add columns from reconciled values** (data extension) and property suggest do not exist.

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

`queries` is a JSON object of queries by id, sent as a form field. A GET with no parameters
returns the service manifest, and `/suggest/entity?prefix=alumin` the suggest answers. A POST
body may be up to 1 MiB.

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

The service needs no database and no state, so any host that runs Python 3.14 can serve it
behind HTTPS, which the API asks of a public endpoint. It loads in about 0.2 s and answered 100
queries in about 0.17 s on one core in a single measurement. One process on a small virtual
machine or a free container tier is enough. The manifest builds the suggest URL from the
request's `Host` header with `http://`, so behind an HTTPS proxy that would need changing. A
public endpoint would also need a fixed URL
(`documentation` in the manifest points here) and a rule on which release it serves. The
service cannot be a static site: every query needs code to run.
