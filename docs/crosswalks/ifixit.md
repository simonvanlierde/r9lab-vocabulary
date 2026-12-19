# iFixit device category crosswalk

Status **draft pending permission to publish**, 2026-12-10.

The [review table](../../mappings/ifixit-categories.csv) gives each of the 31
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

The `brand` column is filled only on `narrow` rows where iFixit splits a type
by maker, such as `Mac Laptop` for Apple. Within such a type, at most one row
has no brand, and that row is the default for every other brand. To pick a
category for a device, take the narrow row whose `brand` equals the device's
brand, ignoring case, and else the type's row without a brand. Types that
iFixit splits by device kind instead, such as `Router` and
`Residential gateway`, carry no brand, so an app cannot pick among their
rows by brand. The check refuses a type that mixes the two, a branded row
beside two or more rows without a brand, and two rows whose brands differ
only in case.

The table names a category by its iFixit title, which is unique in the tree
and forms the page address, such as `https://www.ifixit.com/Device/Tea_Kettle`.

## Source and terms

The categories come from one request to the
[iFixit API v2.0 categories tree](https://www.ifixit.com/api/2.0/categories)
on 8 December 2026, which held 49,977 categories. The rows for vacuum cleaner,
coffee maker, desktop computer and printer come from a second request on
10 December 2026, which held the same number, with all 28 earlier paths
unchanged.
iFixit content is CC BY-NC-SA 3.0, and its
[terms of use](https://www.ifixit.com/Info/Terms_of_Use) bar replicating its
database. So the repository keeps only the titles and paths of the 33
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
must look one level down for these. On 10 December 2026 the endpoint also
answered for the five titles added then, and each lists guides of its own.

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

## Export positive proposals

Use `--sssom` to write a separate draft TSV, after the same check. Each
category becomes its device page, such as `ifixit-device:Mac_Laptop`, and each
relation its SKOS match. SSSOM has no field for a condition, so a row limited
to one brand says so at the start of its `comment`. The `no_match` rows stay in
the review table only.

```sh
uv run --locked python -m r9lab_vocabulary.ifixit --sssom > ifixit-categories.draft.sssom.tsv
```

The pinned `sssom-py` 0.4.22 validates this TSV, and its TSV-to-TSV conversion
keeps all 34 rows.

## Before publication

Use the [blind crosswalk review](../review-protocol.md#review-a-draft-crosswalk)
with `--crosswalk ifixit` to judge positive proposals. Review the `broad` rows
for lighting, where no category holds lamps or fittings alone, and the split
`narrow` rows. Floor Lamp and Table Lamp stay out of the luminaire row. On
10 December 2026 they held no child category and one, against 93 categories
under Lighting, and two floor lamps sat directly under Lighting. A type takes
either one row of another relation or only `narrow` rows, so naming them would
mean dropping Lighting and with it the ceiling and LED fittings.

The table stays separate from the vocabulary's production RDF and SSSOM
exports.
