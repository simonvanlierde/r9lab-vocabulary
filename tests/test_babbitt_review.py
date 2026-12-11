from typing import TYPE_CHECKING

import babbitt_review
import pytest
import reconcile_accuracy
from conftest import ROOT

from r9lab_vocabulary import reconcile

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture(scope="module")
def index() -> reconcile.Index:
    return reconcile.load(None, ROOT / "mappings" / "r9lab-tags.sssom.tsv")


def test_wilson_interval_matches_a_published_value() -> None:
    low, high = babbitt_review.wilson(14, 39)
    assert (round(low, 2), round(high, 2)) == (0.23, 0.52)
    assert babbitt_review.wilson(0, 20)[1] == pytest.approx(0.161, abs=5e-4)  # rule of three is about 0.15


def test_the_committed_sheet_offers_every_draft_without_marking_it() -> None:
    rows = babbitt_review.read_sheet(babbitt_review.SHEET)
    drafts = {name: concept for _, name, concept in babbitt_review.drafted()}
    assert [r["name"] for r in rows] == list(drafts)
    for r in rows:
        offered = list(r["options"].values())
        assert len(offered) == babbitt_review.OPTIONS == len(set(offered))
        assert not drafts[r["name"]] or drafts[r["name"]] in offered
        assert (r["pick"], r["other"], r["none_fits"]) == ("", "", "")
    assert "draft" not in babbitt_review.SHEET.read_text().casefold().split("# rows", 1)[1]


type Answer = Callable[[dict, str], tuple[str, str, str]]


def fill(tmp_path: Path, answer: Answer) -> Path:
    """A copy of the committed sheet with `answer(row, draft)` -> (pick, other, none_fits) filled in."""
    drafts = {name: concept for _, name, concept in babbitt_review.drafted()}
    lines = []
    for line in babbitt_review.SHEET.read_text().splitlines():
        cells = line.split("\t")
        if line.startswith("#") or cells[0] == "field":
            lines.append(line)
            continue
        letters = dict(zip(babbitt_review.LETTERS, cells[2:8], strict=True))
        row = {"name": cells[1], "options": {k: v.rsplit("(", 1)[1].rstrip(")") for k, v in letters.items()}}
        cells[8:11] = answer(row, drafts[cells[1]])
        lines.append("\t".join(cells))
    path = tmp_path / "sheet.tsv"
    path.write_text("\n".join(lines) + "\n")
    return path


def agree_with_draft(row: dict, draft: str) -> tuple[str, str, str]:
    letter = next((k for k, v in row["options"].items() if v == draft), "")
    return (letter, "", "" if draft else "x")


def test_a_rater_who_agrees_with_every_draft_gives_the_draft_scores(tmp_path: Path, index: reconcile.Index) -> None:
    report = babbitt_review.score(babbitt_review.read_sheet(fill(tmp_path, agree_with_draft)), index)
    drafted = reconcile_accuracy.babbitt(index, reconcile_accuracy.TYPES)
    some = [o for o in drafted if o.expected]
    assert report["rated"] == 70
    assert report["draft right"] == (70, 70)
    assert report["none fits"] == (70 - len(some), 70)
    assert report["top 1"] == (sum(o.top1 for o in some), len(some))
    assert report["auto-match wrong"] == 0


def test_a_rater_who_rejects_every_option_leaves_no_names_to_rank(tmp_path: Path, index: reconcile.Index) -> None:
    report = babbitt_review.score(babbitt_review.read_sheet(fill(tmp_path, lambda *_: ("", "", "x"))), index)
    assert report["none fits"] == (70, 70)
    assert report["top 1"] == (0, 0)
    assert report["draft right"][0] == sum(not d for _, _, d in babbitt_review.drafted())


def test_an_empty_draft_is_wrong_when_the_rater_names_a_concept(tmp_path: Path, index: reconcile.Index) -> None:
    rows = babbitt_review.read_sheet(fill(tmp_path, lambda *_: ("A", "", "")))
    drafts = {name: concept for _, name, concept in babbitt_review.drafted()}
    expected = sum(drafts[r["name"]] == r["options"]["A"] for r in rows)
    assert babbitt_review.score(rows, index)["draft right"] == (expected, 70)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (lambda *_: ("A", "", "x"), "both a concept and none fits"),
        (lambda *_: ("Z", "", ""), "unknown option Z"),
        (lambda *_: ("", "materials:m9999", ""), "not a concept in use"),
    ],
)
def test_a_contradictory_or_unknown_answer_is_refused(
    tmp_path: Path, index: reconcile.Index, answer: Answer, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        babbitt_review.score(babbitt_review.read_sheet(fill(tmp_path, answer)), index)


def test_unrated_rows_are_counted_and_left_out(tmp_path: Path, index: reconcile.Index) -> None:
    first: list[dict] = []

    def only_first(row: dict, draft: str) -> tuple[str, str, str]:
        if first:
            return ("", "", "")
        first.append(row)
        return agree_with_draft(row, draft)

    report = babbitt_review.score(babbitt_review.read_sheet(fill(tmp_path, only_first)), index)
    assert (report["rated"], report["unrated"]) == (1, 69)


def test_writing_the_answers_of_a_rater_who_agrees_with_every_draft_keeps_the_concepts(
    tmp_path: Path, index: reconcile.Index
) -> None:
    written = tmp_path / "names.tsv"
    babbitt_review.write_fixture(babbitt_review.read_sheet(fill(tmp_path, agree_with_draft)), index, written)
    rows = [line for line in written.read_text().splitlines() if not line.startswith("#")]
    original = [line for line in babbitt_review.BABBITT.read_text().splitlines() if not line.startswith("#")]
    assert rows == original
    assert "blind review" in written.read_text()


def test_writing_a_partial_sheet_is_refused(tmp_path: Path, index: reconcile.Index) -> None:
    with pytest.raises(ValueError, match="70 rows are not rated yet"):
        babbitt_review.write_fixture(babbitt_review.read_sheet(babbitt_review.SHEET), index, tmp_path / "names.tsv")


def words(text: str) -> set[str]:
    return {w.removesuffix("s") for w in reconcile.norm(text).split() if len(w) > 2}


def test_the_draft_does_not_stand_out_as_the_only_option_near_the_name(index: reconcile.Index) -> None:
    """Neither cue that finds the draft without judging the concepts may work on the sheet.

    The cues: pick the one option sharing a word with the name, or say none fits when no option does.
    The sheet offers every concept that shares a word with the name, and neither cue may point to the
    draft more often than away from it.
    """
    drafts = {name: concept for _, name, concept in babbitt_review.drafted()}
    labels = [c["name"] for c in index.concepts.values() if c["type"][0]["id"] in reconcile_accuracy.TYPES]
    one_near: list[bool] = []  # rows with one option sharing a word: is that option the draft
    none_near: list[bool] = []  # rows with no option sharing a word: is there a draft
    for line in babbitt_review.SHEET.read_text().splitlines():
        cells = line.split("\t")
        if line.startswith("#") or cells[0] == "field":
            continue
        name, options = cells[1], cells[2:8]
        sharing = [o.rsplit("(", 1)[1].rstrip(")") for o in options if words(o.rsplit(" (", 1)[0]) & words(name)]
        anywhere = [label for label in labels if words(label) & words(name)]
        assert len(sharing) == min(len(anywhere), babbitt_review.OPTIONS), f"{name}: a concept near it is left out"
        if len(sharing) == 1:
            one_near.append(sharing[0] == drafts[name])
        if not sharing:
            none_near.append(bool(drafts[name]))
    assert sum(one_near) <= len(one_near) / 2
    assert sum(none_near) >= len(none_near) / 3


def test_a_new_sheet_is_refused_once_the_fixture_holds_the_reviewed_answers(
    tmp_path: Path, index: reconcile.Index, monkeypatch: pytest.MonkeyPatch
) -> None:
    written = tmp_path / "names.tsv"
    babbitt_review.write_fixture(babbitt_review.read_sheet(fill(tmp_path, agree_with_draft)), index, written)
    monkeypatch.setattr(babbitt_review, "BABBITT", written)
    with pytest.raises(ValueError, match="already holds the reviewed answers"):
        babbitt_review.write_sheet(index, tmp_path / "sheet-again.tsv")
