"""The concept pages `r9lab-vocabulary site` writes, on the golden fixture."""

from __future__ import annotations

import json
import re
import shutil
from datetime import date
from typing import TYPE_CHECKING

import pytest
from conftest import ROOT
from rdflib import SKOS, Graph, Literal, URIRef
from test_aliases import CONCEPTS, row, side_file

from r9lab_vocabulary import export, pages, pipeline, scheme

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

GOLDEN = ROOT / "tests" / "fixtures" / "golden"
TOOLS = "https://w3id.org/r9lab/vocabulary/tools/"


def golden() -> Graph:
    authors, landing = pipeline.citation(GOLDEN / "CITATION.cff")
    about = export.About("1.0.0", list(authors), landing, date(2026, 2, 1), authors)
    return export.to_graph(scheme.load(GOLDEN / "vocabulary"), about)


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    g = golden()
    g.add((URIRef(TOOLS + "t02"), SKOS.altLabel, Literal("schroevendraaier", lang="nl")))
    g.add((URIRef(TOOLS + "t02"), SKOS.hiddenLabel, Literal("scrwedriver", lang="en")))
    dist = tmp_path_factory.mktemp("dist")
    (dist / "name-matches.csv").write_text(
        f"concept,label,source,pattern,matches\n{TOOLS}t01,hand tool,bafu-2026-v1,^hand tool,2\n", encoding="utf-8"
    )
    out = dist / "site"
    pages.write(g, out, dist)
    return out


def read(site: Path, path: str) -> str:
    return (site / path).read_text(encoding="utf-8")


def test_each_concept_page_sits_at_its_iri_path(site: Path):
    written = sorted(str(p.relative_to(site)) for p in site.rglob("*.html"))
    assert written == [
        "index.html",
        "parts/index.html",
        "parts/p01.html",
        "parts/p02.html",
        "tools/index.html",
        "tools/t01.html",
        "tools/t02.html",
        "tools/t03.html",
    ]
    assert f"<code>{TOOLS}t02</code>" in read(site, "tools/t02.html")


def test_a_concept_page_links_up_down_and_across_schemes(site: Path):
    t02 = read(site, "tools/t02.html")
    assert '<a href="../tools/t01.html">' in t02  # broader
    assert re.search(r'<a href="../parts/p01.html">.*screw.*</a> <code class="id">parts/p01</code>', t02)  # close match
    assert "Hand tool that turns screws." in t02
    assert '<a href="../tools/t02.html">' in read(site, "tools/t01.html")  # narrower


def test_the_scheme_page_nests_narrower_concepts_and_lists_deprecated_ones_apart(site: Path):
    tools = read(site, "tools/index.html")
    tree, _, gone = tools.partition("Deprecated concepts")
    assert re.search(r"t01\.html.*<ul>\s*<li>.*t02\.html", tree, re.DOTALL)
    assert "t03.html" not in tree
    assert "t03.html" in gone


def test_a_deprecated_concept_says_so_and_names_its_replacement(site: Path):
    t03 = read(site, "tools/t03.html")
    assert "Deprecated." in t03
    assert '<a href="../tools/t02.html">' in t03.partition("Deprecated.")[2]


def test_outside_codes_follow_their_licences(site: Path):
    t01 = read(site, "tools/t01.html")
    assert "<td>UNU-KEY v1</td>" in t01
    assert "<code>0001</code>" in t01  # the code, never a key name
    assert '<a href="http://www.wikidata.org/entity/Q1">Q1</a>' in t01
    assert "<code>^hand tool</code>" in t01  # the BAFU pattern and its count, never a name
    assert "<td>BAFU:2026 v1</td>" in t01


def test_labels_switch_language_and_mark_an_english_fallback(site: Path):
    t02, t01 = read(site, "tools/t02.html"), read(site, "tools/t01.html")
    assert '<option value="nl" lang="nl">Nederlands</option>' in t02
    assert '<span class="l" data-l="nl" lang="nl" hidden>schroevendraaier</span>' in t02
    assert '<span class="l" data-l="nl" lang="en" hidden>hand tool <span class="fallback">(en)</span></span>' in t01
    assert "scrwedriver" not in t02  # hidden labels hold misspellings and stay off the page


def test_no_page_loads_anything_from_elsewhere(site: Path):
    for page in site.rglob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert not re.search(r'<(script|link|img)[^>]+(src|href)="(https?:)?//', html), page
    assert "url(" not in read(site, "site.css")


def test_the_site_command_needs_the_built_graph(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert pipeline.main(["site", "--dist", str(tmp_path)]) == 3
    assert "run `just rdf` first" in capsys.readouterr().err


def test_vocabulary_text_is_escaped_in_html_attributes_and_json_ld(tmp_path: Path):
    g = golden()
    t01 = URIRef(TOOLS + "t01")
    evil = '</script><!--<script>alert("x")</script>'
    g.set((t01, SKOS.prefLabel, Literal(evil, lang="en")))
    g.set((t01, SKOS.definition, Literal('a "quoted" <b>bold</b> definition', lang="en")))
    pages.write(g, tmp_path / "site", tmp_path)
    t01_html = read(tmp_path / "site", "tools/t01.html")
    assert "<script>alert" not in t01_html
    assert "<b>bold</b>" not in t01_html
    assert 'content="a &#34;quoted&#34; &lt;b&gt;bold&lt;/b&gt; definition"' in t01_html
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', t01_html, re.DOTALL)
    assert ld is not None
    assert "<" not in ld.group(1)  # no `</script>` or `<!--` can end or confuse the script block
    assert json.loads(ld.group(1))["name"] == evil
    assert "<script>alert" not in read(tmp_path / "site", "tools/index.html")


def test_no_share_alike_alias_reaches_a_page(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stub_sources: Callable[..., None]
):
    stub_sources(concepts=CONCEPTS)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767225600")
    shutil.copy(ROOT / "CITATION.cff", tmp_path)
    shutil.copytree(ROOT / "shapes", tmp_path / "shapes")
    side = tmp_path / "vocabulary" / "aliases"
    side_file(side, "wikidata", "nl", [row("t:t01", "accu", lang="nl")])
    side_file(side, "curated", "en", [row("t:t01", "batt", kind="hidden")])
    side_file(side, "kaikki", "fr", [row("t:t01", "accumulateur", lang="fr")])
    dist = tmp_path / "dist"
    assert pipeline.main(["rdf", "--out", str(dist)]) == 0
    assert (dist / export.SHARE_ALIKE_FILE).exists()
    assert pipeline.main(["site", "--dist", str(dist)]) == 0
    text = " ".join(p.read_text(encoding="utf-8") for p in (dist / "site").rglob("*") if p.is_file())
    assert "accu" in text
    assert "accumulateur" not in text
    assert "batt<" not in text
    assert "Français" not in text  # the kaikki row's language does not reach the switch either


def test_the_site_command_will_not_empty_a_folder_it_did_not_write(tmp_path: Path):
    g = golden()
    (tmp_path / "notes.txt").write_text("keep me", encoding="utf-8")
    with pytest.raises(FileExistsError):
        pages.write(g, tmp_path, tmp_path)
    (tmp_path / "r9lab-vocabulary.ttl").write_text("", encoding="utf-8")
    assert pipeline.main(["site", "--dist", str(tmp_path), "--out", str(tmp_path)]) == 3
    assert (tmp_path / "notes.txt").exists()
    pages.write(g, tmp_path / "site", tmp_path)
    pages.write(g, tmp_path / "site", tmp_path)  # its own output it may replace
