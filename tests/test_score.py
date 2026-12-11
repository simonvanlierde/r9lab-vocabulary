"""Relation-aware mapping scores, checked against counts worked out by hand."""

from __future__ import annotations

from fractions import Fraction
from typing import TYPE_CHECKING

import pytest
from conftest import ROOT, tsv

from r9lab_vocabulary import curate, score

if TYPE_CHECKING:
    from pathlib import Path

E, B, N, C, R = "skos:exactMatch", "skos:broadMatch", "skos:narrowMatch", "skos:closeMatch", "skos:relatedMatch"
A1, A2 = "orcid:0000-0002-1825-0097", "orcid:0000-0001-5109-3700"

# Five reference mappings, one per relation class plus a second exact one.
REFERENCE = [("t:a", E, "c:x"), ("t:b", B, "c:y"), ("t:c", N, "c:z"), ("t:d", C, "c:w"), ("t:e", E, "c:v")]
# a right; b exact where the reference says broader; c broader where it says narrower;
# d relatedMatch where it says closeMatch (both overlap); e not predicted.
PREDICTED = [("t:a", E, "c:x"), ("t:b", E, "c:y"), ("t:c", B, "c:z"), ("t:d", R, "c:w")]


def close(value: float, expected: Fraction) -> bool:
    # Every score here is a small ratio; 1e-12 is far below the smallest difference that matters (1/25).
    return value == pytest.approx(float(expected), abs=1e-12)


def test_per_relation_counts() -> None:
    s = score.score(PREDICTED, REFERENCE)
    # (predicted, reference, correct) per relation class, counted by hand from the lists above.
    assert {r: (c.predicted, c.reference, c.correct) for r, c in s.relations.items()} == {
        "exact": (2, 2, 1),
        "broader": (1, 1, 0),
        "narrower": (0, 1, 0),
        "overlap": (1, 1, 1),
    }
    assert close(s.relations["exact"].precision, Fraction(1, 2))
    assert close(s.relations["exact"].recall, Fraction(1, 2))
    assert s.relations["narrower"].precision == 0.0  # nothing predicted: 0, not a division error


def test_strict_f1() -> None:
    s = score.score(PREDICTED, REFERENCE).strict
    # a and d right: P = 2/4, R = 2/5, F1 = 2PR / (P + R) = 4/9.
    assert close(s.precision, Fraction(1, 2))
    assert close(s.recall, Fraction(2, 5))
    assert close(s.f1, Fraction(4, 9))


def test_containment_f1() -> None:
    s = score.score(PREDICTED, REFERENCE).containment
    # Credit a 1 + b 1/2 + c 0 + d 1 = 5/2: P* = 5/8, R* = 5/10, F1* = 5/9.
    assert close(s.precision, Fraction(5, 8))
    assert close(s.recall, Fraction(1, 2))
    assert close(s.f1, Fraction(5, 9))


@pytest.mark.parametrize(
    ("predicted", "reference", "credit"),
    [
        (E, E, 1.0), (B, B, 1.0), (N, N, 1.0), (C, C, 1.0), (R, C, 1.0),
        (E, B, 0.5), (E, N, 0.5), (B, E, 0.5), (N, E, 0.5),
        (C, E, 0.5), (C, B, 0.5), (C, N, 0.5), (E, C, 0.5), (B, R, 0.5), (N, C, 0.5),
        (B, N, 0.0), (N, B, 0.0),
    ],
)  # fmt: skip
def test_credit_for_each_relation_pair(predicted: str, reference: str, credit: float) -> None:
    s = score.score([("t:a", predicted, "c:x")], [("t:a", reference, "c:x")])
    assert s.containment.precision == credit
    assert s.strict.precision == (1.0 if credit == 1.0 else 0.0)


def test_another_object_gets_no_credit() -> None:
    s = score.score([("t:a", E, "c:parent")], [("t:a", B, "c:x")])
    assert (s.strict.f1, s.containment.f1) == (0.0, 0.0)


def test_one_pair_with_two_relations_is_refused() -> None:
    with pytest.raises(ValueError, match="t:a"):
        score.score([("t:a", E, "c:x"), ("t:a", B, "c:x")], REFERENCE)


def test_unknown_predicate_is_refused() -> None:
    with pytest.raises(ValueError, match="owl:sameAs"):
        score.score([("t:a", "owl:sameAs", "c:x")], REFERENCE)


def test_empty_sets_score_zero() -> None:
    s = score.score([], [])
    assert (s.strict.f1, s.containment.f1) == (0.0, 0.0)


def review(subject: str, predicate: str, obj: str, rater: str, agreement: str) -> dict[str, str]:
    return {"subject_id": subject, "predicate_id": predicate, "object_id": obj, "reviewer_id": rater,
            "reviewer_agreement": agreement, "mapping_justification": "semapv:AgentBasedMatching",
            "review_date": "2026-11-26"}  # fmt: skip


def test_review_log_sets() -> None:
    reviews = [
        review("t:a", E, "c:x", A1, "1"),  # accepted as drafted
        review("t:b", C, "c:y", A1, "-1"),  # drafted closeMatch, rejected ...
        review("t:b", B, "c:y", A1, "1"),  # ... and broadMatch accepted instead
        review("t:c", E, "c:z", A1, "-1"),  # only rejected: no reference
        review("t:d", E, "c:w", A1, "0"),  # only unsure: no reference
        review("t:e", E, "c:v", A1, "1"),
        review("t:e", E, "c:v", A2, "-1"),  # one rater rejects: not settled, no reference
        review("t:f", B, "c:u", A1, "1"),  # accepted, then withdrawn for another concept ...
        review("t:f", B, "c:t", A1, "1"),  # ... which is the reference
    ]
    proposed = [("t:a", E, "c:x"), ("t:b", B, "c:y"), ("t:c", E, "c:z"), ("t:d", E, "c:w"), ("t:e", E, "c:v"),
                ("t:f", B, "c:t")]  # fmt: skip
    predictions = [dict(zip(curate.KEY, k, strict=True)) for k in proposed]
    draft, reference = score.review_sets(predictions, reviews)
    assert reference == [("t:a", E, "c:x"), ("t:b", B, "c:y"), ("t:f", B, "c:t")]
    assert draft == [("t:a", E, "c:x"), ("t:b", C, "c:y"), ("t:f", B, "c:u")]


def test_main_scores_two_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cols = ("subject_id", "predicate_id", "object_id")
    rows = [dict(zip(cols, t, strict=True)) for t in REFERENCE]
    (tmp_path / "ref.tsv").write_text(tsv(cols, rows))
    (tmp_path / "pred.tsv").write_text(tsv(cols, [dict(zip(cols, t, strict=True)) for t in PREDICTED]))
    assert score.main([str(tmp_path / "pred.tsv"), str(tmp_path / "ref.tsv")]) == 0
    out = capsys.readouterr().out
    assert "| containment-aware | 0.625 | 0.500 | 0.556 |" in out


def test_main_scores_the_review_log(capsys: pytest.CaptureFixture[str]) -> None:
    assert score.main(["--root", str(ROOT)]) == 0
    _, predictions, reviews, _ = curate.read_log(ROOT)
    draft, reference = score.review_sets(predictions, reviews)
    assert len(draft) == len(reference) > 0
    assert f"{len(reference)} reviewed mappings" in capsys.readouterr().out


def test_negated_mapping_is_refused(tmp_path: Path) -> None:
    cols = ("subject_id", "predicate_id", "predicate_modifier", "object_id")
    (tmp_path / "m.tsv").write_text(tsv(cols, [dict(zip(cols, ("t:a", E, "Not", "c:x"), strict=True))]))
    with pytest.raises(ValueError, match="predicate_modifier Not"):
        score.read_mappings(tmp_path / "m.tsv")


def test_no_term_found_is_an_abstention() -> None:
    # Abstaining on e leaves precision as in test_strict_f1 (2/4) and recall at 2/5.
    s = score.score([*PREDICTED, ("t:e", E, "sssom:NoTermFound")], REFERENCE)
    assert s.abstained == 1
    assert close(s.strict.precision, Fraction(1, 2))
    assert close(s.strict.recall, Fraction(2, 5))
