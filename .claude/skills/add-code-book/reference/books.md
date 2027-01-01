# Per-book notes

These are stable facts about each book. For current progress, run
`scripts/book_status.py`; this file deliberately records none.

## CRC — 2022 California Residential Code (Title 24 Part 2.5)

- This is the reference book. The parity baseline (`tests/parity-baseline/`)
  is a CRC FAKE-mode job, so any pipeline change must keep it
  byte-identical (`python tools/parity_gate.py`).
- Its 21 dispatch prompts are **hand-authored**. Never run
  `make_dispatch.py` on `crc-graph`.
- `decompose.py` uses the older `any_of_capture_sdcs` variant, which is
  CRC-only. New books copy cec's.
- Chapter manifest bookmark level: 1. Large chapters are split `_a`/`_b`.
- About half of its packs predate the dispatch template and use free-text
  `tested_per` values (e.g. `"ASTM E119"`), so `validate_pack.py` flags
  them. That's known legacy; don't rewrite them unless asked. New packs for
  any book must pass.

## CEC — 2022 California Electrical Code (Title 24 Part 3)

- This is the **canonical donor** for step 3 scaffolding and for
  `predicate_decomposition.json` and sample-facts shape.
- Prompts come from `make_dispatch.py` (`_CEC_META`). Typical remaining
  work is step 5 in batches, then step 6, growing
  `predicate_decomposition.json` when new predicate families need bridging
  to extracted facts.
- Cites look like `210.8(A)(1)`; the model jurisdiction is `model_NEC`.
- Chapter manifest bookmark level: 1.

## CBC — 2022 California Building Code (Title 24 Part 2)

- The graph and dispatch prompts exist (`_CBC_META`, label-free path) and
  are current. Don't regenerate the prompts unless the graph or the
  `make_dispatch.py` template changes; if you do, check that `git diff` is
  limited to the intended change.
- Node ids look like `ch15_section_1501_general`. Adapt `chain.py`'s three
  pieces to that convention (see [scaffold.md](scaffold.md)).
- `webapp/extractor/prompts/cbc.py` has stub prompts. Replace them with
  vocabulary-grounded ones in step 8. The `Book` entry exists with
  `sample_facts=None`; set it once step 7 has produced a facts file.
- Rough extraction budget: $60–150 for all packs.
- Chapter manifest bookmark level: 2.

CBC's committed manifest predates `split_chapters.py init --chapters-only`.
It omits Appendix O (folded into Appendix N), attaches each chapter's
matrix adoption table to the end of the previous chapter, and runs Appendix
P through the index. Its graph was built on that layout, so leave it unless
CBC is re-graphified.

## CFC — 2022 California Fire Code (Title 24 Part 9)

- Based on the 2021 IFC, it uses the same numbering family as CBC
  (`903.2.8`). Prompts come from `make_dispatch.py` (`_CFC_META`), which
  adds `term_id_re` so `ch2_def_*` nodes aren't treated as sections.
- Node ids carry a kind marker: `ch9_section_903_3_1_1`,
  `appb_section_b105_1`, `ch50_table_5003_1_1_1` (Table 5003.1.1(1)),
  `ch80_std_nfpa_13`, `ch2_def_<term>`. The `chain.py` choices follow from
  that:
  - `_section_core()` returns the number after `_section_` and `''` for any
    other kind, so a table or standard never matches the section that shares
    its number.
  - `keep_relations` is `references` and `contains`. `uses` links to
    definitions, and the similarity relations aren't dependencies.
  - `is_terminal()` looks for the `table`, `figure` and `std` markers, plus
    the statutes Ch. 49 cites (`prc`, `gc`, `ccr`).
- CBC can't reuse this unchanged: most of its ids use other forms
  (`sec_716_2_1_4`, `table_…`, `std_…` without a chapter prefix).
- `fixup_ids.py` keeps the graph's hyperedges when it adds nodes; cec's and
  crc's copies drop them. It only creates ids whose number fits the chapter,
  but those can still be nonexistent sections, so review
  `.fixup/unresolved.json`.
- "Section N of the California Building Code" means CBC, not the CFC section
  with the same number. Check this in extracted packs.
- **Many prompts are too large for one session.** 24 of the 41 exceed
  about 200k input tokens or 134 sections (CEC's largest pack); the biggest
  has 566 sections across 26 files. Split those by chapter before extracting
  them. c21, c22, c24, c26 and c28–c40 are a workable size as they are.
- Appendices that the State Fire Marshal hasn't adopted are still in the
  packs. They apply only where adopted locally, and the prompts don't say so.
- Chapter manifest bookmark level: 2. Run `init --chapters-only`: it keeps
  71 chapters and appendices, folds the 71 matrix adoption tables, and
  drops 5 RESERVED entries. Its level-1 PART dividers point two pages past
  their first chapter; `init` handles this.
- With matrix tables folded in, the largest chapters are Ch. 9 fire
  protection systems (76 pages) and Ch. 10 egress (62 pages), in line with
  other books, so splitting is optional.
- Plan sets include fire sprinkler, fire alarm, and fire access sheets.
  Expect to extend `SheetType` in step 8.
- Rough extraction size: about 85–110 packs once the large ones are split,
  not one per prompt.

## CALGreen — Title 24 Part 11 (not started)

- Run the full workflow from step 1. Expect a smaller corpus than CBC. The
  bookmark level for `init` is unknown: start at 1 and follow the tool's
  hints.
- Add a `calgreen-graph` entry to `BOOK_META` in `tools/make_dispatch.py`
  at step 4.
- Rough total: $90–200 (graphify $25–60 plus extraction).
