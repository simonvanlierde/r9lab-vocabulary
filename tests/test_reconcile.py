import contextlib
import http.client
import json
import shutil
import threading
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Never
from urllib.parse import urlencode, urlsplit

import pytest
import reconcile_accuracy
from conftest import ROOT, Schemes, built
from test_aliases import row, side_file

from r9lab_vocabulary import export, reconcile, scheme
from r9lab_vocabulary.norm import norm
from r9lab_vocabulary.reconcile import SCORES

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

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


def test_vocabulary_crosswalk_cannot_be_used_as_release_tags():
    dist = ROOT / "dist"
    with pytest.raises(ValueError, match="mapping_set_id"):
        built(lambda: reconcile.load(dist / "r9lab-vocabulary.ttl", dist / "r9lab-vocabulary.sssom.tsv"))


def test_release_files_must_share_a_version(
    tmp_path: Path, schemes: Schemes, index: reconcile.Index, capsys: pytest.CaptureFixture
):
    graph = tmp_path / "vocabulary.ttl"
    tags = ROOT / "mappings" / "r9lab-tags.sssom.tsv"
    export.to_graph(schemes, export.About(index.version)).serialize(graph, format="turtle")
    assert reconcile.load(graph, tags).version == index.version
    export.to_graph(schemes, export.About("older")).serialize(graph, format="turtle")
    with pytest.raises(ValueError, match="mapping_set_version"):
        reconcile.load(graph, tags)
    assert reconcile.main(["serve", "--graph", str(graph), "--tags", str(tags)]) == 2
    assert "older" in capsys.readouterr().err


def test_metadata_only_graph_is_refused(tmp_path: Path, index: reconcile.Index):
    graph = tmp_path / "vocabulary.ttl"
    graph.write_text(f'<{scheme.BASE}> <{reconcile.OWL.versionInfo}> "{index.version}" .')
    with pytest.raises(ValueError, match="live concept"):
        reconcile.load(graph, None)


@pytest.fixture(scope="module")
def url(index: reconcile.Index) -> Iterator[str]:
    server = reconcile.ThreadingHTTPServer(("127.0.0.1", 0), reconcile.handler(index))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()


def fetch(url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[dict, dict]:
    request = urllib.request.Request(url, data, headers or {})  # noqa: S310 - a local test server
    with urllib.request.urlopen(request) as r:  # noqa: S310
        return json.load(r), dict(r.headers)


def status(url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> int:
    with pytest.raises(urllib.error.HTTPError) as e:
        fetch(url, data, headers)
    e.value.close()
    return e.value.code


def test_get_without_queries_returns_the_manifest(url: str, schemes: Schemes):
    body, headers = fetch(url)
    assert headers["Access-Control-Allow-Origin"] == "*"
    assert body["versions"] == ["0.2"]
    assert {t["id"] for t in body["defaultTypes"]} == {s.iri for s in schemes.values()}
    assert url.rstrip("/") + body["suggest"]["entity"]["service_path"] == url + "suggest/entity"
    assert body["suggest"]["entity"]["service_url"] == url.rstrip("/")


def test_suggest_answers_the_prefix_openrefine_sends(url: str):
    body, headers = fetch(url + "suggest/entity?" + urlencode({"prefix": "trasf"}))
    assert headers["Access-Control-Allow-Origin"] == "*"
    assert body["result"][0]["id"] == COMPONENTS + "c0013"
    assert status(url + "suggest/entity") == 400
    assert status(url + "suggest/entity?prefix=a&cursor=%C2%B2") == 400


def test_suggest_accepts_an_exact_iri_with_type_and_cursor(url: str):
    concept = COMPONENTS + "c0013"
    endpoint = url + "suggest/entity?"
    for type_, cursor, ids in [(COMPONENTS, 0, [concept]), (MATERIALS, 0, []), (COMPONENTS, 1, [])]:
        body, _ = fetch(endpoint + urlencode({"prefix": concept, "type": type_, "cursor": cursor}))
        assert [hit["id"] for hit in body["result"]] == ids


def test_get_fields_can_be_present_and_empty(url: str):
    assert status(url + "?queries=") == 400
    assert fetch(url + "suggest/entity?prefix=")[0] == {"result": []}
    assert status(url + "suggest/entity?prefix=a&cursor=") == 400


def test_query_text_is_private_in_access_logs(url: str, capsys: pytest.CaptureFixture):
    fetch(url + "suggest/entity?prefix=trasformer")
    assert "trasformer" not in capsys.readouterr().err


def test_post_and_get_answer_a_batch_the_same(url: str):
    queries = json.dumps({"q0": {"query": "palstic"}, "q1": {"query": "steel", "type": MATERIALS, "limit": 1}})
    posted, _ = fetch(url, urlencode({"queries": queries}).encode())
    got, _ = fetch(url + "?" + urlencode({"queries": queries}))
    assert posted == got
    assert posted["q0"]["result"][0]["match"]
    assert len(posted["q1"]["result"]) == 1


@pytest.mark.parametrize("queries", ["", "{not json", "[1]", '{"q0":"steel"}', '{"q0":{"query":"steel","limit":NaN}}'])
def test_a_malformed_batch_is_a_400(url: str, queries: str):
    assert status(url, urlencode({"queries": queries}).encode()) == 400


def test_post_needs_a_batch(url: str):
    assert status(url, b"") == 400
    assert status(url, b"{}", {"Content-Type": "application/json"}) == 415


def test_a_body_too_large_is_refused_before_upload(url: str):
    # The server refuses before reading the body, so send just the size header.
    with contextlib.closing(http.client.HTTPConnection(urlsplit(url).netloc, timeout=10)) as conn:
        conn.putrequest("POST", "/")
        conn.putheader("Content-Length", str(reconcile.MAX_BODY + 1))
        conn.endheaders()
        assert conn.getresponse().status == 413


def test_a_body_that_is_not_utf8_is_refused(url: str):
    assert status(url, b"queries=\xff") == 400
    assert status(url, b"queries=%FF") == 400


def test_concurrent_batches_get_their_own_answers(url: str):
    words = ["palstic", "steel", "transformer", "copper", "trasformer", "battery"] * 4
    answers: dict[int, str] = {}

    def one(i: int) -> None:
        body, _ = fetch(url, urlencode({"queries": json.dumps({"q": {"query": words[i]}})}).encode())
        answers[i] = body["q"]["result"][0]["id"]

    threads = [threading.Thread(target=one, args=(i,)) for i in range(len(words))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    index = reconcile.load(None, ROOT / "mappings" / "r9lab-tags.sssom.tsv")
    assert answers == {i: ask(index, w)[0]["id"] for i, w in enumerate(words)}


def test_serve_binds_to_localhost_by_default(monkeypatch: pytest.MonkeyPatch):
    bound = []
    monkeypatch.setattr(reconcile, "load", lambda *_: reconcile.Index())
    monkeypatch.setattr(
        reconcile, "ThreadingHTTPServer", lambda address, _: bound.append(address) or contextlib.nullcontext(_Stop())
    )
    reconcile.main(["serve", "--port", "0"])
    assert bound == [("127.0.0.1", 0)]


class _Stop:
    server_port = 0

    def serve_forever(self) -> None:
        raise KeyboardInterrupt


def test_serve_reports_a_bind_error(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture):
    def unavailable(*_args: object) -> Never:
        msg = "address unavailable"
        raise OSError(msg)

    monkeypatch.setattr(reconcile, "ThreadingHTTPServer", unavailable)
    assert reconcile.main(["serve", "--no-tags"]) == 3
    assert "cannot serve on 127.0.0.1" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("variant", "label"),
    [
        ("PC/ABS", "pc+abs"),
        ("Acrylic, PMMA", "acrylic (pmma)"),
        ("\uff30\uff23", "pc"),
        ("Cafe\u0301", "Caf\u00e9"),
        ("Föhn", "fohn"),
        ("électronique", "electronique"),
        ("ネコ", "ねこ"),
        ("ｶﾗｽ", "からす"),
        ("ハ\u309aン", "ぱん"),
    ],
)
def test_punctuation_width_accents_and_kana_fold_away(variant: str, label: str):
    assert norm(variant) == norm(label)


@pytest.mark.parametrize(("a", "b"), [("ガラス", "カラス"), ("パン", "ハン"), ("cables", "cable"), ("glas", "gla")])
def test_voicing_marks_and_plurals_stay_apart(a: str, b: str):
    assert norm(a) != norm(b)


# Each script's expected fold, pinned: accents go only from Latin letters; every other script keeps its marks.
SCRIPT_FOLDS = [
    ("Föhn", "fohn"),
    ("électronique", "electronique"),
    ("Cafe\u0301", "cafe"),
    ("año", "ano"),
    ("Œuvre", "œuvre"),
    ("Мой", "мой"),
    ("мои", "мои"),
    ("Άλφα", "άλφα"),
    ("\u0915\u094d\u0937\u0947\u0924\u094d\u0930", "\u0915\u094d\u0937\u0947\u0924\u094d\u0930"),
    ("\u095b\u092e\u0940\u0928", "\u091c\u093c\u092e\u0940\u0928"),
    ("\u0e44\u0e21\u0e49", "\u0e44\u0e21\u0e49"),
    ("\u0e44\u0e21", "\u0e44\u0e21"),
    ("ガラス", "がらす"),
    ("ハ\u309aン", "ぱん"),
    ("ハ\u309cン", "ぱん"),
    ("ハ\uff9fン", "ぱん"),
    ("カ\u309bラス", "がらす"),
]


@pytest.mark.parametrize(("text", "folded"), SCRIPT_FOLDS)
def test_each_script_folds_to_its_pinned_form(text: str, folded: str):
    assert norm(text) == folded


def test_a_boolean_limit_is_not_a_number(index: reconcile.Index):
    assert len(ask(index, "battery", limit=True)) == len(ask(index, "battery"))


def test_suggest_finds_concepts_by_the_start_of_any_label(index: reconcile.Index):
    found = reconcile.suggest(index, "Alumin")["result"]
    assert found[0]["id"] == MATERIALS + "m0007"
    assert all({"id", "name", "notable"} <= c.keys() for c in found)
    assert all(c["notable"][0]["id"] == COMPONENTS for c in reconcile.suggest(index, "board", COMPONENTS)["result"])
    first, second = reconcile.suggest(index, "a")["result"], reconcile.suggest(index, "a", cursor=10)["result"]
    assert len(first) == reconcile.SUGGEST_LIMIT
    assert not {c["id"] for c in first} & {c["id"] for c in second}


def test_typed_auto_matches_agree_with_the_reference_mappings(index: reconcile.Index):
    outcomes = [*reconcile_accuracy.leave_one_out(index, reconcile_accuracy.TYPES)]
    outcomes += reconcile_accuracy.babbitt(index, reconcile_accuracy.TYPES)
    assert [o.name for o in outcomes if o.false_match] == []


def test_accepted_aliases_in_the_side_files_find_their_concept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    shutil.copytree(ROOT / "vocabulary", tmp_path / "vocabulary")
    side = tmp_path / "vocabulary" / "aliases"
    side_file(side, "curated", "en", [row("components:c0001", "accu pack")])
    nl = [row("components:c0001", "batterij", kind="pref", lang="nl"), row("components:c0001", "accu", lang="nl")]
    side_file(side, "curated", "nl", nl)
    monkeypatch.chdir(tmp_path)
    index = reconcile.load(None, None)
    for query in ("accu pack", "Batterij", "accu"):
        top = ask(index, query, type=COMPONENTS)[0]
        assert (top["id"], top["match"], top["name"]) == (COMPONENTS + "c0001", True, "battery"), query
