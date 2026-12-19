# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Alias rows may be `kind: pref`, a preferred label in a language other than English, built as a language-tagged `skos:prefLabel` and listed under `labels` in `labels.json` ([ADR 0011](docs/decisions/0011-alias-layers.md), amended). At most one per concept and language; none in English, which the scheme YAML labels; none in the CC BY-SA `kaikki` layer.
- `just rdf` builds accepted aliases from `vocabulary/aliases/` into the SKOS graph as language-tagged `skos:altLabel` and `skos:hiddenLabel`, and the CC BY-SA `kaikki` layer into a separate `r9lab-vocabulary-kaikki.ttl` release file. `labels.json` and `labels.md` list the CC0 `alt` aliases. The build checks each alias file against its schema and fails on two preferred labels in one language, an alias equal to its concept's preferred label, a label both alternative and hidden, and one normalised label on two concepts of a scheme, and refuses a file there that is not a side file or decision log. It lists every side-file and label error in one run, each with its file, row and concept, then a count, and writes nothing. `just reconcile` without `--graph` indexes the accepted aliases too.
- A proposed format for multilingual aliases ([ADR 0011](docs/decisions/0011-alias-layers.md)): per-language side files split by licence, and a decision log that keeps rejected candidates, with JSON Schemas in `schemas/` and a shared test fixture.
- `just reconcile` lets OpenRefine and scripts look up free-text names in a vocabulary release through the Reconciliation Service API 0.2. Search by label, mapped tag or concept IRI. The [reconciliation guide](docs/reconcile.md) explains the scores, auto-matching and agreement with two reference mappings.
- Validate the ORDS and CIRPASS-2 review tables with `just crosswalk-check`. The DPP proposal includes a SHACL-checked exchange example.
- Run `just pyst-replay` to check candidate staging, activation and rollback against two disposable local PyST snapshots.
- Four product types that community repair records name often and no type covered: vacuum cleaner, coffee maker, desktop computer and printer. Each links to Wikidata and to its proposed ORDS category; UNU-KEY, CPC and WEEE links follow after a source check.
- Proposed ORDS links for desk phones and remote controls, waiting for the blind review like the other ORDS proposals.
- The proposed ORDS 34 link covers the household models within the vacuum cleaner type. Assigning that category needs evidence about the model.
- Review drafts for the ORDS and CIRPASS-2 crosswalks, PyST tag publication and the vocabulary toolkit, with [UNU-KEY and BAFU source checks](docs/crosswalks/source-checks.md).
- Four SKOS concept schemes: 59 material classes under Ashby's six families, 59 component classes, 37 product types, and the eleven coarse material classes of a pilot study as a collection. Concept ids are stable: a concept that goes away is deprecated with `replaced_by`, never deleted. Misspellings that records use are hidden labels (`skos:hiddenLabel`), found by search but never shown. See [What is in it](README.md#what-is-in-it).
- Typed crosswalks from each concept to CPC 2.1, PMDco v3.1.2, Wikidata and EU CPV codes, and from product types to WEEE Directive categories and applicable UNU-KEY v1 and v2 codes ([ADR 0007](docs/decisions/0007-outside-codes-without-iris.md)). Materials and components also carry patterns for BAFU activity names, checked against BAFU:2025 v2 and BAFU:2026 v1.
- Every concept in use has a definition with its source, examples and a scope note; the README lists the [sorting rules](README.md#sort-a-part) the notes follow.
- Each GitHub release carries the SKOS graph as Turtle and JSON-LD, every mapping as SSSOM, the vocabulary's SHACL shapes, and `labels.json` and `labels.md`, each concept's text and pilot keys for model prompts. See [Usage](README.md#usage).
- Each scheme and the vocabulary as a whole carry who made them, when, and which release they are, with a version IRI such as `https://w3id.org/r9lab/vocabulary/0.1.0/materials/` ([ADR 0004](docs/decisions/0004-versioned-iris-and-scheme-dates.md)).
- Each concept and collection names the scheme that defines it (`rdfs:isDefinedBy`), creators are typed `schema:Person` with their names, and sources are also given as schema.org citations. The SHACL shapes check that a collection is never also a concept or a scheme. The citation metadata describes the tag mapping and its review log.
- `mappings/r9lab-tags.sssom.tsv` maps the R9lab material and keyword tags, typos included, to concepts. A tag's id carries the field it was typed in, so "pc" as a material and as a product keyword can map apart ([ADR 0008](docs/decisions/0008-tag-ids-carry-their-field.md)). It is built from a [review log](docs/decisions/0005-mapping-review-log.md) of machine proposals and raters' verdicts, by `just curate`.
- `just review` serves a page for rating the tag mappings one blind card at a time, following the [review protocol](docs/review-protocol.md). Each rater signs in with their own link, and `just review-stack` runs the page in Docker for a proxy of your choice to serve.
- `just rdf` and `just check` refuse a broken vocabulary before anything is written: an unknown link, a cycle, a duplicate label or notation, a code missing from the pinned source files, a mapping to a deprecated concept, or a concept in use without its texts.
- `just pyst-round-trip` loads the built graph into a throwaway [PyST](https://github.com/cauldron/py-semantic-taxonomy) in Docker and fails on any scheme or concept statement that does not come back.
- `just names` prints what each BAFU pattern matches, `just wikidata` lists each Wikidata link beside the item's current label, and `just diff <tag>` lists what changed since a release and fails when a concept id was deleted.

### Changed

- Reconciliation and the alias label checks fold accents on Latin letters (`föhn` finds `fohn`; other scripts keep their marks) and read katakana as hiragana, as the answer matchers of the drawing game and the deck checker do; Japanese voicing marks still tell two words apart. An alias that differs from its preferred label only in accents or kana now fails the build. Plurals are not folded: on the reconcile benchmark, folding them left top-1 on the tags unchanged, made three French aliases equal their preferred label and added a false auto-match ([docs/reconcile.md](docs/reconcile.md)).

### Fixed

- `just reconcile` matched only one preferred label and the hidden labels, so the alternative labels and non-English preferred labels built from the alias side files found nothing, and a concept with a non-English preferred label could take it as its `name`. Every preferred, alternative and hidden label now finds its concept; an alternative label scores 95, and `name` is the English preferred label.
- Map a Wikidata item that covers more than the product type as broader, not close: laptop charger, coffee grinder, clothes iron and audio and video equipment.
- Leave UNU-KEY links out where one key cannot cover the product type. This affects the radio in v2 and the luminaire in both editions.
- Omit the WEEE category for luminaires because the category depends on the item's dimensions.
- Mark docking stations as a close ORDS match for PC accessories and reject competing exact matches. The ORDS checker accepts root products without a parent.
- Preserve multiline notes when reading SSSOM tables. Crosswalk checkers report output failures as I/O errors.
- Run draft crosswalk checks through `just check` and `just crosswalk-check`. RDF builds use the release vocabulary inputs.
- Review positive ORDS and CIRPASS-2 proposals on the blind review page. Each crosswalk keeps its own verdict log.
- Check the full PyST snapshot and verify field-qualified lookup again before activating it.
- Correct the graphics-card CPC link and leave item-dependent WEEE and router reporting codes unassigned.
- Re-rule five reviewed tag mappings: "aluminium" and "palstic" map exactly, "cloth" maps as a kind of textile, and the material tag "electrical components" and its misspelling map close to electronic component. The review log keeps the earlier verdicts.

[Unreleased]: https://github.com/simonvanlierde/r9lab-vocabulary/commits/HEAD
