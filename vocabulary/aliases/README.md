# Aliases

Labels beyond each concept's English `label`, one file per layer and language:
`<layer>/<lang>.yaml`, as in [ADR 0011](../../docs/decisions/0011-alias-layers.md).
[`schemas/alias-file.schema.json`](../../schemas/alias-file.schema.json) is the file format,
and `just rdf` checks every file against it.

| Layer | Licence | Built into |
| --- | --- | --- |
| `curated` | CC0-1.0 | `dist/r9lab-vocabulary.ttl` and `.jsonld` |
| `wikidata` | CC0-1.0 | `dist/r9lab-vocabulary.ttl` and `.jsonld` |
| `kaikki` | CC-BY-SA-4.0 | `dist/r9lab-vocabulary-kaikki.ttl` only |

Only `accepted` rows are built, as `skos:altLabel` or `skos:hiddenLabel` with the row's
language tag. Rows enter through a review, which logs each verdict in the layer's
`decisions/` folder.
