"""Score a predicted mapping set against a reference set, relation by relation.

A mapping is a (subject, predicate, object) triple with a SKOS mapping predicate. Each predicate falls
into one relation class: exact (`exactMatch`), broader (`broadMatch`: the object is broader than the
subject), narrower (`narrowMatch`) and overlap (`closeMatch` and `relatedMatch`). Two mappings are
compared only when they join the same subject and object.

`score` reports three things:

* per relation class: how many mappings each set holds in it, how many of them agree, and the
  precision and recall within that class;
* strict precision, recall and F1, where a predicted mapping counts only with the reference's
  object and relation class;
* containment-aware precision, recall and F1 (P*, R*, F1*), where a predicted mapping with the
  reference's object earns the credit in `CREDIT` for its relation class.

The containment-aware score follows the idea of the isAmong evaluation of the OAEI 2025 Beyond
Equivalence track, which rewards "containment and partial overlap ... even when systems do not
predict the exact reference relation" (Results of the Ontology Alignment Evaluation Initiative 2025,
section 4.11, https://ceur-ws.org/Vol-4144/om2025-oaei-paper0.pdf). It is not that evaluation. isAmong
turns each mapping into the set of descendant classes it covers in both schemes and measures leaf-level
overlap, with no fixed weights; its full definition is in a paper we could not read in full
(https://doi.org/10.1007/978-3-032-13109-6_9). Tags have no hierarchy, so this is our own variant with
fixed weights: the right relation earns 1; a relation one containment step away earns 1/2 (exact
against broader or narrower, since one direction of the containment holds, and overlap against any
other class, since every SKOS mapping relation implies overlap); opposite containments (broader
against narrower) earn 0. A mapping to another object earns 0 even when that object is the reference
object's parent, which isAmong would credit.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from r9lab_vocabulary import curate

if TYPE_CHECKING:
    from collections.abc import Iterable

type Mapping = tuple[str, str, str]

# The object of a mapping that says the subject has no concept: an abstention, not a mapping.
NO_TERM = "sssom:NoTermFound"
CLASSES = ("exact", "broader", "narrower", "overlap")
RELATIONS = {
    "skos:exactMatch": "exact",
    "skos:broadMatch": "broader",
    "skos:narrowMatch": "narrower",
    "skos:closeMatch": "overlap",
    "skos:relatedMatch": "overlap",
}
# Credit for one containment step: exact against broader or narrower, or overlap against any other class.
PARTIAL = 0.5
# Credit for a predicted relation class (first) against the reference's (second); unlisted pairs earn PARTIAL.
CREDIT = {(c, c): 1.0 for c in CLASSES} | {("broader", "narrower"): 0.0, ("narrower", "broader"): 0.0}


@dataclass(frozen=True)
class PRF:
    """Precision and recall from a credit sum and the two set sizes, and their F1."""

    credit: float
    predicted: int
    reference: int

    @property
    def precision(self) -> float:
        """Credit per predicted mapping; 0 when nothing is predicted."""
        return self.credit / self.predicted if self.predicted else 0.0

    @property
    def recall(self) -> float:
        """Credit per reference mapping; 0 when the reference is empty."""
        return self.credit / self.reference if self.reference else 0.0

    @property
    def f1(self) -> float:
        """The harmonic mean of precision and recall; 0 when both are 0."""
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


@dataclass(frozen=True)
class Counts(PRF):
    """One relation class: mappings predicted in it, in the reference, and in both."""

    @property
    def correct(self) -> int:
        """Mappings in both sets with this class."""
        return int(self.credit)


@dataclass(frozen=True)
class Score:
    """Per-class counts, the strict and containment-aware scores, and the predicted abstentions."""

    relations: dict[str, Counts]
    strict: PRF
    containment: PRF
    abstained: int


def pairs(mappings: Iterable[Mapping]) -> dict[tuple[str, str], str]:
    """Each (subject, object) pair's relation class; a pair given two classes is refused."""
    out: dict[tuple[str, str], str] = {}
    for s, p, o in mappings:
        if p not in RELATIONS:
            msg = f"{s} {p} {o}: {p} is not a SKOS mapping predicate"
            raise ValueError(msg)
        if out.setdefault((s, o), RELATIONS[p]) != RELATIONS[p]:
            msg = f"{s} -> {o} has two relations, {out[s, o]} and {RELATIONS[p]}"
            raise ValueError(msg)
    return out


def score(predicted: Iterable[Mapping], reference: Iterable[Mapping]) -> Score:
    """Compare `predicted` with `reference`; the module docstring says what each number means.

    A mapping to `NO_TERM` is an abstention: it is left out of both sets, and the predicted ones are
    counted in `abstained`.
    """
    pred, ref = pairs(predicted), pairs(reference)
    abstained = sum(1 for _, o in pred if o == NO_TERM)
    pred = {k: v for k, v in pred.items() if k[1] != NO_TERM}
    ref = {k: v for k, v in ref.items() if k[1] != NO_TERM}
    hits = {k: (pred[k], ref[k]) for k in pred.keys() & ref.keys()}
    relations = {
        c: Counts(
            sum(1 for p, r in hits.values() if p == r == c),
            sum(1 for p in pred.values() if p == c),
            sum(1 for r in ref.values() if r == c),
        )
        for c in CLASSES
    }
    strict = sum(1 for p, r in hits.values() if p == r)
    credit = sum(CREDIT.get(h, PARTIAL) for h in hits.values())
    return Score(relations, PRF(strict, len(pred), len(ref)), PRF(credit, len(pred), len(ref)), abstained)


def review_sets(
    predictions: list[dict[str, str]], reviews: list[dict[str, str]]
) -> tuple[list[Mapping], list[Mapping]]:
    """The drafted and the reviewed mappings in a tag-mapping review log.

    The reference holds each mapping still proposed that at least one rater accepts and none
    rejects, by their latest verdicts: the reviewed rows of the published file. The draft holds,
    for each subject in the reference, the first mapping the log reviews for it: the proposal as
    drafted, before any rater corrected it.
    """
    verdicts = curate.latest_verdicts(reviews)
    proposed = [curate.key(row) for row in predictions]
    reference = [k for k in proposed if curate.reviewers(verdicts.get(k, {}))]
    subjects = {s for s, _, _ in reference}
    draft: dict[str, Mapping] = {}
    for row in reviews:
        s, p, o = curate.key(row)
        if s in subjects:
            draft.setdefault(s, (s, p, o))
    return list(draft.values()), reference


def read_mappings(path: Path) -> list[Mapping]:
    """The (subject, predicate, object) triples of an SSSOM TSV file; a negated row is refused."""
    rows = curate.read(path)[2]
    if negated := [curate.key(r) for r in rows if r.get("predicate_modifier")]:  # SSSOM allows only "Not"
        msg = f"{path}: {' '.join(negated[0])} has predicate_modifier Not; negated mappings cannot be scored"
        raise ValueError(msg)
    return [curate.key(row) for row in rows]


def table(s: Score) -> str:
    """`s` as two Markdown tables."""
    lines = [
        "| relation | predicted | reference | agree | precision | recall |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {c} | {n.predicted} | {n.reference} | {n.correct} | {n.precision:.3f} | {n.recall:.3f} |"
        for c, n in s.relations.items()
    ]
    lines += ["", "| score | precision | recall | F1 |", "| --- | --- | --- | --- |"]
    lines += [
        f"| {name} | {m.precision:.3f} | {m.recall:.3f} | {m.f1:.3f} |"
        for name, m in (("strict", s.strict), ("containment-aware", s.containment))
    ]
    lines += ["", f"Abstentions ({NO_TERM}) left out of the predicted set: {s.abstained}"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Print the scores for two files, or for the review log; 1 on an unreadable file or bad mapping."""
    parser = argparse.ArgumentParser(
        prog="python -m r9lab_vocabulary.score",
        description="Score predicted SKOS mappings against a reference, relation by relation. With no files, "
        "score the drafted tag mappings against the reviewed ones in the review log.",
    )
    parser.add_argument("files", nargs="*", type=Path, metavar="PREDICTED REFERENCE", help="two SSSOM TSV files")
    parser.add_argument("--root", type=Path, default=Path(), help="repository root for the review log")
    args = parser.parse_args(argv)
    if args.files and len(args.files) != 2:
        parser.error("give two files, PREDICTED and REFERENCE, or none")
    try:
        if args.files:
            draft, reference = (read_mappings(p) for p in args.files)
            head = f"{args.files[0]} against {args.files[1]}"
        else:
            _, predictions, reviews, errors = curate.read_log(args.root)
            if errors:
                return curate.fail(errors)
            draft, reference = review_sets(predictions, reviews)
            head = f"Drafted against {len(reference)} reviewed mappings in {curate.REVIEWS}"
        result = score(draft, reference)
    except (OSError, KeyError, ValueError) as e:
        sys.stderr.write(f"error: {e}\n")
        return 1
    sys.stdout.write(f"{head}\n\n{table(result)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
