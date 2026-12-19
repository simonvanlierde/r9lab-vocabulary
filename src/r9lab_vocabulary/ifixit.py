"""Validate the proposed iFixit device category crosswalk without adding links to the vocabulary build."""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

import yaml

from r9lab_vocabulary import ords, scheme
from r9lab_vocabulary._cli import ProposalParser, write_result

TABLE = Path("mappings/ifixit-categories.csv")
SNAPSHOT = Path("mappings/ifixit-category-paths.tsv")
COLUMNS = ("r9lab_product_id", "ifixit_category", "relation", "brand", "review_note")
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
    brand: str
    note: str


def device_url(category: str) -> str:
    """The iFixit page for a category, for reviewers to check its scope."""
    return DEVICE_URL + quote(category.replace(" ", "_"), safe="")


def _unique_categories(pairs: list[tuple[str, object]]) -> dict[str, object]:
    categories = {}
    for title, children in pairs:
        if title in categories:
            msg = f"duplicate category {title!r}"
            raise ValueError(msg)
        categories[title] = children
    return categories


def tree_paths(tree: object) -> dict[str, str]:
    """Map each category title in the API's nested tree to its path from the root."""
    if not isinstance(tree, dict):
        msg = "expected a category tree object"
        raise ValueError(msg)  # noqa: TRY004 - the JSON document has the wrong shape
    paths: dict[str, str] = {}
    branches = [("", tree)]
    while branches:
        parent, branch = branches.pop()
        for title, children in branch.items():
            if not isinstance(title, str) or not title.strip():
                msg = f"blank or invalid category title under {parent!r}"
                raise ValueError(msg)
            if title in paths:
                msg = f"duplicate category {title!r}"
                raise ValueError(msg)
            paths[title] = f"{parent}{SEPARATOR}{title}" if parent else title
            if isinstance(children, dict):
                branches.append((paths[title], children))
            elif children is not None and children != []:
                msg = f"invalid children for category {title!r}"
                raise ValueError(msg)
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
            if not category.strip() or any(not part.strip() for part in saved.split(SEPARATOR)):
                msg = f"{where}: blank category or path component"
                raise ValueError(msg)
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
    if entry.brand and entry.relation != NARROW:
        errors.append(f"{where}: a brand is allowed only on a narrow row")
    elif entry.brand != entry.brand.strip():
        errors.append(f"{where}: blank brand or brand with surrounding spaces")
    if entry.relation == NO_MATCH:
        if entry.category:
            errors.append(f"{where}: no_match requires an empty category")
    elif entry.relation not in RELATIONS:
        errors.append(f"{where}: unknown relation {entry.relation!r}")
    elif not entry.category.strip():
        errors.append(f"{where}: {entry.relation} requires a category")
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
        elif len(relations) > 1 and set(relations) != {NARROW}:
            errors.append(f"{table}: multiple targets for product {product} must all be narrow")
        errors += _brand_errors(table, product, [row.brand for row in review if row.product == product])
    return errors


def _brand_errors(table: Path, product: str, brands: list[str]) -> list[str]:
    # A brand split must leave one default row for every other brand; a split by device kind
    # (Router and Residential gateway) carries no brand and is left alone.
    if not any(brands):
        return []
    # Apps match a brand ignoring case, so "Apple" and "apple" would pick two rows.
    folded = [brand.casefold() for brand in brands]
    errors = [
        f"{table}: product {product} has two narrow rows for brand {brand!r}"
        for brand in sorted({brand for brand in folded if brand and folded.count(brand) > 1})
    ]
    if brands.count("") > 1:
        errors.append(f"{table}: product {product} may have at most one narrow row without a brand")
    return errors


def draft_sssom(review: list[ReviewRow]) -> str:
    """Write the positive proposals as SSSOM TSV, each category as its iFixit device page.

    SSSOM has no field for a condition, so a branded narrow row says its brand in `comment`.
    """
    out = io.StringIO(newline="")
    metadata = {
        "curie_map": {
            "ifixit-device": DEVICE_URL,
            "products": f"{scheme.BASE}products/",
            "semapv": "https://w3id.org/semapv/vocab/",
            "skos": str(scheme.SKOS),
        },
        "mapping_set_id": f"{scheme.BASE}ifixit-categories.csv",
        "mapping_set_title": "Draft R9lab product types to iFixit device categories",
        "license": str(scheme.CC0),
    }
    out.writelines(f"#{line}\n" for line in yaml.safe_dump(metadata, sort_keys=False).splitlines())
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(("subject_id", "predicate_id", "object_id", "object_label", "mapping_justification", "comment"))
    for row in review:
        if row.relation != NO_MATCH:
            writer.writerow(
                (
                    f"products:{row.product}",
                    f"skos:{row.relation}Match",
                    "ifixit-device:" + device_url(row.category).removeprefix(DEVICE_URL),
                    row.category,
                    "semapv:UnspecifiedMatching",
                    f"Only for brand {row.brand}. {row.note}" if row.brand else row.note,
                )
            )
    return out.getvalue()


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
    parser.add_argument("--sssom", action="store_true", help="write the checked draft links as SSSOM TSV")
    args = parser.parse_args(argv)
    try:
        snapshot = read_snapshot()
        review, errors = read_review(TABLE, ords.product_ids(Path("vocabulary")), set(snapshot))
        if args.tree:
            tree = json.loads(args.tree.read_text(encoding="utf-8"), object_pairs_hook=_unique_categories)
            errors += tree_drift(snapshot, tree_paths(tree))
    except OSError as error:
        sys.stderr.write(f"error: {error}\n")
        return 3
    except (ValueError, csv.Error, yaml.YAMLError) as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    if errors:
        sys.stderr.writelines(f"error: {error}\n" for error in errors)
        return 1
    if args.sssom:
        return write_result(draft_sssom(review))
    products = len({row.product for row in review})
    return write_result(f"Checked {products} product type dispositions in {TABLE}.\n")


if __name__ == "__main__":
    sys.exit(main())
