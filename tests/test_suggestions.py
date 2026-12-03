"""The suggested process links in suggestions/: unreviewed, on live concepts, each with a provenance row."""

import csv

from conftest import ROOT, Schemes, built

from r9lab_vocabulary import checks, pipeline, scheme

SSSOM = ROOT / "suggestions/processes.sssom.tsv"
PROVENANCE = ROOT / "suggestions/processes-provenance.csv"
PREDICATES = {f"skos:{r}Match" for r in scheme.RELATIONS}


def _rows() -> list[dict[str, str]]:
    return list(checks.read_sssom(SSSOM)[1])


def test_suggestions_are_unreviewed_proposals_on_live_process_concepts(schemes: Schemes):
    meta, reader = checks.read_sssom(SSSOM)
    rows = list(reader)
    assert rows
    assert "reviewer_id" not in (reader.fieldnames or [])
    processes = schemes["processes"].concepts
    seen = set()
    for r in rows:
        cid = r["subject_id"].removeprefix("processes:")
        assert cid in processes, r
        assert not processes[cid].get("deprecated"), r
        assert r["subject_label"] == processes[cid]["label"], r
        assert r["predicate_id"] in PREDICATES, r
        assert r["object_id"].partition(":")[0] in meta["curie_map"], r
        assert r["mapping_justification"] == "semapv:LLMBasedMatching", r
        assert (r["subject_id"], r["object_id"]) not in seen, r
        seen.add((r["subject_id"], r["object_id"]))


def test_suggestion_prefixes_expand_as_the_build_does(schemes: Schemes):
    curie_map = checks.read_sssom(SSSOM)[0]["curie_map"]
    assert curie_map["processes"] == schemes["processes"].iri
    for prefix in curie_map.keys() & scheme.PREFIXES.keys():
        assert curie_map[prefix] == scheme.PREFIXES[prefix], prefix


def test_no_suggestion_is_a_mapping_yet(schemes: Schemes):
    # A person promotes a suggestion into `mappings`; until then the draft scheme has none.
    assert not [cid for cid, c in schemes["processes"].concepts.items() if c.get("mappings")]


def test_every_suggested_target_has_one_provenance_row_with_the_label_seen():
    with PROVENANCE.open(encoding="utf-8", newline="") as f:
        provenance = [r for r in csv.DictReader(f) if r["fetched_url"] and r["fetched_date"]]
    rows = _rows()
    assert sorted(p["object_id"] for p in provenance) == sorted({r["object_id"] for r in rows})
    seen = {p["object_id"]: p["label_seen"] for p in provenance}
    assert [r["object_id"] for r in rows if r["object_label"] != seen[r["object_id"]]] == []


def test_suggested_pmdco_ids_are_in_the_pinned_pmdco():
    known = built(pipeline.known_codes)["pmdco"]
    missing = {r["object_id"] for r in _rows() if r["object_id"].startswith("pmdco:")} - {f"pmdco:{c}" for c in known}
    assert not missing
