---
status: proposed
date: 2026-12-10
---

# Aliases in per-language side files, one layer per licence

## Context and Problem Statement

The concepts need labels in Dutch, French and other languages, and more English aliases, as
`skos:altLabel` and `skos:hiddenLabel` with language tags. Candidates come from Wikidata (CC0),
from Wiktionary through kaikki.org (CC BY-SA 4.0), from people and from models, and a review
accepts or rejects each one. The vocabulary is CC0 so its labels can flow to Wikidata and PyST.

The hand-written YAML has flow lists and comments, and PyYAML drops both on dump, so a tool that
writes aliases into `vocabulary/*.yaml` would reformat every file. A CC BY-SA label merged into
the CC0 graph would put the release under share-alike terms. And a review tool that keeps only
accepted words loses the rejections a later miner needs to skip, and the attribution of an
accepted kaikki word.

## Considered Options

* Alias lists in the scheme YAML, next to `hidden`
* One alias side file per language, all sources together
* One side file per language and per layer, a layer having one licence, plus a decision log

## Decision Outcome

Chosen: per-language files split by layer, and a JSON Lines decision log, because only that
keeps the YAML untouched, a review batch as one clean diff, and each licence in its own file.

### Where aliases live

`vocabulary/aliases/<layer>/<lang>.yaml`, one language per file, the language a BCP 47 tag in
canonical case (`nl`, `en-GB`, `sr-Latn`), so one language has one file name.
The layers, each with one licence:

| Layer | Holds | Licence |
| --- | --- | --- |
| `curated` | labels written by a reviewer | CC0-1.0 |
| `wikidata` | labels and aliases of the concept's Wikidata item | CC0-1.0 |
| `kaikki` | words from Wiktionary through kaikki.org | CC-BY-SA-4.0 |

A row's licence follows its source, not its reviewer: a kaikki word a person accepts stays in
the `kaikki` layer. A new licence needs a new layer and an amendment to this record.

The scheme YAML keeps what it has now: the English `label` (`skos:prefLabel`), definitions,
notes, mappings, and the hand-written English `hidden` misspellings. Every other alias lives in
a side file.

### What an alias row holds

[`schemas/alias-file.schema.json`](../../schemas/alias-file.schema.json) is the contract. A file
names its `layer` and `license` and lists rows with:

* `concept`: the concept CURIE, `<scheme slug>:<id>`, as in the SSSOM files
* `label`: the text, no outer whitespace
* `kind`: `alt` or `hidden`, or `pref` (see the amendment below)
* `lang`: the language tag, equal to the file name
* `source`: `id` (CURIE or URL of the entry the label came from) and `license` (SPDX id)
* `status`: `accepted` or `proposed`; only accepted rows are built
* `reviewer`: the `reviewer_id` of the log line that accepted it, required once accepted
* `date`: of the review, or of the import for a proposed row
* `record_id`: that log line, required once accepted

The schema ties each layer to its licence and every row's source licence to the file's. YAML
dates load as dates, so a loader validates after a JSON round trip.

### Decision log

Verdicts are logged as in the mapping review log ([ADR 0005](0005-mapping-review-log.md)): one
line per rater per verdict, accepted, rejected and unsure alike, and no line is deleted.
[`schemas/alias-decision.schema.json`](../../schemas/alias-decision.schema.json) uses SSSOM 1.1
slot names where SSSOM has one: `record_id`, `subject_id` (the concept), `predicate_id`
(`skos:altLabel`, `skos:hiddenLabel`, or `skos:prefLabel` as amended below), `object_type` (`rdfs literal`), `object_label`,
`mapping_justification`, `author_id`, `mapping_provider`, `mapping_tool`, `confidence`,
`reviewer_id`, `reviewer_label`, `reviewer_agreement`, `review_date`, `subject_source_version`.

* `reviewer_agreement` is the verdict: 1 accepts, -1 rejects, 0 is unsure. An unsure verdict
  leaves the candidate's row `proposed`, so it is not built; a later verdict decides it.
* `mapping_justification` says how the proposer found the candidate (`semapv:LexicalMatching`
  for a kaikki translation, `semapv:MappingChaining` for the aliases of the concept's Wikidata
  item, `semapv:ManualMappingCuration` for a label a person wrote). A review does not rewrite it.
* `mapping_provider` is the URL of the source that proposed the candidate (`https://kaikki.org/`,
  `https://www.wikidata.org/`), and `author_id` the ORCID of a person who did. A line has one or
  both.
* `reviewer_id` says what kind of reviewer it was by its prefix: `orcid:` for a person, `model:`
  for a model, which an SSSOM export declares in its `curie_map` (expansion in the amendment of
  2026-12-19 below).

Extensions, to be declared as SSSOM `extension_definitions` on export: `label_language`,
`source_id`, `source_license`, `prompt_sha256`.

Each apply of a review writes one log per layer, at
`vocabulary/aliases/<layer>/decisions/<YYYY-MM-DD>-<slug>.jsonl`; a line's layer is that of its
candidate's source. A log has its layer's licence, so a log of kaikki words, rejected ones
included, is CC BY-SA 4.0 and never sits in the CC0 tree. `REUSE.toml` labels each path to match.
A log is written once and never edited, so a line's `record_id`, `<layer>/<log file stem>/<line
number>` (for example `kaikki/2026-12-10-batch-1/4`), is unique across all logs. Each accepted
row resolves to the line that accepted it, with the candidate's source and licence intact.

### How layers merge into SKOS

* Accepted rows of the CC0 layers are added to the CC0 graph as `skos:altLabel`,
  `skos:hiddenLabel` or (amended below) `skos:prefLabel`, with the row's language tag.
* The `kaikki` layer builds a separate graph, released as its own file under CC BY-SA 4.0 with
  attribution. It is never merged into the CC0 RDF file, and the CC0 release reads the same with
  or without it.
* The CC0 layers have no order: the graph is their union, and a label in two layers is one
  triple. A label in both a CC0 layer and `kaikki` is in the CC0 graph through the CC0 row.
* The build fails on an alias equal to the same concept's preferred label in that language, on
  one label that is both `alt` and `hidden` on one concept (SKOS keeps the two disjoint), and on
  one normalised alias on two concepts of one scheme. An alias is normalised as the reconciliation
  service matches names (`r9lab_vocabulary.norm`): Unicode NFKC, case-folded, each run
  of spaces and punctuation one space.

### Consequences

* Good: the YAML diff stays empty when aliases change, and a review batch is one file per
  language and layer.
* Good: rejected candidates survive, so a miner can skip them and acceptance per source or model
  can be counted.
* Good: sensebank and this repo share a schema and one fixture
  (`tests/fixtures/alias-contract/`), not code.
* Bad: a concept's labels are spread over several files; `labels.md` is where a reader sees them
  together.
* Bad: the log's extension fields are not SSSOM slots, so an SSSOM export must declare them.

## Amendment 2026-12-11: preferred labels in other languages

The concepts had English preferred labels only, so a reviewed Dutch or French name had nowhere
to go but `skos:altLabel`. An alias row may now have `kind: pref`, built as `skos:prefLabel` with
the row's language tag, and a log line may have `predicate_id: skos:prefLabel`.

* At most one accepted `pref` per concept and language across the CC0 layers. The same label in
  two CC0 layers is one triple; two different labels fail the build as two prefLabels in one
  language.
* No `pref` in a language the scheme YAML labels (English now, regional tags such as `en-GB`
  included): the YAML `label` is that prefLabel, and the build refuses the row.
* The `kaikki` layer carries no `pref`, and a CC BY-SA log line no `skos:prefLabel`, so every
  preferred label stays CC0. Both schemas refuse it.
* The label rules above hold for a side-file prefLabel as for the YAML one: an alias equal to it
  fails, and so does one normalised prefLabel on two concepts of a scheme.
* `labels.json` lists a concept's accepted `pref` labels under `labels`, by language, and
  `labels.md` adds them to the label column.

## Amendment 2026-12-19: what the `model:` prefix expands to

An SSSOM export of the decision logs must declare every prefix it uses, and `model:` had no
expansion. Options:

* `https://w3id.org/r9lab/vocabulary/models/`, a namespace beside `tags/` under the vocabulary's
  own persistent IRI
* `https://huggingface.co/`, which fits open-weight models only, and whose ids hold a `/` that
  the `reviewer_id` pattern refuses
* a Wikidata item per model, which few model versions have
* `urn:`, which no tool can look up and which says nothing about who mints the name

Chosen: `model:` expands to `https://w3id.org/r9lab/vocabulary/models/`. The vocabulary mints the
local name, so it covers open-weight and API models alike, and a model page can be published
there later without changing a log. Until then the IRIs, like the concept IRIs, do not resolve.
The local name names one model version, such as a dated snapshot, never an alias that moves to a
newer model, so a verdict stays tied to the model that gave it.
