# MERGEnasty change log — 2026-10-08 / 10-09

Found and fixed while using MERGEnasty to rebuild CCCCC (50 source plugins, 5 of them new settlement mods). Test suite: **23 of 23 passing**.

These changes were applied on top of another session's newer files (fieldmap/binary/main/gui/console plus three new tests), not over them.

## Round 2 (2026-10-09): wrong-reference bugs

Found by diffing every resolved reference in the new ccccc.esp against live 1.1.2. These matter for every merge, not just CCCCC.

A. **VMAD object properties were read at the wrong offset (critical, fixed).**
   In object format 2 (every FO4 plugin) an object value is `u16 unused, s16 alias, u32 FormID`. MERGEnasty read the FormID from the first 4 bytes, so it "remapped" the unused/alias words and left the real FormID alone. Every script property pointing at another plugin's record could end up on the wrong master after a merge. Example: the Quantum Radstag's `myQuest` pointed at slocum.esl instead of manwellrifle.esl. The format 1 branch was also wrong: it dropped 2 bytes.
   *Fix:* `_fix_vmad_object()` in `fieldmap.py`, checked against xEdit's wbDefinitionsFO4 and against 25,671 of 25,672 object values in Fallout4.esm. The three tests that encoded the old layout were corrected.

B. **Unparsed subrecords kept the source's master index (critical, fixed).**
   Anything `fieldmap.py` doesn't parse (MODL lists, APPR, INRD, DAMA, XLRL and many more) was copied byte for byte. So a FormID in it kept the source's master index even when the merged master list was in a different order. Example: Grognak's ARMO MODL pointed at the wrong CC file.
   *Fix:* `_validated_external_remap()` in `merge.py`. It re-indexes a 4-byte-aligned value only if the plugin it names really owns a record at that local ID. For masters, the local ID must also be ≥ 0x800. Values are read from the original bytes, so nothing is ever remapped twice. Text and the known non-FormID codes (EDID, FULL, MODT, NVNM, XCLC, …) are skipped. In CCCCC it fixed 926 values.

C. **Own references survived as stale IDs after a delta merge (fixed).**
   The old late-pass stale-reference scan patched a subrecord list that the delta and smash merge had already replaced, so its fixes never reached the output. Example: Manwell Rifle WAMD stayed `03000801`.
   *Fix:* own references in unparsed data are now fixed up front, by the same validated pass, before any merging happens. The late scan stays as a fallback; in CCCCC it had nothing left to do.

D. **CTDA function parameters weren't remapped (fixed).**
   Only the condition's reference field was. Example: the Solar Flare quest's GetIsID-type parameter pointed at vsuit.esl.
   *Fix:* params 1 and 2, and the comparison value when the "use global" flag is set, go through the validated pass.

E. **OBTS and 8-byte XLKR are parsed now.**
   - OBTS layout, verified on 2,815 subrecords: include and property counts, levels, parent, keyword list, includes of 7 bytes each, properties of 24 bytes each (value 1 is a FormID only for types 4 and 6).
   - XLKR: keyword plus linked ref.

F. **Consumed-plugin redirects work inside unparsed data too.** A chained merge (a patch built against a plugin that's now inside ccccc) now gets its MODL/APPR/INRD references redirected.

G. The OMOD test now expects `understood is None`, matching `fix_omod_data`'s documented behavior.

New tests in `test_positional_merge_and_cell_fields.py`: OBTS/XLKR, validated remap, CTDA params plus own refs in unparsed data, and the VMAD format 2 layout (real Radstag bytes). `test_stale_ref_scan.py` now checks the up-front fix.

## Round 1 bug fixes

1. **Script fragments broke after a merge (fixed).**
   MERGEnasty renamed fragment `.pex` files to the record's new FormID (for example `QF__02000F99.pex` became `QF__2900xxxx.pex`). It didn't touch the script name stored in the record's VMAD, though, and the game finds a fragment by that stored name. So every renamed fragment stopped running. Confirmed against CCCCC's own sources, where the Beast351x backpack quest's VMAD names `Beast351x:CKFixes:ModularMilitaryBackpack:Fragments:Quests:QF__02000F99`.
   *Fix:* fragment files keep their original names (`main.py` no longer passes rename maps to the asset merger). The renaming code in `assets.py` is still there but isn't used.

2. **Fake conflicts from padding bytes (fixed).**
   The three unused bytes in CTDA and the trailing land-hide bytes in XCLC were compared like real data. That logged "changed this field differently" conflicts for things like coffee/donut conditions that were actually identical.
   *Fix:* a new `_cmp_norm()` in `esp/merge.py` masks those bytes in delta comparisons.

3. **Unmapped CELL FormID fields (fixed).**
   XLCN, XCCM, XCIM, XCAS, XCMO, LTMP, XCWT, XCLR, XPRI and XCRI (only its reference half) on CELL records weren't remapped. A cell override coming from a plugin with a different master list could point at the wrong master.
   *Fix:* explicit layouts in `esp/fieldmap.py`. XCRI is only touched when its counts match its size.

## Limitations removed

4. **Same-cell splicing.** Before, when two or more mods placed or edited objects in the same cell, the last mod's whole cell won and the other mods' references were dropped. Now `_splice_cell_children()` merges persistent, temporary and distant children reference by reference. A reference edited by several mods goes through the normal conflict and delta merge. If a cell's shape can't be parsed, the old last-wins behavior is used and flagged.
   In CCCCC this saved: 6 mods' map markers in the Commonwealth persistent cell, Pint-Sized Slasher plus Slocum's Joe in Cambridge Monsignor Plaza, and Captain Cosmos plus Dovah in Hubris Comics.

5. **Position-matched delta merge.** Repeating subrecords (quest alias FNAMs, CTDA lists, OBTS templates and so on) used to be skipped by the 3-way merge. Now, when the baseline and every source have exactly the same subrecord layout, they're merged position by position. The verified struct merging (NPC_ ACBS) still applies.
   In CCCCC this kept LateWait's Method to the Madness alias-flag fix alongside More Immersive Quest Start's quest-start change. Before, MIQS overwrote it.

## Report improvements

6. **Whole-record overrides are now listed** in a "WHOLE-RECORD OVERRIDES" section. Before, they were only counted.
7. **A new "CELLS SPLICED REFERENCE-BY-REFERENCE" section**, plus a summary line for it.

## Files changed

- `src/mergenasty/esp/merge.py`: `_splice_cell_children`, the positional path in `_delta_merge_record`, `_cmp_norm`, `_validated_external_remap` / `_owned_local_ids`, CTDA params, and the `cell_children_spliced` / `validated_external_remaps` report fields
- `src/mergenasty/esp/fieldmap.py`: CELL FormID fields, `fix_obts`, XLKR, `_fix_vmad_object`, docstring
- `src/test_omod_data_remap.py`, `src/test_stale_ref_scan.py`, `src/test_vmad_property_types.py`, `src/test_vmad_struct_properties.py`, `src/test_synthetic_merge.py`: corrected to the real layouts and behavior
- `src/mergenasty/main.py`: no fragment renaming; override list and splice section added to the report
- `src/test_cell_wrld_fine_grained_merge.py`: the same-cell test now expects splicing
- `src/test_positional_merge_and_cell_fields.py`: new
- `README.md`: new "Changes in this build" section; the fragment and same-cell sections rewritten

## Still not done

- Master-list ordering: masters are still listed in first-seen order, not load order. The game doesn't care, but xEdit and LOOT show them unsorted.
- An INNR naming-rule union isn't built in. For CCCCC I merged dn_CommonGun by hand: Community Fixes Merged's Two-Shot, Piggy Bank and one keyword rule went on top of the Gauss fix's rules.
- NAVI overrides should probably be dropped automatically when a source carries no NAVM. For CCCCC I dropped one by hand.

## To do on your PC

Run `BUILD_EXE.bat` to rebuild `dist\MERGEnasty.exe`. Then check that the exe's modified time changed, and that `build\MERGEnasty\warn-MERGEnasty.txt` only lists the usual posix/fcntl/grp/pwd noise.
