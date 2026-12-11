# Concept pages

`just site` writes the vocabulary as static HTML to `dist/site/`. Run `just rdf` first: the
pages are built from the graph it writes, not from the YAML.

```sh
just rdf && just site
```

Open `dist/site/index.html` in a browser to check the result. The pages need no server and
make no request outside the site.

## What it writes

| Path | Page |
| --- | --- |
| `index.html` | The schemes, with concept counts, versions and download links |
| `<scheme>/index.html` | One scheme, its concepts as a tree, and its deprecated concepts apart |
| `<scheme>/<id>.html` | One concept: labels by language, definition, examples, broader and narrower concepts, crosswalks, BAFU name patterns, and deprecation with its replacement |
| `site.css`, `site.js` | The style and the label language switch |
| `r9lab-vocabulary.ttl`, `.jsonld`, `.sssom.tsv` | Copies of the release files, for the download links |

A concept page's path is its IRI's path under `https://w3id.org/r9lab/vocabulary/`, plus `.html`.
`https://w3id.org/r9lab/vocabulary/materials/m0002` is `materials/m0002.html`.

The pages follow the licence of each outside source in [ATTRIBUTION.md](../ATTRIBUTION.md). UNU-KEY and
ORDS rows give the code only. BAFU rows give the pattern and its match count, never an activity
name. Hidden labels, editorial notes and the CC BY-SA aliases stay out.

The language switch lists each language that has a label in the graph. A concept with no label
in the chosen language shows its English label, marked "(en)". Without JavaScript the pages show
English labels, and each concept page still lists every language in its label table.

## Check the pages in a browser

```sh
just rdf && just site && scripts/site-check.sh
```

The script needs Docker. It runs axe at 390 and 1280 px in light and dark mode, and checks that no
page scrolls sideways, the skip link works, the language switch works, and no page asks for
anything outside the site. It also builds a small site from the golden test graph, to cover a
deprecated concept and a second language. Screenshots go to `dist/site-check/shots/`. CI runs it
in `.github/workflows/site.yml` when the pages or the check change.

## Resolve the IRIs to the pages

The registered w3id rule sends every IRI to the repository. Once the pages are hosted, a rule like
the one below in `ids/r9lab/.htaccess` of [perma-id/w3id.org](https://github.com/perma-id/w3id.org)
sends a browser to the concept's page with a 303 redirect. An RDF client gets the whole graph,
until the per-scheme and per-concept files of [ADR 0010](decisions/0010-resolve-vocabulary-iris.md)
exist. The host below assumes GitHub Pages for this repository; change it to wherever the site lives.
Before you change w3id, test the cases ADR 0010 lists. There is no RDF/XML file, so a client that asks
for `application/rdf+xml` gets the HTML page.

```apache
RewriteEngine on
# `always`: without it Apache adds the header to 2xx responses only, never to the 303.
Header always merge Vary Accept

# RDF: the whole graph.
RewriteCond %{HTTP_ACCEPT} text/turtle
RewriteRule ^vocabulary/ https://simonvanlierde.github.io/r9lab-vocabulary/r9lab-vocabulary.ttl [R=303,L]
RewriteCond %{HTTP_ACCEPT} application/ld\+json
RewriteRule ^vocabulary/ https://simonvanlierde.github.io/r9lab-vocabulary/r9lab-vocabulary.jsonld [R=303,L]

# HTML: a concept, a scheme, the vocabulary.
RewriteRule ^vocabulary/([a-z][a-z-]*)/([a-z][0-9]+)$ https://simonvanlierde.github.io/r9lab-vocabulary/$1/$2.html [R=303,L]
RewriteRule ^vocabulary/([a-z][a-z-]*)/$ https://simonvanlierde.github.io/r9lab-vocabulary/$1/ [R=303,L]
RewriteRule ^vocabulary/$ https://simonvanlierde.github.io/r9lab-vocabulary/ [R=303,L]

# Everything else, version IRIs included, still goes to the repository.
RewriteRule ^ https://github.com/simonvanlierde/r9lab-vocabulary [R=302,L]
```
