# Developing r9lab-vocabulary

How to set up the project, run its checks and look after it. [The README](README.md) is for the people who use it.

## Set up

You need [uv](https://docs.astral.sh/uv/) 0.13.9 or later and [just](https://just.systems).

```sh
uv sync
uv tool install prek==0.5.7   # once per machine, the version CI uses
prek install     # git hooks
```

## Check

```sh
just check       # lint, types and tests for every stack here
just fmt         # apply each stack's fixes and formatting
just hooks       # run commit hooks on all files (some hooks rewrite files)
just pipeline    # fetch, build and validate every source in sources.toml
just data-release   # write the folder to publish: redistributable data, datapackage.json, SHA256SUMS
```

`just` lists every local task. CI workflows in [.github/workflows/](.github/workflows/) run additional checks beyond `just check`.

`just check` skips the tests that read the pipeline output when it is missing, and ends with
`curate check`, which fails on a broken review-log rule or an out-of-date tag file. `just test-full`
runs the pipeline first and then every test, as CI does.

The version in `pyproject.toml` goes into the version IRIs and both SSSOM files: after changing
it, run `just curate` to rewrite the tag file's header.

`tests/test_golden.py` pins the Turtle a small fixture in `tests/fixtures/golden/` builds to. After
a deliberate change to the output, rewrite it with `UPDATE_GOLDEN=1 uv run pytest tests/test_golden.py`
and read the diff.

## Pipeline

[`sources.toml`](sources.toml) declares every input: its URL, its reuse
terms, and whether the pipeline reads it yet (`status`). `just fetch` downloads each
implemented source to `data/raw/` with a fetch record. `just build` writes
`data/processed/<id>.parquet` with zstd compression and an explicit string schema.
The project-wide `output_format` in `sources.toml` selects Parquet; set it to `"csv"` for CSV.
`just validate` checks the published output against the fetch
records. Neither directory goes into git. `just data-release` writes `release/` for publishing and `just data-release-check` checks it. [ATTRIBUTION.md](ATTRIBUTION.md) lists what
this repository reuses, and on what terms.

## Maintainer tasks

Run `just repo-settings` once after pushing to protect `main` and `v*` tags.

Run `just release X.Y.Z` to cut a release. [Publishing](https://github.com/simonvanlierde/project-templates/blob/main/docs/setup.md#publishing) has the steps and the one-time setup.

### Pipeline upkeep

Commit `data/fetches.jsonl` after a fetch that changes it: it holds checksums, not
data, and is the history of every version of each source. Once a week, CI fetches again
and comments on a "Source data revised upstream" issue when a source changed, so keep
Issues turned on for this repository.
A source with a `sha256` pin in `sources.toml` (every implemented one here) never reaches that
issue: new bytes fail `just fetch` on every run, pull requests included, and the weekly run opens
or comments on a "Weekly pipeline run failed" issue instead. Pin the new hash once you have
checked the revision.
