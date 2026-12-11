"""Fetch, build and validate the reference sources, then build the vocabulary from them.

The source stages come from sourceledger: each download gets a fetch record, and every
output row names the bytes it came from (see https://github.com/simonvanlierde/sourceledger).
What is this project's own is `parse`, which reads each raw file, and the `rdf`, `names` and
`wikidata` commands, which turn `vocabulary/*.yaml` into SKOS, list what each name pattern
matches, and check its Wikidata links.

A name list is a source whose id is `<family>-<version>` (`bafu-2026-v1`) for a family in
`NAME_LISTS`. Supporting a new family means one reader here; a new version of a known
family is one more `[[source]]` block.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, cast

import rdflib
import sourceledger
import yaml
from sourceledger import Source

from r9lab_vocabulary import _bafu_cache, aliases, checks, export, ords, scheme
from r9lab_vocabulary._bafu_cache import NAME_COLUMNS

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

ROOT = Path(__file__).resolve().parents[2]  # the checkout this module runs from, for its commit date
VOCABULARY = Path("vocabulary")
ALIASES = VOCABULARY / "aliases"  # side files, docs/decisions/0011-alias-layers.md
CITATION = Path("CITATION.cff")
SHAPES = Path("shapes/r9lab.shacl.ttl")  # published beside the graph, so users can check their copy
TAG_MAPPINGS = Path("mappings/r9lab-tags.sssom.tsv")
DIST = Path("dist")
PROCESSED = Path("data/processed")
USER_AGENT = "r9lab-vocabulary (https://github.com/simonvanlierde/r9lab-vocabulary)"
CPC_SOURCE, PMDCO_SOURCE, WIKIDATA = "cpc21", "pmdco", "wd"
BAFU_FAMILY = "bafu"
_BAFU_READER_VERSION = _bafu_cache.reader_version(Path(__file__))
IMPLEMENTED = "implemented"
XML_CHUNK = 8192  # bytes fed per step; parsing stops at the first chunk holding the whole head
REF = "referenceFunction"
HEAD = {REF: "name", "geography": "location"}  # EcoSpold1 tag -> attribute


def ecospold1_head(data: bytes) -> tuple[str, str] | None:
    """(name, location) of an EcoSpold1 process, read from its head only.

    Both sit in `processInformation`, before the exchanges that make up most of the file,
    so parsing stops there (about half the build time on BAFU:2026).
    """
    # The archive is pinned by SHA-256, and expat since 2.6 caps entity expansion.
    parser = ET.XMLPullParser(events=("start",))
    found: dict[str, str] = {}
    for i in range(0, len(data), XML_CHUNK):
        parser.feed(data[i : i + XML_CHUNK])
        for _, el in cast("Iterator[tuple[str, ET.Element]]", parser.read_events()):
            tag = el.tag.rpartition("}")[2]
            if tag in HEAD and tag not in found:
                found[tag] = el.get(HEAD[tag], "")
        if len(found) == len(HEAD):
            break
    if REF not in found:
        return None
    return found[REF], found.get("geography", "")


def parse_bafu(payload: bytes) -> list[dict[str, str]]:
    """Each activity of a BAFU release as code, name and location. Amounts are never read.

    Takes either packaging the release comes in: an EcoSpold1 zip (one process per XML
    file, as FOEN publishes it) or a Brightway project archive (names in `lci/databases.db`).
    """
    if zipfile.is_zipfile(io.BytesIO(payload)):
        rows = []
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            for member in sorted(z.namelist()):
                if not member.endswith(".xml"):
                    continue
                head = ecospold1_head(z.read(member))
                if head is None:
                    msg = f"{member}: no referenceFunction"
                    raise ValueError(msg)
                code = Path(member).stem.removeprefix("process_")
                rows.append({"code": code, "name": head[0], "location": head[1]})
        return rows
    with tarfile.open(fileobj=io.BytesIO(payload)) as t, tempfile.TemporaryDirectory() as tmp:
        members = [m for m in t.getmembers() if m.name.endswith("/lci/databases.db")]
        f = t.extractfile(members[0]) if len(members) == 1 else None
        if f is None:
            msg = f"expected one lci/databases.db in the Brightway project archive, found {len(members)}"
            raise ValueError(msg)
        db = Path(tmp) / "databases.db"
        with db.open("wb") as out:
            shutil.copyfileobj(f, out)
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            query = (
                "SELECT code, name, location FROM activitydataset"
                " WHERE type IN ('process', 'processwithreferenceproduct') ORDER BY code"
            )
            return [dict(zip(NAME_COLUMNS, (r or "" for r in row), strict=True)) for row in con.execute(query)]
        finally:
            con.close()


@dataclass(frozen=True)
class NameList:
    """A family of versioned name lists: how to read one version, and which names are live."""

    read: Callable[[bytes], list[dict[str, str]]]
    live: Callable[[str], bool]


NAME_LISTS = {
    # BAFU marks a withdrawn dataset by prefixing its name with "xx" or "xxx".
    BAFU_FAMILY: NameList(parse_bafu, lambda name: not name.lower().startswith("xx")),
}


def parse(source: Source, payload: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """One raw file as its columns and rows."""
    if source["id"] == CPC_SOURCE:
        # The UNSD structure file is Latin-1 with CRLF line ends.
        rows = csv.DictReader(io.StringIO(payload.decode("latin-1"), newline=""))
        return ["code", "title"], [{"code": r["CPC21code"], "title": r["CPC21title"]} for r in rows]
    if source["id"] == PMDCO_SOURCE:
        g = rdflib.Graph().parse(data=payload, format="turtle")
        prefix = scheme.PREFIXES["pmdco"]
        labels = {
            str(s): str(o)
            for s, o in g.subject_objects(rdflib.RDFS.label)
            if str(s).startswith(prefix) and getattr(o, "language", None) in {"en", None}
        }
        return ["id", "label"], [{"id": s.removeprefix(prefix), "label": labels[s]} for s in sorted(labels)]
    if (family := source["id"].partition("-")[0]) in NAME_LISTS:
        return NAME_COLUMNS, NAME_LISTS[family].read(payload)
    return sourceledger.parse_source(source, payload)


def _parse_for_build(source: Source, payload: bytes) -> tuple[list[str], list[dict[str, str]]]:
    family = source["id"].partition("-")[0]
    if family != BAFU_FAMILY:
        return parse(source, payload)
    return NAME_COLUMNS, _bafu_cache.read_names(
        source["id"], payload, reader=NAME_LISTS[family].read, version=_BAFU_READER_VERSION
    )


# Outside schemes whose codes `rdf` checks against a processed source: prefix -> (source id, code column).
SOURCE_CODES = {"cpc": (CPC_SOURCE, "code"), "pmdco": (PMDCO_SOURCE, "id")}


def known_codes() -> dict[str, set[str]]:
    """The codes of each `SOURCE_CODES` prefix in the processed sources; error if they were not built."""
    paths = {prefix: PROCESSED / f"{source}.parquet" for prefix, (source, _) in SOURCE_CODES.items()}
    _built(paths.values())
    return {prefix: {r[SOURCE_CODES[prefix][1]] for r in sourceledger.read_output(p)} for prefix, p in paths.items()}


def name_lists() -> dict[str, dict[str, list[str]]]:
    """Family -> version -> live names, for every name-list source in sources.toml; error if one was not built."""
    ids = [
        s["id"]
        for s in sourceledger.load_manifest()
        if s["id"].partition("-")[0] in NAME_LISTS and s.get("status") == IMPLEMENTED
    ]
    paths = {i: PROCESSED / f"{i}.parquet" for i in ids}
    _built(paths.values())
    lists: dict[str, dict[str, list[str]]] = {}
    for i, path in paths.items():
        family, _, ver = i.partition("-")
        live = NAME_LISTS[family].live
        lists.setdefault(family, {})[ver] = [r["name"] for r in sourceledger.read_output(path) if live(r["name"])]
    return lists


def _built(paths: Iterable[Path]) -> None:
    """FileNotFoundError naming each of `paths` the pipeline has not built yet."""
    if missing := [str(p) for p in paths if not p.exists()]:
        msg = f"{', '.join(missing)} missing; run `just pipeline` first"
        raise FileNotFoundError(msg)


def commit_date() -> date | None:
    """`SOURCE_DATE_EPOCH`, else the time of the commit `ROOT` has checked out, as a UTC date; else None.

    It is `dct:modified`: the build date would make two builds of one commit differ. Git is not
    let look above `ROOT`, so a tree unpacked inside another checkout does not take that one's date.
    """
    epoch = os.environ.get("SOURCE_DATE_EPOCH") or _commit_time()
    return datetime.fromtimestamp(int(epoch), UTC).date() if epoch else None


def _commit_time() -> str | None:
    """The committer time of the commit `ROOT` has checked out, as Unix seconds; None outside a checkout."""
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(ROOT.parent)}
    try:
        out = subprocess.run(  # noqa: S603
            ["git", "-C", str(ROOT), "log", "-1", "--format=%ct"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            env=env,
        ).stdout
    except OSError, subprocess.CalledProcessError:
        return None
    return out.strip() or None


def citation(path: Path = CITATION) -> tuple[dict[str, str], str | None]:
    """The names keyed by ORCID iD in citation order, and the code repository from CITATION.cff.

    ValueError if no author has an iD.
    """
    try:
        cff = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        cff = None
    cff = cff if isinstance(cff, dict) else {}
    authors = cff.get("authors")
    names = {
        a["orcid"]: " ".join(a[key] for key in ("given-names", "family-names") if a.get(key))
        for a in authors or []
        if isinstance(a, dict) and a.get("orcid")
    }
    if names:
        return names, cff.get("repository-code")
    msg = f"{path} must list at least one author with an orcid"
    raise ValueError(msg)


def rdf(out: Path) -> int:
    """Check the vocabulary against itself and the pinned sources, then write it and its SHACL shapes to `out`."""
    schemes = scheme.load(VOCABULARY)
    try:
        known = known_codes()
        lists = name_lists()
    except FileNotFoundError as e:
        sys.stderr.write(f"error: {e}\n")
        return 3
    rows, errors = aliases.load(ALIASES, schemes)
    errors += checks.validate(schemes, lists) + checks.check_codes(schemes, known)
    errors += checks.check_tag_mappings(schemes, TAG_MAPPINGS)
    if errors:  # a broken pattern would not compile below
        sys.stderr.writelines(f"error: {e}\n" for e in errors)
        return 1
    matches = checks.name_matches(schemes, lists)
    errors = [
        f"{slug}/{cid}: {family} pattern {pattern!r} matches no live name in {family}-{ver}"
        for slug, cid, family, ver, pattern, hits in matches
        if not hits
    ]
    # Over the share-alike labels too, since a user may load both files into one graph.
    check = export.About("check")
    errors += aliases.check_labels(
        export.to_graph(schemes, check, rows) + export.share_alike_graph(schemes, check, rows)
    )
    if errors:
        sys.stderr.writelines(f"error: {e}\n" for e in errors)
        return 1
    if (modified := commit_date()) is None:
        hint = f"set SOURCE_DATE_EPOCH or build in {ROOT} as a git checkout"
        sys.stderr.write(f"error: no commit date for dct:modified: {hint}\n")
        return 1
    try:
        authors, repo = citation()
    except ValueError as e:
        sys.stderr.write(f"error: {e}\n")
        return 1
    about = export.About(version("r9lab-vocabulary"), list(authors), repo, modified, authors)
    paths = [
        *export.write(schemes, about, out, matches, rows),
        Path(shutil.copy(SHAPES, out)),
        export.write_sssom(schemes, about, out),
        *export.write_labels(schemes, about.version, out, rows),
    ]
    sys.stdout.writelines(f"{path}\n" for path in paths)
    return 0


def wikidata_labels(qids: list[str]) -> dict[str, str | None]:
    """The English label of each QID; None for one that is missing or now redirects elsewhere."""
    labels: dict[str, str | None] = {}
    for i in range(0, len(qids), 50):
        batch = qids[i : i + 50]
        query = urllib.parse.urlencode(
            {
                "action": "wbgetentities",
                "ids": "|".join(batch),
                "props": "labels",
                "languages": "en|mul",
                "format": "json",
            }
        )
        req = urllib.request.Request(f"https://www.wikidata.org/w/api.php?{query}", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            entities = json.load(r)["entities"]
        for qid in batch:
            e = entities.get(qid, {})
            ok = e.get("id") == qid and e.get("labels") is not None  # a missing item has no labels
            # Many items keep their English name only as the language-neutral `mul` label.
            names = e.get("labels", {})
            labels[qid] = (names.get("en") or names.get("mul") or {}).get("value", "") if ok else None
    return labels


def wikidata() -> int:
    """Print each concept beside the Wikidata label of every item it maps to; fail on a dead or redirected QID."""
    schemes = scheme.load(VOCABULARY)
    links = [
        (s.slug, cid, c["label"], rel, local)
        for s in schemes.values()
        for cid, c in s.concepts.items()
        for rel, prefix, local in scheme.mappings(c)
        if prefix == WIKIDATA
    ]
    labels = wikidata_labels(sorted({link[4] for link in links}))
    bad = 0
    for slug, cid, label, rel, qid in links:
        found = labels[qid]
        bad += found is None
        shown = found if found is not None else "MISSING OR REDIRECTED"
        sys.stdout.write(f"{slug}/{cid}\t{label}\t{rel}\t{qid}\t{shown}\n")
    return 1 if bad else 0


def names(source: str | None, *, summary: bool) -> int:
    """Print each name a `names` pattern matches, or with --summary each pattern's count per source."""
    try:
        lists = name_lists()
    except FileNotFoundError as e:
        sys.stderr.write(f"error: {e}\n")
        return 3
    if source is not None:
        family, _, ver = source.partition("-")
        if ver not in lists.get(family, {}):
            known = ", ".join(f"{f}-{v}" for f, vs in sorted(lists.items()) for v in sorted(vs))
            sys.stderr.write(f"error: no name-list source {source!r}; known: {known}\n")
            return 2
    schemes = scheme.load(VOCABULARY)
    if errors := checks.validate(schemes, lists):
        sys.stderr.writelines(f"error: {e}\n" for e in errors)
        return 1
    if source is not None:
        lists = {family: {ver: lists[family][ver]}}
    for slug, cid, family, ver, pattern, hits in checks.name_matches(schemes, lists):
        if summary:
            sys.stdout.write(f"{slug}/{cid}\t{family}-{ver}\t{len(hits)}\t{pattern}\n")
        else:
            sys.stdout.writelines(f"{slug}/{cid}\t{family}-{ver}\t{pattern}\t{name}\n" for name in hits)
    return 0


def diff(ref: str) -> int:
    """Print, as Markdown, the concepts added, deprecated, removed, remapped and relabelled since git `ref`.

    Exits 1 when a concept id at `ref` is missing now: it must stay, deprecated, with `replaced_by`.
    """
    try:
        archive = subprocess.run(  # noqa: S603
            ["git", "archive", "--format=tar", "--", ref, str(VOCABULARY)],  # noqa: S607
            capture_output=True,
            check=True,
        ).stdout
    except subprocess.CalledProcessError as e:
        sys.stderr.write(f"error: no {VOCABULARY}/ at {ref}: {e.stderr.decode().strip()}\n")
        return 2
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(fileobj=io.BytesIO(archive)) as t:
        t.extractall(tmp, filter="data")
        try:
            old = scheme.load(Path(tmp) / VOCABULARY)
        except (yaml.YAMLError, ValueError) as e:
            sys.stderr.write(f"error: cannot load {VOCABULARY}/ at {ref}: {e}\n")
            return 2
    lines, ok = checks.diff(old, scheme.load(VOCABULARY))
    sys.stdout.write(f"## Vocabulary changes since {ref}\n\n")
    lines = lines or ["No concept added, deprecated, removed, remapped or relabelled."]
    sys.stdout.writelines(f"{line}\n" for line in lines)
    return 0 if ok else 1


def site(dist: Path, out: Path) -> int:
    """Write the concept pages into `out` from what `rdf` wrote to `dist`: index, scheme and concept pages."""
    graph = dist / "r9lab-vocabulary.ttl"
    if not graph.exists():
        sys.stderr.write(f"error: {graph} missing; run `just rdf` first\n")
        return 3
    try:
        from r9lab_vocabulary import pages  # noqa: PLC0415 - jinja2 is in the `site` extra only
    except ImportError as e:
        sys.stderr.write(f"error: {e}; install the `site` extra (`uv run --extra site r9lab-vocabulary site`)\n")
        return 3
    try:
        written = pages.write(rdflib.Graph().parse(graph), out, dist, ords.TABLE)
    except FileExistsError as e:
        sys.stderr.write(f"error: {e}\n")
        return 3
    sys.stdout.write(f"{out}: {len(written)} pages\n")
    return 0


OWN = ("rdf", "wikidata", "names", "diff", "site")  # the subcommands this module runs; sourceledger runs the rest
HELP = ("-h", "--help")
EPILOG = """
this project's own commands:
  r9lab-vocabulary rdf       check vocabulary/*.yaml and write dist/ (needs `just pipeline` first)
  r9lab-vocabulary names     print every name each `names` pattern matches
  r9lab-vocabulary wikidata  check each Wikidata link against its item's label (live network)
  r9lab-vocabulary diff REF  print the vocabulary changes since a git tag, as Markdown
  r9lab-vocabulary site      write the concept pages to dist/site/ (needs `just rdf` first)

`just` lists every recipe, these among them.
"""


def _sourceledger[T](run: Callable[..., T], args: list[str] | None = None) -> T:
    """`run`, sourceledger's `main` or `entry`, with this project's reader, name and user agent."""
    return run(args, parse=_parse_for_build, prog="r9lab-vocabulary", user_agent=USER_AGENT)


def _stages(args: list[str]) -> int:
    """One of sourceledger's stages; its `--help` with this project's own commands added."""
    if len(args) == 1 and args[0] in HELP:
        with contextlib.suppress(SystemExit):  # argparse exits after printing the help
            _sourceledger(sourceledger.main, args)
        sys.stdout.write(EPILOG)
        return 0
    return _sourceledger(sourceledger.main, args)


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0911 - one return per subcommand
    """Run one stage: `fetch|build|validate` (sourceledger), `rdf`, `names`, `wikidata`, `diff REF` or `site`."""
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in OWN:
        return _stages(args)
    try:
        if args[:1] == ["rdf"]:
            p = argparse.ArgumentParser(prog="r9lab-vocabulary rdf", description=rdf.__doc__)
            p.add_argument("--out", type=Path, default=DIST, help="output directory (default: dist)")
            return rdf(p.parse_args(args[1:]).out)
        if args[:1] == ["wikidata"]:
            return wikidata()
        if args[:1] == ["site"]:
            p = argparse.ArgumentParser(prog="r9lab-vocabulary site", description=site.__doc__)
            p.add_argument("--dist", type=Path, default=DIST, help="where `rdf` wrote (default: dist)")
            p.add_argument("--out", type=Path, help="output directory, emptied first (default: DIST/site)")
            a = p.parse_args(args[1:])
            return site(a.dist, a.out or a.dist / "site")
        if args[:1] == ["diff"]:
            p = argparse.ArgumentParser(prog="r9lab-vocabulary diff", description=diff.__doc__)
            p.add_argument("ref", help="the git tag (or other ref) to compare against, such as v0.1.0")
            return diff(p.parse_args(args[1:]).ref)
        p = argparse.ArgumentParser(prog="r9lab-vocabulary names", description=names.__doc__)
        p.add_argument("--source", help="one name-list source, such as bafu-2026-v1 (default: all)")
        p.add_argument("--summary", action="store_true", help="one line per pattern and source, with its match count")
        a = p.parse_args(args[1:])
        return names(a.source, summary=a.summary)
    except (ValueError, yaml.YAMLError) as e:  # a malformed or missing vocabulary/*.yaml
        sys.stderr.write(f"error: {e}\n")
        return 1


def entry() -> NoReturn:
    """The `r9lab-vocabulary` command."""
    if sys.argv[1:2] and sys.argv[1] in (*OWN, *HELP):
        sys.exit(main())
    _sourceledger(sourceledger.entry)


if __name__ == "__main__":
    entry()
