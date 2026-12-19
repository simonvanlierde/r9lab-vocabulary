# Review protocol for the tag mappings

Version 1, 26 November 2026. A change to these rules gets a new version and date here; each
verdict carries its `review_date`, so it can be matched to the rules it followed. Version 0, of the
same date, recorded no verdicts.

Version 1 adds undo and pause, leaves time away from the card out of `review_seconds`, and shows
the three verdicts alike, with no colour and no button focused when a card appears.

## What a rater judges

Each card shows one R9lab tag, as users typed it, and one proposed link to a concept: the
relation in words ("is a kind of" for `skos:broadMatch`, "is the same as" for `skos:exactMatch`,
"is close to" for `skos:closeMatch`) and the concept's label, definition and scope note. A card
can also say the tag has no concept in the vocabulary (`sssom:NoTermFound`).

- **Agree**: the link holds as written, relation included. For a no-concept card: no concept in
  the vocabulary fits the tag.
- **Disagree**: the link is wrong. A right concept with the wrong relation (`exactMatch` where the
  tag is narrower) is a disagree too. For a no-concept card: some concept does fit.
- **Unsure**: the tag and the concept's text are not enough to decide.

Judge the tag as a user would mean it on a product's part list. Misspellings count as the word
they misspell.

## Blinding and order

- The card hides what proposed the link, the proposer's justification, confidence and comment.
- Each rater gets every proposal once, in an order set by their ORCID, so two raters see different
  orders and one rater sees the same order after a restart. A new proposal slots in without
  moving the others.
- The three verdicts look alike and keep one order (Agree, Unsure, Disagree). When a card appears,
  focus is on the tag, never on a verdict.
- Raters work alone. The page shows how many cards each rater has judged, never their verdicts.
- Do not look a card up elsewhere before the verdict; the time a verdict takes is part of the
  record.

## What is recorded

Each verdict appends one row to `mappings/r9lab-tags/reviews.sssom.tsv`: the mapping, the
rater's ORCID CURIE (`reviewer_id`), `reviewer_agreement` (1 agree, -1 disagree, 0 unsure),
`review_date` (the UTC date), and `review_seconds`, the time from the card's first showing since the
page last started to the verdict, measured on the server, less the time the page reports the card
was hidden (another tab, a minimised window) or paused. A rater takes a break with Pause (`p`),
which hides the card and stops the clock.

The log is public and permanent: it is published with the repository, and git keeps every row
even after a hand edit. A rater who opens their review link agrees to their ORCID, verdicts and
times being published this way.

Each rater gets their own link, which signs them in as their ORCID. Do not share it: whoever
opens it reviews in that rater's name. The sign-in lasts 90 days in that browser; open the link
again after that or in another browser. A link that answers "not known" was revoked: ask the
maintainer for a new one.

The page shows each card once. Undo (`z`) brings back the last card judged on this page, once; its
new verdict is a new row. For an older verdict, a rater who changes their mind adds a row to the
log by hand. The latest row counts, and the earlier ones stay.

## How verdicts become the published file

`just curate` builds `mappings/r9lab-tags.sssom.tsv` from proposals and verdicts. An unsure
verdict counts as no vote:

- a proposal one or more raters agree with, and none rejects, is published with those raters
  in `reviewer_id`;
- a proposal that only drew rejections is left out, and `just check` fails until its tag gets a
  new proposal; the rejections stay in the log;
- a proposal with raters on both sides, or with no verdict yet, is published with no reviewer,
  as a proposal.

Agreement between raters is computed from the latest verdict per rater per mapping.

## Review a draft crosswalk

Set `R9LAB_RATERS` as for the tag review. Start the page for one crosswalk at a time from the repository root.

```sh
uv run --extra review python -m r9lab_vocabulary.review --crosswalk ords
```

Use `--crosswalk ifixit` for the iFixit device categories and `--crosswalk cirpass`
for the Electronics class proposals. The card shows
the source concept, proposed relation and publisher's target. Open the target
link to check its scope. For an Electronics card marked “with item evidence”,
judge whether the source can take that type when you know the device or part
context. Use **Unsure** if the target scope or evidence is unclear.

Each mode stores verdicts in its own ignored TSV under `mappings/`
(`.ords-reviews.tsv`, `.ifixit-reviews.tsv` or `.cirpass-reviews.tsv`). Keep that file with the draft
you review. The crosswalk mode does not write to the tag review log. Use the
verdicts when curating the drafts before publication.
