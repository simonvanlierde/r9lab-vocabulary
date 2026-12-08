"""Validate the proposed iFixit device category crosswalk without adding links to the vocabulary build."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import NamedTuple

import yaml

from r9lab_vocabulary import ords
from r9lab_vocabulary._cli import ProposalParser, write_result

TABLE = Path("mappings/ifixit-categories.csv")
SNAPSHOT = Path("mappings/ifixit-category-paths.tsv")
COLUMNS = ("r9lab_product_id", "ifixit_category", "relation", "review_note")
SNAPSHOT_COLUMNS = ("category", "path")
SEPARATOR = " / "
TREE_URL = "https://www.ifixit.com/api/2.0/categories"
DEVICE_URL = "https://www.ifixit.com/Device/"
NARROW = "narrow"
RELATIONS = ords.RELATIONS | {NARROW}
NO_MATCH = ords.NO_MATCH


class ReviewRow(NamedTuple):
    """A product type's disposition and the evidence for review."""

    product: str
    category: str
    relation: str
    note: str


def device_url(category: str) -> str:
    """The iFixit page for a category, for reviewers to check its scope."""
    return DEVICE_URL + category.replace(" ", "_")


def tree_paths(tree: dict | None, parents: tuple[str, ...] = ()) -> dict[str, str]:
    """Map each category title in the API's nested tree to its path from the root."""
    paths = {}
    for title, children in (tree or {}).items():
        path = (*parents, title)
        paths[title] = SEPARATOR.join(path)
        paths |= tree_paths(children, path)
    return paths


def read_snapshot(path: Path = SNAPSHOT) -> dict[str, str]:
    """Read the saved paths of the categories the table names: one row per title, each path ending in it."""
    snapshot: dict[str, str] = {}
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, delimiter="\t", strict=True)
        if tuple(next(rows, [])) != SNAPSHOT_COLUMNS:
            msg = f"{path}: expected columns {', '.join(SNAPSHOT_COLUMNS)}"
            raise ValueError(msg)
        for row in rows:
            where = f"{path}:{rows.line_num}"
            if len(row) != len(SNAPSHOT_COLUMNS):
                msg = f"{where}: expected {len(SNAPSHOT_COLUMNS)} fields"
                raise ValueError(msg)
            category, saved = row
            if category in snapshot:
                msg = f"{where}: duplicate category {category!r}"
                raise ValueError(msg)
            if saved.rpartition(SEPARATOR)[2] != category:
                msg = f"{where}: path {saved!r} does not end in {category!r}"
                raise ValueError(msg)
            snapshot[category] = saved
    return snapshot


def read_review(table: Path, products: set[str], categories: set[str]) -> tuple[list[ReviewRow], list[str]]:
    """Read each disposition, with any errors in the endpoints, relation or coverage."""
    review: list[ReviewRow] = []
    errors = []
    with table.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if tuple(next(rows, [])) != COLUMNS:
            return [], [f"{table}: expected columns {', '.join(COLUMNS)}"]
        for row in rows:
            where = f"{table}:{rows.line_num}"
            if len(row) != len(COLUMNS):
                errors.append(f"{where}: expected {len(COLUMNS)} fields")
                continue
            entry = ReviewRow(*row)
            errors.extend(_row_errors(where, entry, products, categories))
            if any(entry[:2] == seen[:2] for seen in review):
                errors.append(f"{where}: duplicate disposition for {entry.product} and {entry.category!r}")
            review.append(entry)
    # ATTRIBUTION.md promises the saved paths hold only the titles the table names.
    unused = sorted(categories - {entry.category for entry in review})
    errors += [f"{table}: saved iFixit category {category!r} is named by no row" for category in unused]
    return review, errors + _coverage_errors(table, review, products)


def _row_errors(where: str, entry: ReviewRow, products: set[str], categories: set[str]) -> list[str]:
    errors = []
    if not entry.note.strip():
        errors.append(f"{where}: needs a review note")
    if entry.product not in products:
        errors.append(f"{where}: product {entry.product!r} is not a live leaf type")
    if entry.relation == NO_MATCH:
        if entry.category:
            errors.append(f"{where}: no_match requires an empty category")
    elif entry.relation not in RELATIONS:
        errors.append(f"{where}: unknown relation {entry.relation!r}")
    elif entry.category not in categories:
        errors.append(f"{where}: iFixit category {entry.category!r} is not in the saved tree")
    return errors


def _coverage_errors(table: Path, review: list[ReviewRow], products: set[str]) -> list[str]:
    errors = []
    for product in sorted(products):
        relations = [row.relation for row in review if row.product == product]
        if not relations:
            errors.append(f"{table}: missing a disposition for product {product}")
        elif NO_MATCH in relations and len(relations) > 1:
            errors.append(f"{table}: product {product} has both candidates and no_match")
        elif len([relation for relation in relations if relation != NARROW]) > 1:
            # Several narrow targets split one type, such as PC and Mac laptops; anything wider must be unique.
            errors.append(f"{table}: product {product} has more than one exact, close or broad target")
    return errors


def tree_drift(snapshot: dict[str, str], live: dict[str, str]) -> list[str]:
    """Saved categories that a fresh tree no longer has, or has under another path."""
    errors = []
    for category, saved in sorted(snapshot.items()):
        if category not in live:
            errors.append(f"iFixit category {category!r} no longer exists")
        elif live[category] != saved:
            errors.append(f"iFixit category {category!r} moved from {saved!r} to {live[category]!r}")
    return errors


def main(argv: list[str] | None = None) -> int:
    """Run the proposal check. Exit 1 for findings, 2 for usage, or 3 for I/O errors."""
    parser = ProposalParser(
        prog="python -m r9lab_vocabulary.ifixit",
        description="Check the draft iFixit device category crosswalk.",
        epilog=(
            "Example: uv run python -m r9lab_vocabulary.ifixit. "
            "Exit status: 0 for a valid table, 1 for findings, 2 for command-line usage errors, "
            "and 3 for I/O errors."
        ),
        allow_abbrev=False,
    )
    parser.add_argument("--tree", type=Path, help=f"check the saved paths against a fresh {TREE_URL} response at PATH")
    args = parser.parse_args(argv)
    try:
        snapshot = read_snapshot()
        review, errors = read_review(TABLE, ords.product_ids(Path("vocabulary")), set(snapshot))
        if args.tree:
            errors += tree_drift(snapshot, tree_paths(json.loads(args.tree.read_text(encoding="utf-8"))))
    except OSError as error:
        sys.stderr.write(f"error: {error}\n")
        return 3
    except (ValueError, csv.Error, yaml.YAMLError) as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    if errors:
        sys.stderr.writelines(f"error: {error}\n" for error in errors)
        return 1
    products = len({row.product for row in review})
    return write_result(f"Checked {products} product type dispositions in {TABLE}.\n")


if __name__ == "__main__":
    sys.exit(main())
