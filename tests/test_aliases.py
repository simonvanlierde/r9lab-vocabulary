"""Alias side files built into SKOS, and the label rules over the built graph (decision 0011)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import rdflib
import yaml
from conftest import ROOT, Schemes, one
from rdflib import DCTERMS, SKOS, Literal, URIRef

from r9lab_vocabulary import aliases, export, pipeline, reconcile

if TYPE_CHECKING:
    from collections.abc import Callable

ORCID = "orcid:0000-0002-1825-0097"
LICENSE = {"curated": "CC0-1.0", "wikidata": "CC0-1.0", "kaikki": "CC-BY-SA-4.0"}
TEXT = "definition: d, example: e, note: n"
CONCEPTS = f"t01: {{label: battery, {TEXT}}}\n  t02: {{label: charger, {TEXT}}}"


def row(concept: str, label: str, *, kind: str = "alt", lang: str = "en", status: str = "accepted") -> dict[str, Any]:
    """One side-file row, as the schema has it."""
    r = {"concept": concept, "label": label, "kind": kind, "lang": lang, "status": status, "date": "2026-12-10"}
    r["source"] = {"id": "https://example.org/entry", "license": "CC0-1.0"}
    if status == "accepted":
        r |= {"reviewer": ORCID, "record_id": "curated/2026-12-10-test/1"}
    return r


def side_file(root: Path, layer: str, lang: str, rows: list[dict[str, Any]]) -> None:
    """Write `rows` to `root/<layer>/<lang>.yaml`, each row's source licence that of the layer."""
    for r in rows:
        r["source"]["license"] = LICENSE[layer]
    (root / layer).mkdir(parents=True, exist_ok=True)
    doc = {"layer": layer, "license": LICENSE[layer], "aliases": rows}
    (root / layer / f"{lang}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def test_rdf_builds_accepted_cc0_aliases_and_keeps_kaikki_apart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stub_sources: Callable[..., None]
):
    stub_sources(concepts=CONCEPTS)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767225600")
    shutil.copy(ROOT / "CITATION.cff", tmp_path)
    shutil.copytree(ROOT / "shapes", tmp_path / "shapes")
    side = tmp_path / "vocabulary" / "aliases"
    side_file(
        side,
        "wikidata",
        "nl",
        [
            row("t:t01", "accu", lang="nl"),
            row("t:t01", "batterij", lang="nl", status="proposed"),
            row("t:t02", "lader", kind="pref", lang="nl"),
        ],
    )
    side_file(side, "curated", "en", [row("t:t01", "batt", kind="hidden")])
    side_file(side, "kaikki", "fr", [row("t:t01", "accumulateur", lang="fr"), row("t:t02", "adaptateur", lang="fr")])
    side_file(side, "curated", "fr", [row("t:t02", "adaptateur", lang="fr")])
    out = tmp_path / "dist"
    assert pipeline.main(["rdf", "--out", str(out)]) == 0

    g = rdflib.Graph().parse(out / "r9lab-vocabulary.ttl")
    t01, t02 = URIRef(export.BASE + "t/t01"), URIRef(export.BASE + "t/t02")
    assert set(g.objects(t01, SKOS.altLabel)) == {Literal("accu", lang="nl")}  # the proposed row is not built
    assert set(g.objects(t01, SKOS.hiddenLabel)) == {Literal("batt", lang="en")}
    assert set(g.objects(t02, SKOS.altLabel)) == {Literal("adaptateur", lang="fr")}  # through the CC0 row
    assert not [o for o in g.objects() if str(o) == "accumulateur"]
    assert set(g.objects(t02, SKOS.prefLabel)) == {Literal("charger", lang="en"), Literal("lader", lang="nl")}

    text = (out / export.SHARE_ALIKE_FILE).read_text(encoding="utf-8")
    assert text.startswith(export.SHARE_ALIKE_HEADER)
    shared = rdflib.Graph().parse(data=text, format="turtle")
    assert set(shared.subject_objects(SKOS.altLabel)) == {(t01, Literal("accumulateur", lang="fr"))}
    assert shared.value(URIRef(export.BASE + export.SHARE_ALIKE_FILE), DCTERMS.license) == export.CC_BY_SA

    # The CC0 label tables show the CC0 alt labels only: no hidden label, no kaikki word.
    doc = json.loads((out / "labels.json").read_text(encoding="utf-8"))
    assert [c["aliases"] for c in doc["schemes"][0]["concepts"]] == [{"nl": ["accu"]}, {"fr": ["adaptateur"]}]
    assert [c["labels"] for c in doc["schemes"][0]["concepts"]] == [{}, {"nl": "lader"}]
    md = (out / "labels.md").read_text(encoding="utf-8")
    assert "accu (nl) |" in md
    assert "| charger; lader (nl) |" in md
    assert "accumulateur" not in md
    assert "batt (en)" not in md

    # With no kaikki row left, the file from the last build goes too.
    (side / "kaikki" / "fr.yaml").unlink()
    assert pipeline.main(["rdf", "--out", str(out)]) == 0
    assert not (out / export.SHARE_ALIKE_FILE).exists()


def _kaikki_word_in_a_cc0_layer(root: Path) -> None:
    side_file(root, "kaikki", "fr", [row("t:t01", "accumulateur", lang="fr")])
    (root / "kaikki").rename(root / "wikidata")


def _lang_not_the_file_name(root: Path) -> None:
    side_file(root, "curated", "nl", [row("t:t01", "accu", lang="fr")])


def _unknown_concept(root: Path) -> None:
    side_file(root, "curated", "en", [row("t:t99", "accu")])


def _accepted_without_reviewer(root: Path) -> None:
    r = row("t:t01", "accu")
    del r["reviewer"]
    side_file(root, "curated", "en", [r])


def _kaikki_pref(root: Path) -> None:
    side_file(root, "kaikki", "fr", [row("t:t01", "accumulateur", kind="pref", lang="fr")])


def _pref_in_the_scheme_language(root: Path) -> None:
    side_file(root, "curated", "en", [row("t:t01", "battery", kind="pref")])


def _pref_in_a_regional_scheme_language(root: Path) -> None:
    side_file(root, "curated", "en-GB", [row("t:t01", "accumulator", kind="pref", lang="en-GB")])


def _yml_suffix(root: Path) -> None:
    side_file(root, "curated", "en", [row("t:t01", "accu")])
    (root / "curated" / "en.yaml").rename(root / "curated" / "en.yml")


def _nested_file(root: Path) -> None:
    side_file(root, "curated", "en", [row("t:t01", "accu")])
    (root / "curated" / "nl").mkdir()
    (root / "curated" / "en.yaml").rename(root / "curated" / "nl" / "en.yaml")


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (_kaikki_pref, "aliases/0/kind: 'pref' should not be valid"),
        (_pref_in_the_scheme_language, "aliases/0: t:t01: pref in en, which the scheme YAML labels"),
        (_pref_in_a_regional_scheme_language, "aliases/0: t:t01: pref in en-GB, which the scheme YAML labels"),
        (_yml_suffix, "en.yml: not a <layer>/<lang>.yaml side file"),
        (_nested_file, "nl/en.yaml: not a <layer>/<lang>.yaml side file"),
        (_kaikki_word_in_a_cc0_layer, "layer 'kaikki' is not its folder's"),
        (_lang_not_the_file_name, "lang 'fr' is not the file's"),
        (_unknown_concept, "aliases/0: t:t99: no such concept"),
        (_accepted_without_reviewer, "'reviewer' is a required property"),
    ],
)
def test_rdf_rejects_a_bad_side_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    stub_sources: Callable[..., None],
    make: Callable[[Path], None],
    message: str,
):
    stub_sources(concepts=CONCEPTS)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767225600")
    make(tmp_path / "vocabulary" / "aliases")
    assert pipeline.main(["rdf", "--out", str(tmp_path / "dist")]) == 1
    assert message in capsys.readouterr().err
    assert not (tmp_path / "dist" / "r9lab-vocabulary.ttl").exists()


def test_the_shared_fixture_builds_on_the_real_vocabulary(schemes: Schemes):
    rows, errors = aliases.load(ROOT / "tests" / "fixtures" / "alias-contract" / "aliases", schemes)
    assert errors == []
    about = export.About("test")
    g, shared = export.to_graph(schemes, about, rows), export.share_alike_graph(schemes, about, rows)
    assert aliases.check_labels(g + shared) == []
    cc0 = {str(o) for o in g.objects(None, SKOS.altLabel)}
    assert {"Cu", "accu", "accumulateur lithium-ion"} <= cc0
    assert "accumulateur" not in cc0
    assert {str(o) for o in shared.objects(None, SKOS.altLabel)} == {"accumulateur"}


def test_the_real_vocabulary_keeps_the_label_rules(schemes: Schemes):
    assert aliases.check_labels(export.to_graph(schemes, export.About("test"))) == []


TWO = {"t01": {"label": "battery"}, "t02": {"label": "charger"}}


def _graph(rows: list[dict[str, Any]], concepts: dict | None = None) -> rdflib.Graph:
    schemes = one(concepts or TWO)
    layered = [r | {"layer": r.pop("layer", "curated")} for r in rows]
    about = export.About("test")
    return export.to_graph(schemes, about, layered) + export.share_alike_graph(schemes, about, layered)


def _two_preflabels() -> rdflib.Graph:
    g = _graph([])
    g.add((URIRef(export.BASE + "t/t01"), SKOS.prefLabel, Literal("accumulator", lang="en")))
    return g


@pytest.mark.parametrize(
    ("graph", "message"),
    [
        (_two_preflabels, "t/t01: 2 prefLabels in en"),
        (
            lambda: _graph(
                [
                    row("t:t01", "accu", kind="pref", lang="nl") | {"layer": "wikidata"},
                    row("t:t01", "batterij", kind="pref", lang="nl"),
                ]
            ),
            "t/t01: 2 prefLabels in nl",
        ),
        (
            lambda: _graph(
                [
                    row("t:t01", "accu", kind="pref"),
                ]
            ),
            "t/t01: 2 prefLabels in en",
        ),
        (
            lambda: _graph([row("t:t01", "accu", kind="pref", lang="nl"), row("t:t01", "Accu", lang="nl")]),
            "t/t01: alias 'Accu'@nl is its prefLabel",
        ),
        (
            lambda: _graph([row("t:t01", "lader", kind="pref", lang="nl"), row("t:t02", "lader", lang="nl")]),
            "t/t02: label 'lader'@nl is also t/t01's",
        ),
        (lambda: _graph([row("t:t01", "Battery!")]), "t/t01: alias 'Battery!'@en is its prefLabel"),
        (
            lambda: _graph([row("t:t01", "pile", kind="pref", lang="fr"), row("t:t01", "pilé", lang="fr")]),
            "t/t01: alias 'pilé'@fr is its prefLabel",
        ),
        (
            lambda: _graph([row("t:t01", "accu"), row("t:t01", "accu", kind="hidden")]),
            "t/t01: 'accu'@en is both altLabel and hiddenLabel",
        ),
        (lambda: _graph([row("t:t02", "BATTERY")]), "t/t02: label 'battery'@en is also t/t01's"),
        (lambda: _graph([row("t:t01", "lader"), row("t:t02", "Lader")]), "t/t02: label 'lader'@en is also t/t01's"),
        (
            lambda: _graph([row("t:t01", "accu", lang="nl") | {"layer": "kaikki"}, row("t:t02", "accu", lang="nl")]),
            "t/t02: label 'accu'@nl is also t/t01's",
        ),
    ],
    ids=[
        "two-preflabels",
        "two-cc0-prefs",
        "pref-over-scheme-label",
        "alias-is-side-pref",
        "clash-with-side-pref",
        "alias-is-preflabel",
        "alias-is-preflabel-but-accents",
        "alt-and-hidden",
        "clash-with-preflabel",
        "alias-clash",
        "kaikki-clash",
    ],
)
def test_label_rules_catch_each_break(graph: Callable[[], rdflib.Graph], message: str):
    assert message in aliases.check_labels(graph())


@pytest.mark.parametrize(
    "rows",
    [
        [row("t:t01", "lader", lang="nl"), row("t:t02", "lader")],  # one word, two languages
        [row("t:t01", "Battery", lang="nl")],  # a prefLabel only in its own language
        # One pref in two CC0 layers is one triple, and a pref beside other-language ones.
        [
            row("t:t01", "accu", kind="pref", lang="nl") | {"layer": "wikidata"},
            row("t:t01", "accu", kind="pref", lang="nl"),
        ],
        [row("t:t01", "accu", kind="pref", lang="nl"), row("t:t01", "batterie", kind="pref", lang="fr")],
    ],
)
def test_label_rules_allow_what_skos_allows(rows: list[dict[str, Any]]):
    assert aliases.check_labels(_graph(rows)) == []


def test_a_deprecated_concept_may_keep_its_replacements_label():
    concepts = {**TWO, "t03": {"label": "battery", "deprecated": True, "replaced_by": ["t01"]}}
    assert aliases.check_labels(_graph([], concepts)) == []


def test_load_reads_nothing_from_a_missing_folder(tmp_path: Path, schemes: Schemes):
    assert aliases.load(tmp_path / "aliases", schemes) == ([], [])
    assert json.loads(aliases.SCHEMA.read_text(encoding="utf-8"))["title"] == "Alias side file"


def test_reconcile_finds_an_accepted_alias_of_the_vocabulary_it_builds(stub_sources: Callable[..., None]):
    stub_sources(concepts=CONCEPTS)
    rows = [
        row("t:t01", "accu", kind="hidden", lang="nl"),
        row("t:t02", "lader", kind="hidden", lang="nl", status="proposed"),
    ]
    side_file(Path("vocabulary", "aliases"), "wikidata", "nl", rows)
    index = reconcile.load(None, None)
    assert [c["id"] for c in reconcile.candidates(index, {"query": "accu"})] == [export.BASE + "t/t01"]
    assert reconcile.candidates(index, {"query": "lader"}) == []


def test_rdf_reports_every_side_file_and_label_error_at_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    stub_sources: Callable[..., None],
):
    stub_sources(concepts=CONCEPTS)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767225600")
    side = tmp_path / "vocabulary" / "aliases"
    side_file(side, "curated", "en", [row("t:t01", "batt"), row("t:t99", "accu")])
    unreviewed = row("t:t01", "accu", lang="nl")
    del unreviewed["reviewer"]
    nl = [row("t:t02", "lader", kind="pref", lang="nl"), row("t:t02", "Lader", lang="nl"), unreviewed]
    side_file(side, "wikidata", "nl", nl)
    (side / "wikidata" / "fr.yaml").write_text("layer: [wikidata\n", encoding="utf-8")
    assert pipeline.main(["rdf", "--out", str(tmp_path / "dist")]) == 1
    err = capsys.readouterr().err.splitlines()
    side = Path("vocabulary", "aliases")  # the build runs from the repository root
    assert f"error: {side / 'curated' / 'en.yaml'}: aliases/1: t:t99: no such concept" in err
    assert f"error: {side / 'wikidata' / 'nl.yaml'}: aliases/1: t/t02: alias 'Lader'@nl is its prefLabel" in err
    assert f"error: {side / 'wikidata' / 'nl.yaml'}: aliases/2: 'reviewer' is a required property" in err
    assert any(line.startswith(f"error: {side / 'wikidata' / 'fr.yaml'}: not YAML:") for line in err)
    assert err[-1] == "error: 4 problems in the vocabulary; nothing written"
    assert not (tmp_path / "dist" / "r9lab-vocabulary.ttl").exists()
