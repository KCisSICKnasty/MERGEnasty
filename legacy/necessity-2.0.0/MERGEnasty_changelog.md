# MERGEnasty change log (Necessity 1.6.4 build)

Everything changed in MERGEnasty while building Necessity 1.6.4. Each fix came from real data, was checked against xEdit 4.1.5's `wbDefinitionsFO4.pas` and/or the vanilla masters, and has test coverage.

## Bugs fixed

1. **VMAD Object properties were remapping the wrong 4 bytes.** In object format 2 (every FO4 plugin) the layout is `unused u16, alias s16, FormID`. MERGEnasty read it as `FormID, alias, unused`.
   - Result: every script Object property kept its old FormID, and the alias/unused bytes got overwritten.
   - Confirmed on DLCRobot.esm, where the bytes read `00 00 FF FF <formid>`.
   - Fixed in `fieldmap._fix_object`; the tests now use the real layout.
   - Earlier merges such as PALADIN were built with this bug, so they're worth re-checking.
2. **DLC references inside unparsed fields were never renumbered.** If two merged plugins list their DLC masters in different orders, any FormID outside the small whitelist kept the source's index byte and pointed at the wrong DLC.
   - Added a learned FormID field schema (`esp/fo4_formid_schema.json`, 454 record/subrecord entries).
   - It was learned from every record in Fallout4.esm, the six DLC and the free Creations, then cross-checked against xEdit. Fields xEdit defines as raw data (MHDT, OBND and similar) are excluded.
   - It only applies to subrecords MERGEnasty doesn't parse itself, only to master index 1 and up, and only when the target record actually exists.
3. **CTDA conditions only remapped the Reference field.** Form parameters (GetIsID, HasKeyword, GetInFaction, GetStageDone, actor values and so on) and global comparison values were never touched.
   - Now driven by xEdit's 479-function parameter table (`esp/fo4_ctda_functions.json`).
   - Comparison value: remapped when "use global" is set.
   - Parameters 1 and 2: remapped by parameter type. VATS parameters are only remapped for the VATS functions that take a form.
   - Reference: remapped only when Run On is Reference.
   - Every resulting FormID on DLCRobot.esm resolves.
4. **Cell placed objects were taken whole from the last plugin.** When two plugins edited refs in the same cell, every other plugin's edits there were dropped. On the Necessity set that lost about 1,145 records across 20 cells.
   - Cell children are now spliced record by record.
   - Refs edited by several plugins go through the normal delta merge.
5. **Quest VMAD fragment/alias trailers weren't parsed.** Alias objects hold the quest's own FormID, so renumbered quests lost their alias scripts. Added `fix_qust_vmad_trailer`; it round-trips all 920 vanilla Fallout4.esm quest VMADs byte for byte.
6. **Navmesh, precombine and navmesh-info data had no parsers.** The stale-reference scan was rewriting them blindly; for example, it "corrected" `03FF0000` inside NVNM navmesh geometry. Real parsers now cover:
   - NVNM navmesh geometry
   - NAVM MNAM pre-cut map
   - CELL XCRI combined references
   - NAVI NVMI and NVPP

   All four were verified on the DLC masters.
7. **The stale-reference scan corrupted height data.** Plugins with small ESL-style own FormIDs (00000001–00000FFF) matched ordinary bytes in CELL MHDT; Bunker Hill CTD Fix hit this.
   - Geometry, height, lighting and bounds subrecords are now skipped.
   - Small own IDs must be 4-byte aligned before they count as a match.
8. **NAVI was last-wins.** The engine combines NAVI across files, and each file only carries its own navmesh entries, so NVMI entries are now unioned per navmesh.
9. **Conflicting CELL lists kept one plugin's copy.** These are now combined against the baseline:
   - XPRI (previs refs) and XCLR (regions): as sets.
   - XCRI (combined refs): per reference, so a ref one plugin moved to another precombine mesh stays moved.
   - XCLC grid flags: bit by bit.
10. **Big texture archives ran out of memory.** `write_dx10` held every texture in RAM. Added `write_dx10_stream`, which reads one texture at a time and spools compressed chunks to disk. Its output is byte-identical to `write_dx10`, and it built the 1.9 GB Necessity Textures.ba2 in about 7 minutes.
11. **The header record count left out groups.** Vanilla masters count every record plus every group (DLCCoast.esm: 320,320 = 309,239 records + groups). MERGEnasty counted records only. The game doesn't care, but xEdit and other tools read it. Fixed in `main.py` (`_count_records_and_groups`).
12. **The seq file was written as `seq\necessity.seq` on non-Windows systems** (a literal backslash in the filename). Not fixed in the tool; the Necessity build writes `seq/` itself.

## Added for the Necessity build (outside the MERGEnasty package)

- **Pre-merge sanitizer.** Repairs subrecords a source copied from its master while keeping that master's numbering. F4 Killing the Bugs 0.7 had 22 Nuka-World cells whose XPRI pointed at Far Harbor refs.
- **UFO4P/CFM forwarding.** A 3-way merge per record (vanilla → UFO4P/CFM → Necessity) that carries their fixes without mastering either plugin.
- **DLC/Creation stripper.** Used for the no-DLC and OG builds. It drops records the removed masters own and reverts or prunes fields that point at them. It then cleans up records that nothing uses any more, so it never leaves a dangling reference.
- **Delta-patch builder.** Produces add-ons such as Max Coverage, Salem Hardcore/Extra and the Bunker Hill patches. Each one contains only what its version changes on top of Necessity.
- **Reference-integrity checker.** Run over every output plugin.

## Test suite

49 tests passing, up from 44 at the start of this build: 3 new schema tests, 1 cell-splice test and 1 height-data scan test, plus the corrected VMAD tests.

## Update 2 (from the xEdit error-check log on Necessity 1.6.4, shipped as 2.0.0)

1. **Big subrecords were written wrong.** Anything over 64 KB (a big NVNM, XCRI) gets an `XXXX` subrecord holding the real size, and the subrecord after it must have a size field of 0. MERGEnasty wrote 0xFFFF there, so xEdit read the data as truncated or corrupt. Fixed in `binary.py`. New test: `test_xxxx_size_field.py`.
2. **The condition-function table was half-read.** xEdit spells the field `ParamType1` in some entries and `Paramtype1` in others, and the extractor only matched one spelling. 101 functions had the wrong parameter types, and 78 of them never had their FormID parameters remapped (HasPerk, HasKeyword, GetQuestRunning and more). The table was re-extracted case-insensitively.
3. **The FormID map is now generated from xEdit's own definitions.** `wbDefinitionsFO4.pas` is parsed directly, which gives 547 fields with offsets, strides and allowed record types. It was validated against every vanilla master. 54 hand-learned entries were wrong. The worst were the LCTN location-reference arrays: ACPR/LCPR use a 12-byte stride, ACSR/LCSR a 16-byte stride. The allowed types go in a new file, `fo4_formid_types.json`.
4. **Real parsers for OBTS (object templates) and OMOD DATA (mod properties).** Includes, keywords, attach points and FormID property values are now remapped. Both parsers read 100% of the vanilla records, and every FormID they find resolves.
   - In xEdit, a count prefix of `-1` means u32 and `-4` means u8. That is the opposite of the obvious guess.
5. **FFFFFFFF is never remapped.** It means "none" in several fields.
6. **Type-aware checker (build tooling, outside the package).** `typecheck.py` replicates xEdit's "Found a X reference, expected Y" and unresolved-reference checks, including condition parameters, OBTS and OMOD DATA. It brought the full Necessity build from about 100 xEdit errors to 0.
7. **The sanitizer is type-aware.** It also catches copied subrecords whose references happen to resolve under the wrong master but point at the wrong record type. Example: a Nuka-World cell's XPRI resolved to a Far Harbor dialogue topic.

Every plugin merged with the earlier build is affected by points 1 and 2, including the PALADIN merges. Re-run those merges with this version.
8. **GNRL archive name tables used forward slashes.** The lookup hashes were already right, so the game was fine, but vanilla and Archive2 use backslashes. Fixed in `ba2/writer.py`.
