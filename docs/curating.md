# Curating the vocabulary

How the people who maintain the vocabulary write concepts, sort parts, review mappings and add name lists. The [README](../README.md) is for the people who use it.

## Review the tag mappings

`just curate` builds [`mappings/r9lab-tags.sssom.tsv`](../mappings/r9lab-tags.sssom.tsv) from a review log in [`mappings/r9lab-tags/`](../mappings/r9lab-tags/):

- `predictions.sssom.tsv` holds what machines proposed, with no reviewer.
- `reviews.sssom.tsv` gets one row per rater per verdict, and a rater's latest row counts.
- The built file keeps every proposal no rater rejected, with the raters who agreed in
  `reviewer_id`. A row with no reviewer is still a proposal, not a curated mapping.

[ADR 0005](decisions/0005-mapping-review-log.md) says why it is a log, and
[`docs/review-protocol.md`](review-protocol.md) how verdicts are counted.

`just review` runs with the `review` extra (FastAPI, uvicorn), and needs the raters' ORCID CURIEs
in `R9LAB_RATERS`, separated by commas:

```sh
R9LAB_RATERS=orcid:0000-0002-1825-0097,orcid:0000-0001-5109-3700 just review
```

It serves the page on 127.0.0.1:8740 and prints one link per rater. Each rater opens their own
link, which signs them in. A link stays the same across restarts. To revoke one rater, remove
their ORCID from `R9LAB_RATERS` and restart; to give every rater a new link, delete
`.review-secret` (gitignored). The first start creates the file with mode `0600`. If you restore
an existing file, run `chmod 600 .review-secret` on the host before starting the page. If anyone
else could read the old key, delete it before restarting and send raters their new links.
Ctrl-C stops the page and rebuilds the published file.

`just review-stack` runs the same page in Docker (`docker/review/compose.yaml`) with the checkout
mounted read-only except `mappings/`, so verdicts land in the log as before. It publishes on
127.0.0.1:8740 only. To let raters on other machines in, run a proxy on this host in front of
127.0.0.1:8740, such as `tailscale serve 8740`, a Cloudflare Tunnel or Caddy, and set:

- `R9LAB_ALLOWED_HOSTS`: the names the page is served under, separated by commas, such as
  `127.0.0.1,review.example.org`. Other names get a 400.
- `R9LAB_PUBLISH`: where Docker publishes the port, `127.0.0.1:8740` by default. Keep it on a
  loopback address. The container trusts `X-Forwarded-For` and `X-Forwarded-Proto` from any client
  that reaches it. Configure the proxy to set those headers so the container knows the client
  address and when to set a Secure cookie.

Each rater's link is the page's address followed by the `/r/...` path printed for them
(`docker compose` shows it in the stack's output): `http://127.0.0.1:8740` here, the proxy's
address for raters elsewhere. [`docs/review-protocol.md`](review-protocol.md) has the rules
a rater follows.

The [export tag proposals](tag-concept-proposals.md) describe which gaps
can be mapped by tag and which require a decision for each record, and which pilot key a part
without one takes.

## Write a concept's text

Each concept in `vocabulary/*.yaml` carries:

- `definition`: one sentence (`skos:definition`), with `source` naming where it comes from,
  as a URL or a citation such as `Ashby 2017, sec. 2.2` (`dcterms:source`).
- `example`: one string or a list (`skos:example`), things a record would name.
- `note`: what the concept leaves out and the nearest concept it is told apart from
  (`skos:scopeNote`).
- `editorial_note`: remarks for maintainers, such as a missing BAFU dataset
  (`skos:editorialNote`). It ships in the published graph, so write it for outside readers
  too; `labels.json` leaves it out.
- `hidden`: misspellings a record uses, as a list (`skos:hiddenLabel`), so search finds
  "trasformer" without showing it.

The vocabulary is CC0, so a definition is written in our own words: Ashby and IEC 60050
are cited, not quoted. Wikidata descriptions are CC0 and may be reused as they are.
`just rdf` refuses a concept in use that lacks one of the three texts.

## Sort a part

The notes follow these rules, and a new note must not break them:

- A part goes by the material that makes up most of its mass. That holds for filled grades
  too: PA66-GF30 is polyamide, but a silicone thermal pad that is mostly ceramic filler goes by the ceramic.
- A foam goes by its polymer when the record names it, and a metal foam goes by its metal.
- Glass-fibre reinforced polymer is for laminates and continuous-fibre or resin parts. Woven
  glass fabric is glass fibre, not textile.
- A plated part goes by its base metal, unless the record lists the plating on its own.
- Enamelled winding wire in a coil, motor or transformer goes by its metal, not cable.
- Ferrous means iron-based (Ashby). Stainless steel has at least 10.5 % chromium.
- Elastomers are their own family. "Polymer" means plastics.
- A battery is one or more cells fitted for use (IEC 60050-482). A bare cell cut from a pack
  is a lithium-ion cell. The pilot's battery class takes both.
- In the pilot, a ceramic part is "other", and a fabric that is mostly plastic by mass is
  "plastic".

## Suggested mappings

Every entry under `mappings:` is curated by a person, and the SSSOM file says so
(`semapv:ManualMappingCuration`, with the curator's ORCID). A mapping a model or matching tool
suggests never goes there. It goes in a separate SSSOM file under `suggestions/`, with the
tool's own justification (such as `semapv:LLMBasedMatching`), which the build does not read. A
person promotes a suggestion by checking it and copying it into `mappings:`.

## Add a version of a name list

A source whose id is `<family>-<version>` is one version of a name list, such as
`bafu-2026-v1`.

1. Add a `[[source]]` block to `sources.toml` with that id, its URL and its terms. Leave
   `sha256` empty for the first fetch, then pin the hash it prints.
2. Run `just update`. Each pattern that no longer matches is reported by concept and version.
3. Fix those patterns. A pattern for a name only some versions use is written
   `{pattern: '...', versions: [2026-v1]}`.
4. Run `just names --source <id>` and read the new matches.

A new family, such as an ecoinvent release, also needs a reader in `NAME_LISTS` in
`src/r9lab_vocabulary/pipeline.py`.
