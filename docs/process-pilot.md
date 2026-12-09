# Manufacturing processes: a pilot

Status **draft**, 2026-12-03. Nobody has reviewed this scheme, its links or its patterns yet.

[`vocabulary/processes.yaml`](../vocabulary/processes.yaml) lists 25 manufacturing processes in two
levels. The top six are the main groups of DIN 8580:2022-12: primary shaping, forming, separating,
joining, coating and changing material properties. The 19 below them are the processes that the
parts of five teardowns need. It asks one question: can a short process list share ids with
Wikidata, PMDco, EMMO and BAFU, so that a part can later be linked to how it was made?

## How it is marked as a draft

- The scheme has `status: draft`. The build writes `bibo:status` draft on the scheme and on each
  of its concepts, where the other schemes have accepted.
- No concept has `mappings`. The links to Wikidata, PMDco and EMMO are proposals in
  [`suggestions/processes.sssom.tsv`](../suggestions/processes.sssom.tsv), with
  `semapv:LLMBasedMatching` and no reviewer, as the README's
  [suggested mappings](../README.md#suggested-mappings) rule says. The build does not read them.
  A person promotes a link by checking it and copying it into `mappings`.
- The BAFU name patterns are in `names`, like those of the materials and components, so `just rdf`
  checks that each one matches a live name in BAFU:2025 v2 and BAFU:2026 v1. They are proposals
  too.
- Once a release has published the scheme, its ids follow the same rule as every other id: review
  can deprecate a concept, but not delete or renumber it.

## Which processes, and why

Each process is in the list because a part in one of the five teardowns needs it. The records do
not say how a part was made: the process is inferred from the part's name and material tag, and
needs checking.

| Process | Parts in the teardowns that need it |
| --- | --- |
| injection moulding | mouse top cover and bottom frame (ABS), phone ABS frames, hair-dryer casing and fan blades (PP), laptop keyboard frame |
| plastic extrusion | insulation of the hair dryer's power cord, the lamp's 2-strand wire, the laptop's charging cable |
| rolling | phone steel back plate and laptop aluminium casing, as sheet before they are shaped; the laptop's copper foil |
| wire drawing | copper conductors of every cable, hair-dryer heating coil wire, steel wire for screws |
| deep drawing | phone steel back plate, laptop metal casing of the fan |
| bending | laptop steel brackets, the lamp's metal frames and mounting bar |
| coil winding | laptop fan motor stator, hair-dryer heating coils and motor, phone loudspeakers |
| punching | laptop brackets, hair-dryer metal grates, phone back plate |
| machining | the lamp's threaded pipe |
| etching | every printed circuit board (mouse, laptop, lamp, phone), the laptop's keyboard printed foil |
| soldering | the components on every circuit board, the lamp's LED strips, the hair dryer's diodes and capacitors |
| welding | the lamp's steel frames |
| adhesive bonding | phone glass screen and glass back panel, laptop copper and aluminium foil and tape |
| screwing | screws or bolts in all five products |
| painting | laptop plastic panels and casing (assumed finish) |
| powder coating | the lamp's steel frames (assumed finish) |
| electroplating | steel screws (zinc), plated holes in circuit boards |
| anodising | laptop aluminium casing (assumed finish) |
| heat treatment | hardened steel screws |

Die casting was left out: no part in the five teardowns is clearly die cast. The laptop's
aluminium parts could be die cast or made from rolled sheet, and the records cannot tell.

## Coverage

Of the 25 processes:

| Target | Processes with a link | Of which exact | Missing |
| --- | --- | --- | --- |
| Wikidata | 23 | 16 | changing material properties, screwing |
| PMDco v3.1.2 | 23 | 13 | coil winding, anodising |
| EMMO (served file, version 1.0.3) | 23 | 19 | coil winding, anodising |
| BAFU activity names | 11 | (patterns, not ids) | the six main groups, bending, coil winding, punching, etching, adhesive bonding, screwing, painting, electroplating |

| Id | Process | Wikidata | PMDco | EMMO | BAFU name pattern |
| --- | --- | --- | --- | --- | --- |
| f0001 | primary shaping | related Q1651044 | exact primary shaping | exact ArchetypeManufacturing | none |
| f0002 | forming | exact Q1363994 | exact forming | exact ReshapeManufacturing | none |
| f0003 | separating | related Q2451515 | exact separating | exact SeparateManufacturing | none |
| f0004 | joining | exact Q1480529 | exact joining | exact JoinManufacturing | none |
| f0005 | coating | close Q54834134 | exact coating | exact CoatingManufacturing | none |
| f0006 | changing material properties | none | exact changing properties of material | exact MaterialTreatment | none |
| f0007 | injection moulding | exact Q260606 | exact injection molding | exact InjectionMolding | `^injection moulding$` |
| f0008 | plastic extrusion | exact Q2738101 | close extrusion | broad Extrusion | `^extrusion, plastic (film\|pipes)$` |
| f0009 | rolling | exact Q452648 | broad forming under compressive conditions | exact Rolling | `^(sheet\|hot\|section bar) rolling,` |
| f0010 | wire drawing | exact Q686261 | broad forming under compressive and tensile conditions | broad DrawForming | `^wire drawing, (copper\|steel)$` |
| f0011 | deep drawing | exact Q1068711 | broad forming under compressive and tensile conditions | exact DeepDrawing | `^deep drawing, steel` |
| f0012 | bending | exact Q196117 | exact forming by bending | exact Bending | none |
| f0013 | coil winding | close Q25377580 | none | none | none |
| f0014 | punching | exact Q11750728 | broad dividing | broad ShearCutting | none |
| f0015 | machining | broad Q192047 | exact machining geometrically defined | exact DefinedEdgeCutting | `^turning,` |
| f0016 | etching | close Q2368605 | broad removing | broad Ablation | none |
| f0017 | soldering | exact Q211387, narrow Q67131697 | exact joining by soldering | exact Soldering | `^mounting, (surface mount\|through-hole) technology,` |
| f0018 | welding | exact Q131172 | exact joining by welding | exact Welding | `^welding, (arc\|gas),` |
| f0019 | adhesive bonding | exact Q352525 | exact glueing | exact Gluing | none |
| f0020 | screwing | none | broad pressing on - in | exact Screwing | none |
| f0021 | painting | close Q3374341 | broad coating from the liquid state | exact Painting | none |
| f0022 | powder coating | exact Q445063 | broad coating from the granular or powdery state | exact PowderCoating | `^powder coating, (aluminium sheet\|steel)$` |
| f0023 | electroplating | exact Q3503392 | broad coating from the ionized state | exact Electroplating | none |
| f0024 | anodising | exact Q831962, broad Q567502 | none | none | `^anodising, aluminium sheet$` |
| f0025 | heat treatment | exact Q1458918 | exact heat treatment | exact HeatTreatment | `^heat treatment, (cold\|hot) impact extrusion,` |

The patterns in the table drop the trailing space some of them end with; the YAML has them exactly.
The TSV gives each link's full id and a comment where the relation needs one.

What the gaps show:

- **Wikidata** has an item for most single processes. Its items for the DIN 8580 main groups are
  mixed: the item linked to German "Urformen" is described in English as a shaping process that
  removes material, and the item for "Trennen" is labelled "metal cutting". These two are
  `relatedMatch` until the items are fixed. No item was found for changing material properties or
  for screwing.
- **PMDco** follows DIN 8580 closely at the group level, but below that it has few single
  processes, so most links are broad.
- **EMMO** has more single processes than PMDco, but some classes sit in two places (extrusion under
  both primary shaping and forming), and the served file's version (1.0.3) is older than the
  latest release (1.0.4).
- **BAFU** has unit processes for metal shaping and finishing, and board mounting. It has none for
  bending, punching, gluing, screwing, coil winding or circuit-board etching, which are most of the
  steps in small electrical products.

## Provenance

Every link was checked on 2026-12-03 by fetching its target.
[`suggestions/processes-provenance.csv`](../suggestions/processes-provenance.csv) has one row per
target with the URL fetched, the date and the label seen:

- Wikidata: `wbgetentities` with labels in `en|mul|de`, the English description, and the English
  and German Wikipedia titles. Each item was live and not a redirect.
- PMDco: the class is in the pinned `pmdco.ttl` v3.1.2. `tests/test_suggestions.py` checks this
  against the pipeline output.
- EMMO: the class is in `https://emmo-repo.github.io/emmo.ttl`, which says version 1.0.3. EMMO is
  not a pinned source, so the tests do not check it again; the provenance file has the checksum.

The definitions are written here, and cite DIN 8580:2022-12 (main group) or a part of DIN 8593,
DIN 8588 or DIN 8589 by number. No standard text is quoted. Three definitions cite the Wikidata
item instead, where no standard part was checked.
The welding scope includes processes that join materials below their melting point, such as
ultrasonic welding. [TWI's solid-state welding guide](https://www.twi-global.com/technical-knowledge/faqs/what-is-solid-state-welding)

## BAFU name patterns

The patterns follow the form the vocabulary already uses for materials and components: a regular
expression over activity names, with no scores and no other data. Whether FOEN's terms allow
publishing such patterns is an open question to FOEN, and this pilot adds no new kind of BAFU
content to the repository.

## From part to process: an illustration, not a mapping

A search of Wikidata and of open CAD datasets found no open source that says which process made which part. A rule
on a part's component or material class could propose one. The table below shows what such a rule
might say for the classes in the five teardowns. **Each row is an assumption that needs a human
rater.** It is not a mapping set, and nothing reads it.

| Class in the vocabulary | Parts in the teardowns | Candidate processes |
| --- | --- | --- |
| ABS (m0025), polypropylene (m0023), polycarbonate (m0026), polyamide (m0031), PC/ABS (m0027) | housings, covers, frames, buttons, fan blades | injection moulding; painting for some laptop panels |
| polymer (m0020), not more specific | plastic frames, keys, a lens | injection moulding; extrusion or calendering for flat sheets |
| ferrous metal (m0002), fasteners | screws and bolts | wire drawing, heat treatment, electroplating; screwing at assembly. Cold heading, which shapes the screw head, has no concept yet |
| ferrous metal (m0002), sheet parts | brackets, back plate, grates, lamp frames | rolling, punching, bending or deep drawing; welding and powder coating for the lamp frames |
| aluminium alloy (m0007) | laptop casings and frame | rolling, punching, bending, anodising or painting; die casting and machining are also possible, and the record cannot decide |
| copper (m0009) | foils and tape | rolling; adhesive bonding to fix |
| populated printed circuit board (c0006) | every board | etching and electroplating to make the board, soldering to mount the parts |
| cable (c0017) | power cord, wires, flex cable | wire drawing, plastic extrusion |
| loudspeaker driver (c0023) | phone speakers | coil winding, adhesive bonding |
| light-emitting diode (c0011) | LED strips | soldering onto the strip |
| glass (m0043) | phone screen and back panel | adhesive bonding at assembly. Shaping and strengthening the glass have no concept yet |
| elastomer (m0038) | rubber covers, button mat | not decided: moulding of rubber has no concept yet |
| battery (c0001, c0002, c0003) | batteries | none here: making cells is outside this list; welding for the tabs |
| electronic component (c0007), capacitor (c0009) | switches, diodes, capacitors | soldering onto a board; making the component is outside this list |

## Next steps

- A person reviews the 71 proposed links and the 11 patterns. The review page's crosswalk mode
  covers only ORDS and CIRPASS-2 so far, so this review is by hand.
- Before an EMMO link can be promoted into `mappings`, add an `emmo` prefix to the build and pin an
  EMMO release as a source: the build rejects a prefix it does not know.
- Check in DIN 8580 itself where anodising belongs (coating or changing material properties).
- Decide the classes that have no process yet (cold heading, glass shaping, rubber moulding,
  die casting).
- Rate the illustrative table on the weighed parts, with a second rater, before any rule uses it.
