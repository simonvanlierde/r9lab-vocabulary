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

Use `--crosswalk cirpass` for the Electronics class proposals. The card shows
the source concept, proposed relation and publisher's target. Open the target
link to check its scope. For an Electronics card marked “with item evidence”,
judge whether the source can take that type when you know the device or part
context. Use **Unsure** if the target scope or evidence is unclear.

Each mode stores verdicts in its own ignored TSV under `mappings/`
(`.ords-reviews.tsv` or `.cirpass-reviews.tsv`). Keep that file with the draft
you review. The crosswalk mode does not write to the tag review log. Use the
verdicts when curating the drafts before publication.

## Score mappings by relation

`just score-mappings` scores the mappings as drafted against the ones raters accepted in the tag
review log. `just score-mappings PREDICTED.tsv REFERENCE.tsv` scores any two SSSOM files. The
module docstring in `src/r9lab_vocabulary/score.py` holds the definitions.

The output has two tables. The first counts, per relation class, the mappings in each set and
those that agree on subject, object and class: exact (`exactMatch`), broader (`broadMatch`),
narrower (`narrowMatch`) and overlap (`closeMatch` and `relatedMatch`). The second gives two
precision, recall and F1 scores:

- **strict**: a predicted mapping counts only with the reference's object and relation class.
- **containment-aware**: a predicted mapping with the reference's object earns 1 for the right
  class, 1/2 for a class one containment step away (exact where the reference says broader or
  narrower, or overlap against any other class) and 0 for the opposite containment (broader
  where the reference says narrower). The 1/2 is `PARTIAL` in `score.py`; both directions earn it.

A worked example, the one the tests check. The reference maps tag a exactly to x, b broader to
y, c narrower to z, d close to w and e exactly to v. A draft predicts a exact x, b exact y, c
broader z and d related w, and leaves e out. Strict: a and d agree, so precision 2/4, recall 2/5,
F1 0.444. Containment-aware: credit 1 + 1/2 + 0 + 1 = 2.5, so precision 2.5/4, recall 2.5/5, F1
0.556.

What the numbers mean and what they cannot show:

- The containment-aware score follows the idea of the isAmong evaluation in the OAEI 2025 Beyond
  Equivalence track, which rewards containment and partial overlap. It is not that evaluation.
  isAmong measures overlap between the classes each mapping covers in both hierarchies, with no
  fixed weights. The tags have no hierarchy, so the weights here are a fixed convention, and
  scores from the two are not comparable.
- A mapping to another concept earns nothing, even to the parent of the reference concept.
- The review-log reference is the reviewed rows of the published file: mappings still proposed
  that a rater accepts and none rejects. It measures how often the draft survived review, not
  recall over every tag a rater could have mapped. Raters judged proposals, so the reference
  leans toward what was drafted.
- The draft is the first mapping the log reviews for each tag in the reference. When a rater
  replaced the concept, the drafted mapping earns nothing.
- A tag whose latest verdicts are only unsure (or only rejections) has no reference and drops out
  of both sets, so the score says nothing about it.
- The counts are small (a few dozen mappings); a difference of one mapping
  moves a score by several points. Report the counts with the scores. The review log on
  11 December 2026 gives, from 30 drafted mappings and 2 abstentions against 32 reviewed
  mappings, with 95% Wilson intervals (for the containment-aware score the credit 25 is treated
  as a count, so its interval is approximate):
  - strict: precision 23/30 = 0.767 (0.59 to 0.88), recall 23/32 = 0.719 (0.55 to 0.84), F1 0.742;
  - containment-aware: precision 25/30 = 0.833 (0.66 to 0.93), recall 25/32 = 0.781 (0.61 to
    0.89), F1 0.806.
- A mapping to `sssom:NoTermFound` is an abstention: it is left out of both sets, so it costs
  recall but not precision, and the output counts the drafted ones. A row with
  `predicate_modifier: Not` is refused.
- The crosswalks to CPC, UNU-KEY, PMDco, ORDS, BAFU and Wikidata have no human reference yet,
  so they are not scored. Comparing a crosswalk with its own earlier draft measures how much it
  changed, not whether it is right.
