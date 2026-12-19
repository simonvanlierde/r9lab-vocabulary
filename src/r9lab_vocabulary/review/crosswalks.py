"""Prepare blind cards and a separate verdict log from a draft crosswalk."""

from __future__ import annotations

import csv
import os
from pathlib import Path

from r9lab_vocabulary import curate, dpp, ifixit, ords, scheme

ORDS, IFIXIT, CIRPASS = "ords", "ifixit", "cirpass"
CHOICES = (ORDS, IFIXIT, CIRPASS)
CONTEXTUAL = "contextual"
ORDS_REFERENCE = "https://standard.openrepair.org/standard.html#product-category-values"


def log_path(root: Path, crosswalk: str | None) -> Path:
    """Locate the active review log."""
    return root / (Path("mappings") / f".{crosswalk}-reviews.tsv" if crosswalk else curate.REVIEWS)


def load(root: Path, crosswalk: str) -> list[dict[str, str]]:
    """Read positive proposals and initialize their local verdict log."""
    if crosswalk not in CHOICES:
        msg = f"unknown crosswalk {crosswalk!r}"
        raise ValueError(msg)
    schemes = scheme.load(root / "vocabulary")
    if crosswalk == ORDS:
        rows = _ords(root, schemes["products"])
    elif crosswalk == IFIXIT:
        rows = _ifixit(root, schemes["products"])
    else:
        rows = _cirpass(root, schemes)
    path = log_path(root, crosswalk)
    try:
        with path.open("x", encoding="utf-8", newline="") as stream:
            csv.writer(stream, delimiter="\t", lineterminator="\n").writerow(curate.REVIEW_COLUMNS)
    except FileExistsError:
        pass
    if not path.stat().st_size or not os.access(path, os.W_OK):
        msg = f"{path} needs a header and must be writable"
        raise ValueError(msg)
    return rows


def _ords(root: Path, products: scheme.Scheme) -> list[dict[str, str]]:
    review, errors = ords.read_review(root / ords.TABLE, ords.product_ids(root / "vocabulary"), ords.category_codes())
    if errors:
        raise ValueError("\n".join(errors))
    return [
        _proposal(
            f"ords-v0.3/products/{product}",
            products.concepts[product],
            f"skos:{relation}Match",
            category,
            f"ORDS v0.3 category {category}",
            ORDS_REFERENCE,
        )
        for category, product, relation, _ in review
        if relation != ords.NO_MATCH
    ]


def _ifixit(root: Path, products: scheme.Scheme) -> list[dict[str, str]]:
    snapshot = ifixit.read_snapshot(root / ifixit.SNAPSHOT)
    review, errors = ifixit.read_review(root / ifixit.TABLE, ords.product_ids(root / "vocabulary"), set(snapshot))
    if errors:
        raise ValueError("\n".join(errors))
    return [
        _proposal(
            f"ifixit/products/{product}",
            products.concepts[product],
            f"skos:{relation}Match",
            category,
            f"iFixit category {snapshot[category]}" + (f", for {brand} products only" if brand else ""),
            ifixit.device_url(category),
        )
        for product, category, relation, brand, _ in review
        if relation != ifixit.NO_MATCH
    ]


def _cirpass(root: Path, schemes: dict[str, scheme.Scheme]) -> list[dict[str, str]]:
    table = root / dpp.CROSSWALK
    if errors := dpp.validate_crosswalk(schemes, table):
        raise ValueError("\n".join(errors))
    rows = []
    with table.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            module, slug, cid, relation, target, _ = (row[column] for column in dpp.COLUMNS)
            if relation != dpp.NO_MATCH:
                predicate = relation if relation == CONTEXTUAL else f"skos:{relation}Match"
                rows.append(
                    _proposal(
                        f"{module}/{slug}/{cid}",
                        schemes[slug].concepts[cid],
                        predicate,
                        target,
                        f"CIRPASS-2 {module}",
                        target,
                    )
                )
    return rows


def _proposal(subject_id: str, subject: dict, predicate: str, target: str, label: str, href: str) -> dict[str, str]:
    return {
        "subject_id": subject_id,
        "subject_label": subject["label"],
        "subject_definition": subject.get("definition", ""),
        "predicate_id": predicate,
        "object_id": target,
        "object_label": label,
        "source_url": href,
        "mapping_justification": "semapv:UnspecifiedMatching",
    }
