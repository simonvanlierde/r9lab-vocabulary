# iFixit device category crosswalk

Status **draft pending permission to publish**, 2026-12-08.

The [review table](../../mappings/ifixit-categories.csv) gives each of the 27
live leaf product types in the [product scheme](../../vocabulary/products.yaml)
its best iFixit device category, or an explicit `no_match` with its reason.
An app can then go from a product type to the iFixit category and its repair
guides without searching by name.

Read each relation **from R9lab to iFixit**:

- `exact`: the category is the same kind of product.
- `close`: each side holds something the other leaves out.
- `broad`: the category also holds other kinds of product.
- `narrow`: the category holds only part of the type. A type can have several
  narrow rows when iFixit splits it, such as `PC Laptop` and `Mac Laptop`.
  Every other relation allows one row per type.

The table names a category by its iFixit title, which is unique in the tree
and forms the page address, such as `https://www.ifixit.com/Device/Tea_Kettle`.

## Source and terms

The categories come from one request to the
[iFixit API v2.0 categories tree](https://www.ifixit.com/api/2.0/categories)
on 8 December 2026, which held 49,977 categories.
iFixit content is CC BY-NC-SA 3.0, and its
[terms of use](https://www.ifixit.com/Info/Terms_of_Use) bar replicating its
database. So the repository keeps only the titles and paths of the 28
categories the table names, in
[`ifixit-category-paths.tsv`](../../mappings/ifixit-category-paths.tsv). It holds
no guide text, images or other content.

Both files sit under `mappings/`, which `REUSE.toml` marks as CC0 1.0.
Publication requires permission from iFixit covering the titles and paths
in both files and agreement on the applicable terms.

## Guides per category

On 8 December 2026 the category endpoint,
`https://www.ifixit.com/api/2.0/wikis/CATEGORY/{title}`, answered for all 28
titles. Six of them list no guides of their own, only child categories:
Apple Keyboard, Computer Speakers, Docking Station, GPS, Residential gateway
and Tablet. Landline Phone lists one. An app that shows a category's guides
must look one level down for these.

## Check the draft

Run the offline check from the repository root. It checks the table against
the live leaf product types and the saved category paths.

```sh
uv run --locked python -m r9lab_vocabulary.ifixit
```

To find categories that iFixit has since removed or moved, fetch the tree to
the ignored raw data folder and pass it with `--tree`.

```sh
curl --fail --location --max-time 60 --output data/raw/ifixit-categories.json \
  https://www.ifixit.com/api/2.0/categories &&
uv run --locked python -m r9lab_vocabulary.ifixit --tree data/raw/ifixit-categories.json
```

Exit status is 0 for a valid table, 1 for findings, 2 for command-line
usage errors, and 3 for I/O errors.

## Rows that wait for new product types

Once [the four product types](https://github.com/simonvanlierde/r9lab-vocabulary/pull/74)
land and iFixit grants permission, add a disposition for each. Check the
following candidates against the product definitions before assigning relations.

| Product type | Candidates to review |
| --- | --- |
| vacuum cleaner (p0034) | Check whether the candidate also covers carpet washers. |
| coffee maker (p0035) | Check the overlap with Coffee Maker. |
| desktop computer (p0036) | Check the proposed split between PC Desktop and Mac Desktop. |
| printer (p0037) | Check Printer and Apple Printer against the product definition's exclusion of standalone label makers. |

## Before publication

Use the [blind crosswalk review](../review-protocol.md#review-a-draft-crosswalk)
with `--crosswalk ifixit` to judge positive proposals. Review the `broad` rows
for lighting, where no category holds lamps or fittings alone, and the split
`narrow` rows. The table stays separate from the vocabulary's production RDF
and SSSOM exports.
