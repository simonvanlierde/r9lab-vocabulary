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

A name is folded to lower case, with hyphens, underscores and runs of spaces read as one space.
It is then compared with each concept's preferred label, its hidden labels (misspellings that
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
So "palstic", a reviewed exact tag, is accepted, but "steel" is not: its tag is a broad match,
and the service offers the generic "ferrous metal" first with the steel grades below it. A
label two schemes share, such as "ferrous metal", is accepted only when the query names a type.

Each scheme is a type. A query with `type` gets candidates from that scheme only. Deprecated
concepts are never offered. The service has no properties, suggest, preview or data extension
endpoints: OpenRefine reconciles without them.

## OpenRefine

Tested with OpenRefine 3.10.1.

1. Start the service, then open your project in OpenRefine.
2. On the column of names, choose **Reconcile** > **Start reconciling...**.
3. Choose **Add standard service...**, enter `http://127.0.0.1:8742/` and click **Add service**.
4. Pick a scheme as the type, or **Reconcile against no particular type**.
5. Leave **Auto-match candidates with high confidence** ticked and click **Start reconciling...**.

Cells the service matched show the concept's label. The others list their candidates with
scores. Click a candidate to accept it for that cell, or the double tick to accept it for every
cell with the same name.

## curl

`queries` is a JSON object of queries by id, sent as a form field. A GET with no parameters
returns the service manifest.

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
machine or a free container tier is enough. A public endpoint would also need a fixed URL
(`documentation` in the manifest points here) and a rule on which release it serves. The
service cannot be a static site: every query needs code to run.
