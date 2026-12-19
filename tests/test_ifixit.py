from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import pytest
from conftest import ROOT

from r9lab_vocabulary import checks, ifixit, ords

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def products():
    return ords.product_ids(ROOT / "vocabulary")


@pytest.mark.parametrize(
    ("product", "category", "relation"),
    [
        ("p0010", "Video Card", "exact"),
        ("p0016", "Landline Phone", "close"),
        ("p0025", "Tea Kettle", "broad"),
        ("p0007", "Mac Laptop", "narrow"),
        ("p0030", "", "no_match"),
    ],
)
def test_pinned_disposition_needs_its_category_in_the_saved_tree(
    products: set[str], product: str, category: str, relation: str
):
    snapshot = set(ifixit.read_snapshot(ROOT / ifixit.SNAPSHOT))
    review, errors = ifixit.read_review(ROOT / ifixit.TABLE, products, snapshot)
    assert errors == []
    assert (product, category, relation) in {row[:3] for row in review}
    if category:
        _, errors = ifixit.read_review(ROOT / ifixit.TABLE, products, snapshot - {category})
        assert f"iFixit category {category!r} is not in the saved tree" in "\n".join(errors)


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([("p9999", "Mouse", "narrow", "", "Unknown product.")], "product 'p9999' is not a live leaf type"),
        ([("p0012", "Mouse", "related", "", "Unsupported predicate.")], "unknown relation 'related'"),
        ([("p0012", "Mouse", "no_match", "", "Category on a no_match.")], "no_match requires an empty category"),
        ([("p0012", "Mouse", "narrow", "", "")], "needs a review note"),
        ([("p0012", "Mouse", "narrow", "", "One."), ("p0012", "Mouse", "close", "", "Two.")], "duplicate disposition"),
        ([("p0012", "Mouse", "close", "", "One."), ("p0012", "Keyboard", "broad", "", "Two.")], "must all be narrow"),
        ([("p0012", "Mouse", "exact", "", "One."), ("p0012", "Keyboard", "narrow", "", "Two.")], "must all be narrow"),
        (
            [("p0012", "Mouse", "narrow", "", "One."), ("p0012", "", "no_match", "", "Two.")],
            "both candidates and no_match",
        ),
        ([], "missing a disposition for product p0012"),
        ([("p0012", "Mouse", "close", "Apple", "One.")], "brand is allowed only on a narrow row"),
        ([("p0012", "Mouse", "narrow", " ", "One.")], "blank brand"),
        (
            [("p0012", "Mouse", "narrow", "Apple", "One."), ("p0012", "Keyboard", "narrow", "Apple", "Two.")],
            "two narrow rows for brand 'apple'",
        ),
        (
            [("p0012", "Mouse", "narrow", "Apple", "One."), ("p0012", "Keyboard", "narrow", "apple", "Two.")],
            "two narrow rows for brand 'apple'",
        ),
        (
            [
                ("p0012", "Mouse", "narrow", "", "One."),
                ("p0012", "Keyboard", "narrow", "", "Two."),
                ("p0012", "Lighting", "narrow", "Apple", "Three."),
            ],
            "at most one narrow row without a brand",
        ),
    ],
)
def test_ifixit_rejects_invalid_disposition(tmp_path: Path, rows: list[tuple[str, ...]], expected: str):
    path = tmp_path / "test.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(ifixit.COLUMNS)
        writer.writerows(rows)
    _, errors = ifixit.read_review(path, {"p0012"}, {"Mouse", "Keyboard", "Lighting"})
    assert any(expected in error for error in errors)


def test_ifixit_reports_a_saved_category_no_row_names(tmp_path: Path):
    path = tmp_path / "test.csv"
    path.write_text(",".join(ifixit.COLUMNS) + "\np0012,Mouse,narrow,,One.\n", encoding="utf-8")
    _, errors = ifixit.read_review(path, {"p0012"}, {"Mouse", "Keyboard"})
    assert errors == [f"{path}: saved iFixit category 'Keyboard' is named by no row"]


@pytest.mark.parametrize("category", ["", " "])
def test_positive_disposition_requires_a_category(tmp_path: Path, category: str):
    path = tmp_path / "test.csv"
    path.write_text(",".join(ifixit.COLUMNS) + f"\np0012,{category},exact,,One.\n", encoding="utf-8")
    _, errors = ifixit.read_review(path, {"p0012"}, {category})
    assert any("requires a category" in error for error in errors)


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ("Mouse\tComputer Hardware / Mouse\textra\n", "expected 2 fields"),
        ("Mouse\tComputer Hardware / Mouse\nMouse\tMac / Mouse\n", "duplicate category 'Mouse'"),
        ("Mouse\tComputer Hardware / Keyboard\n", "does not end in 'Mouse'"),
        ("\t\n", "blank"),
        (" \tComputer Hardware /  \n", "blank"),
        ("Mouse\t / Mouse\n", "blank"),
    ],
)
def test_ifixit_rejects_an_invalid_saved_path(tmp_path: Path, rows: str, expected: str):
    path = tmp_path / "paths.tsv"
    path.write_text("category\tpath\n" + rows, encoding="utf-8")
    with pytest.raises(ValueError, match=expected):
        ifixit.read_snapshot(path)


def test_a_fresh_tree_reports_removed_and_moved_categories():
    tree = {"Computer Hardware": {"Keyboard": None}, "Mouse": {"Other Mouse": None}}
    paths = ifixit.tree_paths(tree)
    assert paths["Other Mouse"] == "Mouse / Other Mouse"
    snapshot = {"Keyboard": "Computer Hardware / Keyboard", "Mouse": "Computer Hardware / Mouse", "Gone": "Gone"}
    assert ifixit.tree_drift(snapshot, paths) == [
        "iFixit category 'Gone' no longer exists",
        "iFixit category 'Mouse' moved from 'Computer Hardware / Mouse' to 'Mouse'",
    ]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("null", "category tree"),
        ("[]", "category tree"),
        ('{"Mouse": ["Keyboard"]}', "invalid children for category 'Mouse'"),
        ('{"Mouse": false}', "invalid children for category 'Mouse'"),
        ('{"Mouse": ""}', "invalid children for category 'Mouse'"),
        ('{" ": null}', "blank"),
        ('{"Mouse": null, "Mouse": {}}', "duplicate category 'Mouse'"),
        ('{"Mouse": null, "Hardware": {"Mouse": null}}', "duplicate category 'Mouse'"),
    ],
)
def test_tree_check_reports_invalid_download(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], raw: str, message: str
):
    path = tmp_path / "tree.json"
    path.write_text(raw, encoding="utf-8")
    assert ifixit.main(["--tree", str(path)]) == 1
    assert message in capsys.readouterr().err


def test_tree_accepts_empty_children():
    assert ifixit.tree_paths({"Mouse": None, "Keyboard": {}, "Hardware": []}) == {
        "Mouse": "Mouse",
        "Keyboard": "Keyboard",
        "Hardware": "Hardware",
    }


def test_device_title_stays_in_one_url_segment():
    assert ifixit.device_url("A/B #1? 50%") == f"{ifixit.DEVICE_URL}A%2FB_%231%3F_50%25"


@pytest.mark.parametrize(
    ("product", "brand", "category"),
    [
        ("p0007", "Apple", "Mac Laptop"),
        ("p0007", "Lenovo", "PC Laptop"),
        ("p0007", None, "PC Laptop"),
        ("p0036", "Apple", "Mac Desktop"),
        ("p0036", "Dell", "PC Desktop"),
        ("p0012", "Apple", "Apple Mouse"),
        ("p0013", "Apple", "Apple Keyboard"),
        ("p0012", "Logitech", "Mouse"),
    ],
)
def test_brand_column_picks_one_narrow_row(products: set[str], product: str, brand: str | None, category: str):
    review, errors = ifixit.read_review(
        ROOT / ifixit.TABLE, products, set(ifixit.read_snapshot(ROOT / ifixit.SNAPSHOT))
    )
    assert errors == []
    rows = [row for row in review if row.product == product]
    picked = [row for row in rows if row.brand == brand] or [row for row in rows if not row.brand]
    assert [row.category for row in picked] == [category]


def test_ifixit_draft_sssom_preserves_the_proposed_links(tmp_path: Path, products: set[str]):
    snapshot = ifixit.read_snapshot(ROOT / ifixit.SNAPSHOT)
    review, errors = ifixit.read_review(ROOT / ifixit.TABLE, products, set(snapshot))
    assert errors == []
    path = tmp_path / "draft.sssom.tsv"
    path.write_text(ifixit.draft_sssom(review), encoding="utf-8")

    metadata, rows = checks.read_sssom(path)
    assert "Draft" in metadata["mapping_set_title"]
    prefix = metadata["curie_map"]["ifixit-device"]
    rows = list(rows)
    assert [(row["subject_id"], row["object_label"]) for row in rows] == [
        (f"products:{row.product}", row.category) for row in review if row.relation != ifixit.NO_MATCH
    ]
    for row in rows:
        assert prefix + row["object_id"].removeprefix("ifixit-device:") == ifixit.device_url(row["object_label"])
    mac = next(row for row in rows if row["object_label"] == "Mac Laptop")
    assert mac["predicate_id"] == "skos:narrowMatch"
    assert mac["comment"].startswith("Only for brand Apple. ")
