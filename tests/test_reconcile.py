import json
import threading
import urllib.error
import urllib.request
from typing import TYPE_CHECKING
from urllib.parse import urlencode

import pytest
from conftest import ROOT, Schemes, built

from r9lab_vocabulary import reconcile, scheme
from r9lab_vocabulary.reconcile import SCORES

if TYPE_CHECKING:
    from collections.abc import Iterator

MATERIALS = scheme.BASE + "materials/"
COMPONENTS = scheme.BASE + "components/"


@pytest.fixture(scope="module")
def index() -> reconcile.Index:
    """The real vocabulary and tag file, as `serve` loads them from a checkout."""
    return reconcile.load(None, ROOT / "mappings" / "r9lab-tags.sssom.tsv")


def ask(index: reconcile.Index, query: str, **kw: object) -> list[dict]:
    return reconcile.reconcile(index, {"q0": {"query": query, **kw}})["q0"]["result"]


@pytest.mark.parametrize(
    ("tag", "concept"),
    [
        ("palstic", MATERIALS + "m0020"),
        ("electrical componets", COMPONENTS + "c0007"),
        ("trasformer", COMPONENTS + "c0013"),
    ],
)
def test_misspellings_resolve_to_their_concept(index: reconcile.Index, tag: str, concept: str):
    top = ask(index, tag)[0]
    assert top["id"] == concept
    assert top["score"] < SCORES["prefLabel"]


@pytest.mark.parametrize(("word", "generic"), [("steel", "m0002"), ("plastic", "m0020")])
def test_an_ambiguous_word_offers_the_generic_concept_without_matching(index: reconcile.Index, word: str, generic: str):
    result = ask(index, word, limit=10)
    assert result[0]["id"] == MATERIALS + generic
    assert not any(c["match"] for c in result)


def test_a_label_two_schemes_share_matches_only_within_a_type(index: reconcile.Index):
    assert not any(c["match"] for c in ask(index, "ferrous metal"))
    assert ask(index, "ferrous metal", type=MATERIALS)[0]["match"]


def test_a_hidden_label_scores_below_a_preferred_label(index: reconcile.Index):
    pref, hidden = ask(index, "transformer")[0], ask(index, "Trasformer")[0]
    assert pref["id"] == hidden["id"]
    assert pref["score"] > hidden["score"]


@pytest.mark.parametrize("slug", sorted(scheme.load(ROOT / "vocabulary")))
def test_every_label_matches_its_concept_within_its_scheme(index: reconcile.Index, schemes: Schemes, slug: str):
    s = schemes[slug]
    for cid, c in s.concepts.items():
        if c.get("deprecated"):
            assert not ask(index, s.iri + cid)
            continue
        top = ask(index, c["label"].upper(), type=[s.iri])[0]
        assert (top["id"], top["score"], top["match"]) == (s.iri + cid, 100, True), c["label"]
        assert top["type"] == [{"id": s.iri, "name": s.meta["title"]}]


def test_a_near_spelling_is_offered_but_never_matched(index: reconcile.Index):
    result = ask(index, "aluminum")
    assert result
    assert all(c["score"] <= reconcile.FUZZY and not c["match"] for c in result)


def test_type_and_limit_cut_the_candidates(index: reconcile.Index):
    assert all(c["type"][0]["id"] == COMPONENTS for c in ask(index, "circuit board", type=COMPONENTS))
    assert len(ask(index, "circuit board", limit=1)) == 1
    assert not ask(index, "circuit board", type=MATERIALS)


def test_a_query_without_text_has_no_candidates(index: reconcile.Index):
    batch = {"a": {"properties": [{"pid": "p", "v": "x"}]}, "b": {"query": "  "}, "c": "steel"}
    assert reconcile.reconcile(index, batch) == {"a": {"result": []}, "b": {"result": []}, "c": {"result": []}}


@pytest.mark.parametrize("bad", [{"type": [{"id": MATERIALS}]}, {"type": 3}, {"limit": "two"}, {"limit": -1}])
def test_a_malformed_type_or_limit_is_ignored_not_fatal(index: reconcile.Index, bad: dict):
    assert ask(index, "steel", **bad)


def test_a_release_graph_indexes_as_the_source_does(index: reconcile.Index):
    graph = ROOT / "dist" / "r9lab-vocabulary.ttl"
    release = built(lambda: reconcile.load(graph, ROOT / "mappings" / "r9lab-tags.sssom.tsv"))
    assert (release.concepts, release.types) == (index.concepts, index.types)
    assert {k: sorted(v) for k, v in release.labels.items()} == {k: sorted(v) for k, v in index.labels.items()}


@pytest.fixture(scope="module")
def url(index: reconcile.Index) -> Iterator[str]:
    server = reconcile.ThreadingHTTPServer(("127.0.0.1", 0), reconcile.handler(index))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()


def fetch(url: str, data: bytes | None = None) -> tuple[dict, dict]:
    with urllib.request.urlopen(url, data) as r:  # noqa: S310 - a local test server
        return json.load(r), dict(r.headers)


def test_get_without_queries_returns_the_manifest(url: str, schemes: Schemes):
    body, headers = fetch(url)
    assert headers["Access-Control-Allow-Origin"] == "*"
    assert body["versions"] == ["0.2"]
    assert {t["id"] for t in body["defaultTypes"]} == {s.iri for s in schemes.values()}


def test_post_and_get_answer_a_batch_the_same(url: str):
    queries = json.dumps({"q0": {"query": "palstic"}, "q1": {"query": "steel", "type": MATERIALS, "limit": 1}})
    posted, _ = fetch(url, urlencode({"queries": queries}).encode())
    got, _ = fetch(url + "?" + urlencode({"queries": queries}))
    assert posted == got
    assert posted["q0"]["result"][0]["match"]
    assert len(posted["q1"]["result"]) == 1


@pytest.mark.parametrize("queries", ["{not json", "[1]"])
def test_a_malformed_batch_is_a_400(url: str, queries: str):
    with pytest.raises(urllib.error.HTTPError) as e:
        fetch(url, urlencode({"queries": queries}).encode())
    e.value.close()
    assert e.value.code == 400
