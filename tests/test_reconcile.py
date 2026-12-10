import contextlib
import http.client
import json
import socket
import threading
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Never
from urllib.parse import quote, urlencode, urlsplit

import pytest
import reconcile_accuracy
from conftest import ROOT, Schemes, built

from r9lab_vocabulary import export, reconcile, scheme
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
    server = reconcile.Server(("127.0.0.1", 0), reconcile.handler(index))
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
    queries = json.dumps(
        {"q0": {"query": "palstic", "type": MATERIALS}, "q1": {"query": "steel", "type": MATERIALS, "limit": 1}}
    )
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
        reconcile, "Server", lambda address, _: bound.append(address) or contextlib.nullcontext(_Stop())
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

    monkeypatch.setattr(reconcile, "Server", unavailable)
    assert reconcile.main(["serve", "--no-tags"]) == 3
    assert "cannot serve on 127.0.0.1" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("variant", "label"),
    [("PC/ABS", "pc+abs"), ("Acrylic, PMMA", "acrylic (pmma)"), ("\uff30\uff23", "pc"), ("Cafe\u0301", "Caf\u00e9")],
)
def test_punctuation_width_and_accents_fold_away(variant: str, label: str):
    assert reconcile.norm(variant) == reconcile.norm(label)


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


PRODUCTS = scheme.BASE + "products/"


@pytest.mark.parametrize("word", ["palstic", "graphics card", "remote control", "speaker", "transformer"])
def test_a_query_without_a_type_never_auto_matches(index: reconcile.Index, word: str):
    assert ask(index, word)
    assert not any(c["match"] for c in ask(index, word))
    assert not any(c["match"] for c in ask(index, word, type=[]))


def test_untyped_queries_never_auto_match_in_either_reference_set(index: reconcile.Index):
    outcomes = [*reconcile_accuracy.leave_one_out(index), *reconcile_accuracy.babbitt(index)]
    assert not any(c["match"] for o in outcomes for c in o.result)


def test_preview_shows_label_definition_scheme_and_broader(index: reconcile.Index):
    page = reconcile.preview(index, PRODUCTS + "p0036")
    assert page is not None
    for text in ("desktop computer", "Personal computer made to stay at one desk", "computing equipment"):
        assert text in page
    assert index.types[PRODUCTS] in page
    assert reconcile.preview(index, PRODUCTS + "p9999") is None


def test_preview_escapes_concept_text():
    iri = scheme.BASE + "materials/x"
    index = reconcile.Index(
        concepts={iri: {"id": iri, "name": "<script>", "description": "a & b", "type": [{"id": "s", "name": "<i>"}]}}
    )
    page = reconcile.preview(index, iri)
    assert page is not None
    assert "<script>" not in page
    assert "&lt;script&gt;" in page
    assert "a &amp; b" in page
    assert "&lt;i&gt;" in page


def test_preview_endpoint_serves_html_with_cors(url: str):
    manifest, _ = fetch(url)
    concept = COMPONENTS + "c0013"
    preview_url = manifest["preview"]["url"].replace("{{id}}", quote(concept, safe=""))
    request = urllib.request.Request(preview_url)  # noqa: S310 - a local test server
    with urllib.request.urlopen(request) as r:  # noqa: S310
        assert r.headers.get_content_type() == "text/html"
        assert r.headers["Access-Control-Allow-Origin"] == "*"
        assert "transformer" in r.read().decode()
    assert status(url + "preview?" + urlencode({"id": COMPONENTS + "c9999"})) == 404
    assert status(url + "preview") == 400


def test_preview_page_cannot_run_scripts_or_be_sniffed(url: str):
    preview_url = url + "preview?" + urlencode({"id": COMPONENTS + "c0013"})
    with urllib.request.urlopen(preview_url) as r:  # noqa: S310 - a local test server
        policy = r.headers["Content-Security-Policy"]
        assert "default-src 'none'" in policy
        assert "script-src" not in policy
        # OpenRefine shows the page in an iframe, so nothing may forbid framing.
        assert "frame-ancestors" not in policy
        assert r.headers["X-Frame-Options"] is None
        assert r.headers["X-Content-Type-Options"] == "nosniff"
    with urllib.request.urlopen(url) as r:  # noqa: S310
        assert r.headers["X-Content-Type-Options"] == "nosniff"


PUBLIC = "https://vocab.example.org"


@pytest.fixture(scope="module")
def public_url(index: reconcile.Index) -> Iterator[str]:
    server = reconcile.Server(("127.0.0.1", 0), reconcile.handler(index, public_url=PUBLIC))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Host": "evil.example"},
        {"X-Forwarded-Proto": "http", "X-Forwarded-Host": "evil.example"},
        {"Forwarded": "proto=http;host=evil.example"},
    ],
)
def test_a_public_url_fixes_the_service_urls_whatever_the_client_sends(public_url: str, headers: dict[str, str]):
    body, _ = fetch(public_url, headers=headers)
    assert body["suggest"]["entity"]["service_url"] == PUBLIC
    assert body["preview"]["url"] == PUBLIC + "/preview?id={{id}}"


def test_forwarded_headers_are_ignored_without_a_public_url(url: str):
    body, _ = fetch(url, headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "evil.example"})
    assert body["suggest"]["entity"]["service_url"] == url.rstrip("/")
    assert body["preview"]["url"].startswith(url)


def test_serve_passes_the_public_url_on(monkeypatch: pytest.MonkeyPatch):
    handlers = []
    monkeypatch.setattr(reconcile, "load", lambda *_: reconcile.Index())
    monkeypatch.setattr(
        reconcile, "Server", lambda _, handler: handlers.append(handler.public_url) or contextlib.nullcontext(_Stop())
    )
    reconcile.main(["serve", "--port", "0"])
    reconcile.main(["serve", "--port", "0", "--public-url", PUBLIC + "/"])
    assert handlers == [None, PUBLIC]


@pytest.mark.parametrize(
    "bad", ["vocab.example.org", "ftp://vocab.example.org", "https://", "https://a/sub", "https://a/?q", "https://a/#f"]
)
def test_serve_refuses_a_public_url_it_cannot_serve(
    bad: str, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(reconcile, "load", lambda *_: reconcile.Index())
    monkeypatch.setattr(reconcile, "Server", lambda *_: contextlib.nullcontext(_Stop()))
    with pytest.raises(SystemExit) as e:
        reconcile.main(["serve", "--public-url", bad])
    assert e.value.code == 2
    assert "--public-url: must be" in capsys.readouterr().err


def test_a_silent_client_is_dropped(index: reconcile.Index):
    handler = reconcile.handler(index)
    assert handler.timeout == reconcile.TIMEOUT
    handler.timeout = 0.2
    server = reconcile.Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # A request line with no end, and a POST whose body never comes.
        for sent in (
            b"GET / HTTP/1.1\r\n",
            b"POST / HTTP/1.1\r\nContent-Type: "
            + reconcile.FORM_CONTENT_TYPE.encode()
            + b"\r\nContent-Length: 10\r\n\r\nqueri",
        ):
            with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as client:
                client.sendall(sent)
                assert client.recv(1024) == b""  # closed by the server, not timed out here
    finally:
        server.shutdown()
        server.server_close()


# Shapes the Reconciliation Service API 0.2 (W3C Entity Reconciliation Community Group final report,
# 10 April 2023) requires: the manifest (section 3.1, schema A.1), CORS on every endpoint (3.3),
# candidates (4.2, A.3), preview metadata (5.1) and entity suggestions (6.3, A.4).
def test_the_endpoint_conforms_to_the_0_2_shapes(url: str):
    manifest, headers = fetch(url)
    assert {"versions", "name", "identifierSpace", "schemaSpace"} <= manifest.keys()
    assert "0.2" in manifest["versions"]
    assert all(isinstance(manifest[k], str) for k in ("name", "identifierSpace", "schemaSpace", "documentation"))
    types = manifest["defaultTypes"]
    assert all(set(t) == {"id", "name"} and all(isinstance(v, str) for v in t.values()) for t in types)
    assert len({t["id"] for t in types}) == len(types)
    preview = manifest["preview"]
    assert "{{id}}" in preview["url"]
    assert all(type(preview[k]) is int and preview[k] > 0 for k in ("width", "height"))
    entity = manifest["suggest"]["entity"]
    assert all(isinstance(entity[k], str) for k in ("service_url", "service_path"))

    queries = {"q0": {"query": "steel", "type": MATERIALS}, "q1": {"query": "transformer"}, "q2": {"query": "zzzz"}}
    batch, batch_headers = fetch(url, urlencode({"queries": json.dumps(queries)}).encode())
    assert batch.keys() == queries.keys()
    candidates = [c for answer in batch.values() for c in answer["result"]]
    assert candidates
    assert batch["q2"] == {"result": []}
    for c in candidates:
        assert isinstance(c["id"], str)
        assert isinstance(c["name"], str)
        assert type(c["score"]) in {int, float}
        assert type(c["match"]) is bool
        assert all(isinstance(t["id"], str) and isinstance(t["name"], str) for t in c["type"])
        assert len({f["id"] for f in c["features"]}) == len(c["features"])
        assert all(type(f["value"]) in {int, float, bool} for f in c["features"])
    for answer in batch.values():
        scores = [c["score"] for c in answer["result"]]
        assert scores == sorted(scores, reverse=True)

    suggest_url = entity["service_url"] + entity["service_path"] + "?" + urlencode({"prefix": "alu"})
    suggestions, suggest_headers = fetch(suggest_url)
    assert suggestions["result"]
    for s in suggestions["result"]:
        assert isinstance(s["id"], str)
        assert isinstance(s["name"], str)
        assert all(isinstance(t, str) or {"id", "name"} <= t.keys() for t in s["notable"])
    for h in (headers, batch_headers, suggest_headers):
        assert h["Access-Control-Allow-Origin"] == "*"
