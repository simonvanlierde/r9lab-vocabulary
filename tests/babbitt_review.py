"""Blind review of the Babbitt et al. (2020) reference mapping, and reconciliation scored against it.

    uv run python tests/babbitt_review.py sheet            # write the blank sheet; refused after --write-fixture
    uv run python tests/babbitt_review.py score [SHEET]    # score the filled sheet, partial sheets too
    uv run python tests/babbitt_review.py score --write-fixture   # then make the reviewed answers the reference

Each name gets six materials and components concepts in random order, chosen without the drafted reference:
the service's candidates for the whole name, then for each word of it, then the concepts whose labels are
spelt closest to the name. If the draft is not among the six, it takes the place of the least close one.
So every row offers the name's nearest concepts, with or without a draft, and the sheet does not say which
option is which.
A rater may also name a concept outside the options, or say that none fits.

The options come from the service, so a concept it never offers is easier to miss: the top-k numbers are
an upper bound in that sense, and the `other` column is the check on it.
"""

from __future__ import annotations

import argparse
import math
import random
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

from reconcile_accuracy import BABBITT, TAGS, TYPES, Outcome, iri

from r9lab_vocabulary import reconcile
from r9lab_vocabulary.checks import read_sssom

SHEET = BABBITT.with_name("babbitt-2020-review-sheet.tsv")
OPTIONS = 6
LETTERS = "ABCDEF"
SEED = "babbitt-2020-review"
# write_fixture puts this in the fixture header: from then on the concept column is the reviewed answer.
REVIEWED = "blind review (babbitt-2020-review-sheet.tsv)"
COLUMNS = ["field", "name", *LETTERS, "pick", "other", "none_fits", "note"]
INSTRUCTIONS = """\
# Blind review of the reference mapping for the Babbitt et al. (2020) names. About 40 minutes for 70 rows.
# `field` is `material` for a mass column of the bills of materials and `keyword` for an assembly name.
# For each name, decide which material or component concept it names, as a disassembly record would use it.
# - pick: the letter of the option that fits best. Two letters (A C) only if both fit equally well.
# - other: a concept that fits better than every option, as its CURIE (materials:m0007). Labels and
#   definitions are in vocabulary/materials.yaml and vocabulary/components.yaml.
# - none_fits: x when no material or component concept fits, for example a whole product or "others".
# - note: optional, a few words on a hard case.
# Fill pick or other, or none_fits, not both. Options are in random order: the concepts nearest the name,
#   of which one, several or none may fit.
# Do not open babbitt-2020-names.tsv or run the reconciliation service on these names until you finish.
# Rows follow.
"""


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """The Wilson score interval for `k` successes in `n` trials, 95% by default."""
    if n == 0:
        return (0.0, 1.0)
    p, z2 = k / n, z * z
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def curie_map() -> dict[str, str]:
    return read_sssom(TAGS)[0]["curie_map"]


def curie(concept: str, prefixes: dict[str, str]) -> str:
    prefix, base = max(((p, b) for p, b in prefixes.items() if concept.startswith(b)), key=lambda pb: len(pb[1]))
    return f"{prefix}:{concept.removeprefix(base)}"


def drafted() -> list[tuple[str, str, str]]:
    """(field, name, drafted concept CURIE or "") for each name in the reference fixture."""
    lines = [line.split("\t") for line in BABBITT.read_text().splitlines() if not line.startswith("#")]
    return [(f, n, c) for f, n, c in lines[1:]]


def neighbours(index: reconcile.Index, name: str, pool: list[str]) -> list[str]:
    """`pool` ranked for `name` without looking at the drafted reference.

    First the service's candidates for the whole name, then for each word of it and its singular, then
    every other concept by how close its nearest label is spelt to the name.
    """
    q = reconcile.norm(name)
    queries = [name, *(form for w in q.split() if len(w) > 2 for form in (w, w.removesuffix("s")))]
    every = {"type": TYPES, "limit": len(pool)}
    ranked = [c["id"] for text in queries for c in reconcile.candidates(index, {"query": text, **every})]
    nearest: dict[str, float] = dict.fromkeys(pool, 0.0)
    for label, found in index.labels.items():
        similarity = SequenceMatcher(None, q, label).ratio()
        for concept, _, _ in found:
            if concept in nearest and similarity > nearest[concept]:
                nearest[concept] = similarity
    ranked += sorted(pool, key=lambda c: (-nearest[c], c))
    return [c for c in dict.fromkeys(ranked) if c in nearest]


def write_sheet(index: reconcile.Index, path: Path = SHEET) -> None:
    if REVIEWED in BABBITT.read_text():
        msg = f"{BABBITT.name} already holds the reviewed answers; a new sheet would offer them as the draft"
        raise ValueError(msg)
    prefixes = curie_map()
    pool = sorted(c for c, v in index.concepts.items() if v["type"][0]["id"] in TYPES)
    lines = [INSTRUCTIONS.rstrip("\n"), "\t".join(COLUMNS)]
    for field, name, draft in drafted():
        offered = neighbours(index, name, pool)[:OPTIONS]
        if draft and (draft_iri := iri(draft, prefixes)) not in offered:
            offered[-1] = draft_iri  # in place of the least close neighbour, so the draft adds no extra option
        rng = random.Random(f"{SEED}:{name}")  # noqa: S311  a fixed, repeatable order, not a secret
        rng.shuffle(offered)
        cells = [f"{index.concepts[c]['name']} ({curie(c, prefixes)})" for c in offered]
        lines.append("\t".join([field, name, *cells, "", "", "", ""]))
    path.write_text("\n".join(lines) + "\n")


def read_sheet(path: Path) -> list[dict]:
    """The sheet's rows: field, name, options (letter -> CURIE), pick, other, none_fits, note."""
    rows = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if line.startswith("#") or not line.strip():
            continue
        cells = line.split("\t")
        cells += [""] * (len(COLUMNS) - len(cells))  # a spreadsheet may drop empty trailing cells
        if cells[0] == "field":
            if cells[: len(COLUMNS)] != COLUMNS:
                msg = f"{path}:{number}: the columns must be {', '.join(COLUMNS)}"
                raise ValueError(msg)
            continue
        options = {}
        for letter, cell in zip(LETTERS, cells[2:8], strict=True):
            found = re.search(r"\(([\w-]+:\w+)\)\s*$", cell)
            if not found:
                msg = f"{path}:{number}: option {letter} has no CURIE in brackets: {cell!r}"
                raise ValueError(msg)
            options[letter] = found[1]
        pick, other, none_fits, note = (c.strip() for c in cells[8:12])
        rows.append({"line": number, "field": cells[0], "name": cells[1], "options": options, "pick": pick,
                     "other": other, "none_fits": none_fits, "note": note})  # fmt: skip
    return rows


def reviewed(rows: list[dict], index: reconcile.Index) -> dict[str, frozenset[str] | None]:
    """Each name's reviewed concepts as IRIs: empty when none fits, None when the row is not rated yet."""
    prefixes = curie_map()
    answers: dict[str, frozenset[str] | None] = {}
    for r in rows:
        where = f"line {r['line']} ({r['name']!r})"
        concept = r["pick"] or r["other"]
        if concept and r["none_fits"]:
            msg = f"{where}: both a concept and none fits"
            raise ValueError(msg)
        found: set[str] = set()
        for letter in r["pick"].replace(",", " ").split():
            if letter.upper() not in r["options"]:
                msg = f"{where}: unknown option {letter}"
                raise ValueError(msg)
            found.add(iri(r["options"][letter.upper()], prefixes))
        for other in r["other"].replace(",", " ").split():
            if (
                ":" not in other
                or other.partition(":")[0] not in prefixes
                or iri(other, prefixes) not in index.concepts
            ):
                msg = f"{where}: {other} is not a concept in use"
                raise ValueError(msg)
            found.add(iri(other, prefixes))
        answers[r["name"]] = frozenset(found) if concept or r["none_fits"] else None
    return answers


def score(rows: list[dict], index: reconcile.Index) -> dict:
    """Counts as (successes, trials) against the reviewed answers of the rated rows."""
    answers = reviewed(rows, index)
    prefixes = curie_map()
    draft = {name: frozenset(iri(c, prefixes) for c in cs.split()) for _, name, cs in drafted()}
    rated = {name: a for name, a in answers.items() if a is not None}
    outcomes = [Outcome(n, a, reconcile.candidates(index, {"query": n, "type": TYPES})) for n, a in rated.items()]
    some = [o for o in outcomes if o.expected]

    def draft_right(name: str, answer: frozenset[str]) -> bool:
        return draft[name] <= answer if draft[name] else not answer

    return {
        "rated": len(rated),
        "unrated": len(answers) - len(rated),
        "none fits": (len(outcomes) - len(some), len(outcomes)),
        "draft right": (sum(draft_right(n, a) for n, a in rated.items()), len(rated)),
        "top 1": (sum(o.top1 for o in some), len(some)),
        "top 3": (sum(any(c["id"] in o.expected for c in o.result[:3]) for o in some), len(some)),
        "top 5": (sum(o.top5 for o in some), len(some)),
        "auto-matched": sum(bool(o.result) and o.result[0]["match"] for o in outcomes),
        "auto-match wrong": sum(o.false_match for o in outcomes),
    }


def table(report: dict) -> str:
    lines = ["| Measure | Count | Share | 95% interval (Wilson) |", "| --- | --- | --- | --- |"]
    labels = {
        "none fits": "Names no concept fits, of names rated",
        "draft right": "Drafted reference right, of names rated",
        "top 1": "Top 1, of names a concept fits",
        "top 3": "Top 3, of names a concept fits",
        "top 5": "Top 5, of names a concept fits",
    }
    for key, label in labels.items():
        k, n = report[key]
        low, high = wilson(k, n)
        share = f"{k / n:.0%}" if n else "-"
        lines.append(f"| {label} | {k} of {n} | {share} | {low:.0%} to {high:.0%} |")
    k, n = report["auto-match wrong"], report["auto-matched"]
    lines.append(
        f"| Auto-matches outside the reviewed answer | {k} of {n} | | {wilson(k, n)[0]:.0%} to {wilson(k, n)[1]:.0%} |"
    )
    return "\n".join(lines) + f"\n\nRated {report['rated']} names; {report['unrated']} not yet rated.\n"


def write_fixture(rows: list[dict], index: reconcile.Index, path: Path = BABBITT) -> None:
    """Replace the fixture's drafted concepts with the reviewed ones, several separated by spaces."""
    answers = reviewed(rows, index)
    if missing := [n for n, a in answers.items() if a is None]:
        msg = f"{len(missing)} rows are not rated yet, the first {missing[0]!r}"
        raise ValueError(msg)
    prefixes = curie_map()
    head = [line for line in BABBITT.read_text().splitlines() if line.startswith("#")][:2]
    head += [
        "# Names are as recorded, with material column headers in lower case. The concept column is one person's",
        f"# {REVIEWED}, several concepts separated by spaces, empty if none fits.",
    ]
    body = ["field\tname\tconcept"]
    for field, name, _ in drafted():
        body.append(f"{field}\t{name}\t{' '.join(sorted(curie(c, prefixes) for c in answers[name] or ()))}")
    path.write_text("\n".join(head + body) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sheet", help=f"write the blank sheet to {SHEET.name}")
    scoring = sub.add_parser("score", help="score a filled sheet")
    scoring.add_argument("sheet", nargs="?", type=Path, default=SHEET)
    scoring.add_argument("--write-fixture", action="store_true", help="make the reviewed answers the reference")
    args = parser.parse_args(argv)
    index = reconcile.load(None, TAGS)
    try:
        if args.command == "sheet":
            write_sheet(index)
            return 0
        rows = read_sheet(args.sheet)
        sys.stdout.write(table(score(rows, index)))
        if args.write_fixture:
            write_fixture(rows, index)
    except (OSError, ValueError) as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
