# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-11

The first release. The schemes are experimental: concept ids are stable from here on, but labels,
mappings and the product types may still change.

The mappings are not validated. Software proposed them and the maintainer merged them. CPC 2.1
and PMDco ids are checked against pinned copies of their sources, UNU-KEY and WEEE codes against
fixed code lists, and CPV codes for their shape only. `just wikidata` checks the Wikidata items
live; the build does not run it. No mapping has been checked against item records or by a second
person. None of the 416 crosswalk rows has a verdict of its own. Of the 100 rows in
`mappings/r9lab-tags.sssom.tsv`, 32 carry one rater's agreement in `reviewer_id`; the other 68
are proposals, 3 of them with only an "unsure" verdict.

### Added

- Four SKOS concept schemes: 59 material classes under Ashby's six families, 59 component classes, 37 product types, and the eleven coarse material classes of a pilot study as a collection. A concept that goes away is deprecated with `replaced_by`, never deleted. Misspellings that records use are hidden labels (`skos:hiddenLabel`), found by search but never shown. See [What is in it](README.md#what-is-in-it).
- Typed crosswalks, 416 in all, from each concept to CPC 2.1, PMDco v3.1.2, Wikidata and EU CPV codes, and from product types to WEEE Directive categories and UNU-KEY v1 and v2 codes ([ADR 0007](docs/decisions/0007-outside-codes-without-iris.md)). A product type that one UNU-KEY or WEEE category cannot cover, such as the luminaire, has no link to it. Materials and components also carry patterns for BAFU activity names, checked against BAFU:2025 v2 and BAFU:2026 v1.
- Every concept has a definition with its source, examples and a scope note. The README lists the [sorting rules](README.md#sort-a-part) the notes follow.
- Each GitHub release carries the SKOS graph as Turtle and JSON-LD, every crosswalk as SSSOM, the vocabulary's SHACL shapes, the tag mappings, and `labels.json` and `labels.md`, each concept's text and pilot keys for model prompts. See [Usage](README.md#usage).
- Each scheme and the vocabulary as a whole say who made them, when, and which release they are, with a version IRI such as `https://w3id.org/r9lab/vocabulary/0.1.0/materials/` ([ADR 0004](docs/decisions/0004-versioned-iris-and-scheme-dates.md)). Each concept names the scheme that defines it (`rdfs:isDefinedBy`).
- `mappings/r9lab-tags.sssom.tsv` maps the R9lab material and keyword tags, typos included, to concepts. A tag's id carries the field it was typed in, so "pc" as a material and as a product keyword can map apart ([ADR 0008](docs/decisions/0008-tag-ids-carry-their-field.md)). `just curate` builds it from a [review log](docs/decisions/0005-mapping-review-log.md) of proposals and raters' verdicts. Machine proposals carry the SEMAPV justification `semapv:AgentBasedMatching`, and both SSSOM files pass `sssom validate` with sssom-py 0.4.23.
- `just review` serves a page for rating the tag mappings one blind card at a time, following the [review protocol](docs/review-protocol.md). Each rater signs in with their own link. `just review-stack` runs the page in Docker.
- `just rdf` and `just check` refuse a broken vocabulary before anything is written: an unknown link, a cycle, a duplicate label or notation, a code missing from the pinned source files, a mapping to a deprecated concept, or a concept without its texts.
- `just reconcile` lets OpenRefine and scripts look up free-text names in a vocabulary release through the Reconciliation Service API 0.2. Search by label, mapped tag or concept IRI. The [reconciliation guide](docs/reconcile.md) explains the scores, auto-matching and agreement with two reference mappings.
- `just pyst-round-trip` loads the built graph into a throwaway [PyST](https://github.com/cauldron/py-semantic-taxonomy) in Docker and fails on any scheme or concept statement that does not come back.
- `just names` prints what each BAFU pattern matches, `just wikidata` lists each Wikidata link beside the item's current label, and `just diff <tag>` lists what changed since a release and fails when a concept id was deleted.
- Draft crosswalks to the Open Repair Data Standard and the CIRPASS-2 product passport, with [UNU-KEY and BAFU source checks](docs/crosswalks/source-checks.md). They are proposals for review and are not part of the release files. `just crosswalk-check` validates them.
- Run `just pyst-replay` to check staging, activation and rollback against two disposable PyST snapshots.

### Fixed

- Map a Wikidata item that covers more than the product type as broader, not close: laptop charger, coffee grinder, clothes iron and audio and video equipment.
- Re-rule five reviewed tag mappings: "aluminium" and "palstic" map exactly, "cloth" maps as a kind of textile, and the material tag "electrical components" and its misspelling map close to electronic component. The review log keeps the earlier verdicts.

[Unreleased]: https://github.com/simonvanlierde/r9lab-vocabulary/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/simonvanlierde/r9lab-vocabulary/releases/tag/v0.1.0
