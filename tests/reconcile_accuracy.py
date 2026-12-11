"""Compare reconciliation candidates with the tag mappings and a model-drafted external reference.

`uv run python tests/reconcile_accuracy.py` prints the table in docs/reconcile.md. With
`--aliases GRAPH` every row indexes that graph's labels too, as `serve --aliases` does, and a
`--no-aliases` row repeats the main Babbitt row without them. Two sets:

- Leave one out: each tag in the tag mapping file, queried after its own tag rows and any
  hidden label spelt the same are taken out of the index. The concepts' preferred labels stay,
  and the vocabulary was written with the tags in view, so this is easier than unseen data.
- Babbitt et al. (2020): the material classes and assembly names of another lab's bills of
  materials (tests/fixtures/reconcile/), against a reference mapping drafted with a language
  model and not reviewed by a person.

A false auto-match is a `match: true` on a concept the reference does not give, including any
match on a name the reference maps to no concept.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path
from typing import NamedTuple

from r9lab_vocabulary import reconcile, scheme
from r9lab_vocabulary.checks import read_sssom

ROOT = Path(__file__).resolve().parent.parent
TAGS = ROOT / "mappings" / "r9lab-tags.sssom.tsv"
BABBITT = ROOT / "tests" / "fixtures" / "reconcile" / "babbitt-2020-names.tsv"
ALIASES = ROOT / "tests" / "fixtures" / "reconcile" / "aliases.ttl"
# Both references map names to materials and components only, so the main rows ask for those two types.
TYPES = [scheme.BASE + "materials/", scheme.BASE + "components/"]


class Outcome(NamedTuple):
    name: str
    expected: frozenset[str]  # empty: the reference gives no concept
    result: list[dict]

    @property
    def top1(self) -> bool:
        return bool(self.result) and self.result[0]["id"] in self.expected

    @property
    def top5(self) -> bool:
        return any(c["id"] in self.expected for c in self.result[:5])

    @property
    def false_match(self) -> bool:
        return any(c["match"] and c["id"] not in self.expected for c in self.result)


def iri(curie: str, curie_map: dict[str, str]) -> str:
    prefix, _, local = curie.partition(":")
    return curie_map[prefix] + local


def leave_one_out(index: reconcile.Index, types: list[str] | None = None) -> list[Outcome]:
    """Each distinct tag, queried against `index` without its own tag rows and same-spelt hidden labels."""
    meta, rows = read_sssom(TAGS)
    curie_map = meta["curie_map"]
    expected: dict[str, set[str]] = {}
    for row in rows:
        concept = iri(row["object_id"], curie_map) if ":" in row["object_id"] else ""
        found = expected.setdefault(reconcile.norm(row["subject_label"]), set())
        if concept in index.concepts:
            found.add(concept)
    outcomes = []
    for tag, concepts in sorted(expected.items()):
        kept = [hit for hit in index.labels.get(tag, []) if hit[1] == "prefLabel"]
        held_out = dataclasses.replace(index, labels={**index.labels, tag: kept})
        outcomes.append(
            Outcome(tag, frozenset(concepts), reconcile.candidates(held_out, {"query": tag, "type": types}))
        )
    return outcomes


def babbitt(index: reconcile.Index, types: list[str] | None = None) -> list[Outcome]:
    """Each Babbitt name, queried against its drafted reference concept."""
    meta, _ = read_sssom(TAGS)
    lines = [line.split("\t") for line in BABBITT.read_text().splitlines() if not line.startswith("#")]
    return [
        Outcome(
            name,
            frozenset([iri(concept, meta["curie_map"])] if concept else []),
            reconcile.candidates(index, {"query": name, "type": types}),
        )
        for _, name, concept in lines[1:]
    ]


def row(label: str, outcomes: list[Outcome]) -> str:
    """A table row: names with a concept, top 1, top 5, right and false auto-matches; names without one, false ones."""
    some = [o for o in outcomes if o.expected]
    none = [o for o in outcomes if not o.expected]
    top1, top5 = sum(o.top1 for o in some), sum(o.top5 for o in some)
    right = sum(o.top1 and o.result[0]["match"] for o in some)
    wrong, wrong_none = sum(o.false_match for o in some), sum(o.false_match for o in none)
    return (
        f"| {label} | {len(some)} | {top1} ({top1 / len(some):.0%}) | {top5} ({top5 / len(some):.0%}) "
        f"| {right} | {wrong} | {len(none)} | {wrong_none} |"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--aliases", type=Path, help=f"a graph of extra labels, such as {ALIASES.relative_to(ROOT)}")
    args = parser.parse_args(argv)
    index = reconcile.load(None, TAGS, args.aliases)
    labels_only = reconcile.load(None, None, args.aliases)
    head = ["Set", "Names with a reference concept", "Top 1", "Top 5", "Auto-match agrees", "Auto-match differs"]
    head += ["Names with none", "Auto-matched"]
    sys.stdout.write(f"| {' | '.join(head)} |\n|{' --- |' * len(head)}\n")
    sets = {
        "Tags, leave one out": leave_one_out(index, TYPES),
        "Tags, leave one out, no type": leave_one_out(index),
        "Babbitt et al. (2020)": babbitt(index, TYPES),
        "Babbitt et al. (2020), no type": babbitt(index),
        "Babbitt et al. (2020), `--no-tags`": babbitt(labels_only, TYPES),
    }
    if args.aliases:
        sets["Babbitt et al. (2020), `--no-aliases`"] = babbitt(reconcile.load(None, TAGS), TYPES)
    for label, outcomes in sets.items():
        sys.stdout.write(row(label, outcomes) + "\n")
    for label, outcomes in sets.items():
        for o in outcomes:
            if o.false_match:
                top = o.result[0]
                sys.stderr.write(
                    f"auto-match differs from reference ({label}): {o.name!r} -> {top['name']} "
                    f"({top['features'][0]['id']})\n"
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
