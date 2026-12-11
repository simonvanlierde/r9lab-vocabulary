"""The alias-layer contract (decision 0011): schemas and the shared fixture agree."""

import copy
import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml
from jsonschema import Draft202012Validator

if TYPE_CHECKING:
    from collections.abc import Callable

    from jsonschema.protocols import Validator

ROOT = Path(__file__).parent.parent
FIXTURE = Path(__file__).parent / "fixtures" / "alias-contract"
ALIAS_FILES = sorted((FIXTURE / "aliases").glob("*/*.yaml"))


def validator(name: str) -> Validator:
    schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


ALIAS = validator("alias-file.schema.json")
DECISION = validator("alias-decision.schema.json")


def load_alias_file(path: Path) -> dict:
    # Round trip through JSON so YAML dates become the ISO strings the schema expects.
    return json.loads(json.dumps(yaml.safe_load(path.read_text(encoding="utf-8")), default=str))


PREDICATE = {"alt": "skos:altLabel", "hidden": "skos:hiddenLabel", "pref": "skos:prefLabel"}
LAYER_LICENSE = {"curated": "CC0-1.0", "wikidata": "CC0-1.0", "kaikki": "CC-BY-SA-4.0"}


def decisions() -> list[dict]:
    rows = []
    for path in sorted((FIXTURE / "aliases").glob("*/decisions/*.jsonl")):
        lines = path.read_text(encoding="utf-8").splitlines()
        rows += [json.loads(line) | {"_log": path, "_line": n} for n, line in enumerate(lines, 1)]
    return rows


def without_location(row: dict) -> dict:
    return {key: value for key, value in row.items() if not key.startswith("_")}


@pytest.mark.parametrize("path", ALIAS_FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_alias_file_matches_schema(path: Path) -> None:
    data = load_alias_file(path)
    assert list(ALIAS.iter_errors(data)) == []
    assert data["layer"] == path.parent.name
    assert {row["lang"] for row in data["aliases"]} == {path.stem}


def test_decision_log_matches_schema() -> None:
    rows = decisions()
    for row in rows:
        assert list(DECISION.iter_errors(without_location(row))) == [], row["record_id"]
    assert len({row["record_id"] for row in rows}) == len(rows)


def test_decision_log_sits_in_its_layer_and_names_its_line() -> None:
    for row in decisions():
        layer = row["_log"].parent.parent.name
        assert row["record_id"] == f"{layer}/{row['_log'].stem}/{row['_line']}"
        assert row["source_license"] == LAYER_LICENSE[layer]


def test_fixture_covers_the_contract() -> None:
    rows = decisions()
    assert {row["label_language"] for row in rows} >= {"en", "nl", "fr"}
    assert {row["reviewer_agreement"] for row in rows} == {1, -1, 0}
    # A non-English prefLabel, accepted and rejected (the amendment to decision 0011).
    assert {r["reviewer_agreement"] for r in rows if r["predicate_id"] == "skos:prefLabel"} == {1, -1}
    kinds = {(a["kind"], a["lang"]) for p in ALIAS_FILES for a in load_alias_file(p)["aliases"]}
    assert ("pref", "nl") in kinds
    assert any(load_alias_file(p)["license"] == "CC-BY-SA-4.0" for p in ALIAS_FILES)


def test_accepted_aliases_trace_to_an_accept_with_their_licence() -> None:
    log = {row["record_id"]: row for row in decisions()}
    for path in ALIAS_FILES:
        data = load_alias_file(path)
        for alias in data["aliases"]:
            if alias["status"] != "accepted":
                continue
            entry = log[alias["record_id"]]
            assert entry["reviewer_agreement"] == 1
            assert entry["reviewer_id"] == alias["reviewer"]
            assert (entry["subject_id"], entry["object_label"], entry["label_language"]) == (
                alias["concept"],
                alias["label"],
                alias["lang"],
            )
            assert entry["predicate_id"] == PREDICATE[alias["kind"]]
            assert entry["source_id"] == alias["source"]["id"]
            assert entry["source_license"] == alias["source"]["license"] == data["license"]


def _kaikki_row_in_cc0_layer(data: dict) -> None:
    data["aliases"][0]["source"]["license"] = "CC-BY-SA-4.0"


def _cc0_file_relabelled(data: dict) -> None:
    data["license"] = "CC-BY-SA-4.0"


def _accepted_without_reviewer(data: dict) -> None:
    del data["aliases"][0]["reviewer"]


def _language_tag_not_canonical(data: dict) -> None:
    data["aliases"][0]["lang"] = "nl-nl"


def _reviewer_neither_person_nor_model(data: dict) -> None:
    data["aliases"][0]["reviewer"] = "wd:Q267298"


def test_alias_schema_takes_a_cc0_pref() -> None:
    data = load_alias_file(FIXTURE / "aliases" / "wikidata" / "nl.yaml")
    data["aliases"][0]["kind"] = "pref"
    assert list(ALIAS.iter_errors(data)) == []


def test_alias_schema_refuses_a_kaikki_pref() -> None:
    data = load_alias_file(FIXTURE / "aliases" / "kaikki" / "fr.yaml")
    assert list(ALIAS.iter_errors(data)) == []
    data["aliases"][0]["kind"] = "pref"
    assert list(ALIAS.iter_errors(data))


def test_decision_schema_takes_a_cc0_pref_and_refuses_a_kaikki_one() -> None:
    cc0 = next(r for r in decisions() if r["source_license"] == "CC0-1.0")
    kaikki = next(r for r in decisions() if r["source_license"] == "CC-BY-SA-4.0")
    pref = {"predicate_id": "skos:prefLabel"}
    assert list(DECISION.iter_errors(without_location(cc0) | pref)) == []
    assert list(DECISION.iter_errors(without_location(kaikki) | pref))


@pytest.mark.parametrize(
    "break_it",
    [
        _kaikki_row_in_cc0_layer,
        _cc0_file_relabelled,
        _accepted_without_reviewer,
        _language_tag_not_canonical,
        _reviewer_neither_person_nor_model,
    ],
)
def test_alias_schema_rejects(break_it: Callable[[dict], None]) -> None:
    data = load_alias_file(FIXTURE / "aliases" / "wikidata" / "nl.yaml")
    break_it(data)
    assert list(ALIAS.iter_errors(data))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("reviewer_agreement", None),
        ("reviewer_agreement", 2),
        ("predicate_modifier", "Not"),
        ("author_id", "wd:Q267298"),
        ("mapping_provider", None),
        ("mapping_provider", "kaikki"),
        ("reviewer_id", "example-reviewer"),
        ("record_id", "alias-contract-5"),
        ("predicate_id", "skos:prefLabel"),
        ("mapping_justification", "semapv:ManualCuration"),
        ("label_language", "FR"),
    ],
)
def test_decision_schema_rejects(field: str, value: str | int | None) -> None:
    row = without_location(copy.deepcopy(next(r for r in decisions() if r["reviewer_agreement"] == -1)))
    if value is None:
        del row[field]
    else:
        row[field] = value
    assert list(DECISION.iter_errors(row))
