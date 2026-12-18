# MERGEnasty

2026-10-19 source update: all479 condition function definitions use symbolic parameter names from the pinned primary xEdit table, extracted case-insensitively. Correct global/quest/cell/keyword parameters now remap; numeric alias/package/stage values are preserved. Removed guessed remapping of arbitrary CTDA parameter integers. All37 source test scripts pass. Output plugin filenames are lowercase per KC. The bundled GUI executable has not been rebuilt; current Suite builders use the updated Python source. See Working Notes/xEdit Automation/ctda-table-generation.json and regression receipts.


A standalone Fallout 4 plugin merge tool, built to replace zMerge in the
SICKnasty modding workflow. Point it at the mod folders you want to merge,
give the result a name, and wait -- it merges the plugins, merges their
assets, checks ESL eligibility, and packages everything up.

## Running it

Double-click `MERGEnasty.bat` (or add it to Mod Organizer 2 / Vortex as an
executable, exactly like you already do for xEdit/zEdit/LOOT). It needs
Python 3.9+ on your PATH -- if you've used Thonny or any other Python tool
before, you likely already have it.

If you'd rather have a single polished `MERGEnasty.exe` (no console flash,
custom icon, no "is Python installed" check) for the MO2/Vortex executables
list, run `BUILD_EXE.bat` once. That's a one-time step that needs internet
access (to fetch PyInstaller); after that, MERGEnasty.exe works completely
offline.

## Changes in this build

* **0.95 -> 1.0 header updater (2026-11-01).** The xEdit script
  PluginVersion095to10.pas is now built in: the "Update 0.95 Plugin Headers
  to 1.0..." button (pick plugins, or Cancel and pick a folder to search) and
  `run_mergenasty.py --update-headers <files or folders>` (or
  `--update-headers-dry-run` to only list them). Same rule as the script:
  a HEDR version above 0.94 and below 0.96 becomes 1.0. Only the four version
  bytes are rewritten; nothing else in the file changes. Merged output was
  already always written at 1.0. Guarded by `test_header_version_update.py`.

* **Quest children stay nested (2026-10-13).** DIAL and SCEN records go back
  into their quest's Quest Children group (type 10) and INFOs into their
  topic's Topic Children group (type 7), with TIFC set to the topic's INFO
  count. Earlier builds flattened them into top-level DIAL/INFO/SCEN groups,
  which Fallout 4 and Wrye Bash reject ("Bad Top GRUP type: 1279347012").
  Top groups are now written in Fallout4.esm order.
* **Precombine and previs data is never combined (2026-10-13).** XCRI, XPRI,
  PCMB, VISI and RVIS are taken whole from one plugin, because they must
  match that plugin's precombined meshes, CDX and Geometry.csg. A conflict is
  reported as "Rebuild precombines and previs for this cell". Only XCLC and
  XCLR are still combined.

* **Same-cell splicing.** Two or more merged mods touching the same cell
  (interior, exterior, or a worldspace's persistent cell) now keep every
  mod's placed references instead of the last mod's whole cell winning.
  Listed in the report under "CELLS SPLICED REFERENCE-BY-REFERENCE".
* **Position-matched delta merge.** When the baseline and every source share
  the exact same subrecord layout (same codes, same order), repeating
  subrecords (quest alias flags, CTDA lists, OBTS templates, ...) are now
  3-way merged position by position instead of the last mod's copy winning.
* **Padding-aware comparisons.** CTDA's three unused bytes and XCLC's three
  unused bytes no longer count as a "change", so they stop producing fake
  conflicts. XCLC's land-hide flag byte still counts.
* **CELL FormID fields.** XLCN, XCCM, XCIM, XCAS, XCMO, LTMP, XCWT, XCLR,
  XPRI and XCRI (reference part) on CELL records are now remapped. XCRI uses
  the layout every vanilla and DLC cell has (its second count is two slots
  per reference pair).
* **Whole-record overrides are listed** in the report, not just counted.
* **Fragment files are no longer renamed** (see above).
* **VMAD object properties fixed.** Object format 2 is `unused, alias,
  FormID`; the FormID used to be read from the wrong 4 bytes, so script
  properties pointing at other plugins could land on the wrong master.
* **Validated remap of unparsed subrecords.** FormIDs inside subrecords
  MERGEnasty doesn't parse (MODL lists, APPR, INRD, DAMA, XLRL, ...) are
  re-indexed when the plugin they name really owns that record. Own
  references are fixed here too, before any delta merge, so they can't
  survive as stale IDs. Counted in the report as "Master-index references
  fixed inside unparsed subrecords".
* **CTDA parameters** are remapped from xEdit's condition-function table
  (`esp/fo4_ctda_functions.json`): the comparison value when "use global"
  is set, parameters 1 and 2 when the function takes a form there, and the
  reference only when Run On is Reference. Parameters the table doesn't
  mark still go through the validated pass, because the table leaves some
  form parameters (HasKeyword, GetInFaction, ...) unmarked.
* **Learned FormID schema** (`esp/fo4_formid_schema.json`, 454 record and
  subrecord entries learned from Fallout4.esm, the DLC and the free
  Creations). Fields MERGEnasty doesn't parse are re-indexed at the listed
  positions; positions only extrapolated from the schema's stride must
  resolve to a real record first.
* **New parsers:** NAVM NVNM navmesh geometry and MNAM pre-cut map, NAVI
  NVMI and NVPP, and the quest VMAD fragment/alias trailer (alias scripts
  hold the quest's own FormID). Each round-trips every vanilla and DLC
  record unchanged.
* **NAVI** overrides are combined per navmesh instead of last-wins.
* **CELL lists combined against the baseline:** XPRI and XCLR as sets, XCRI
  per reference, XCLC land-hide flags bit by bit. Listed in the report as
  "Cell precombine/previs lists and grid flags combined".
* **Stale-reference scan** skips geometry, height, lighting and bounds data,
  and small ESL-style own IDs only count when 4-byte aligned.
* **HEDR record count** is records plus groups, matching vanilla.
* **Loose textures extracted from BA2s get a correct DDS header** (the pixel
  format block was written 4 bytes too far in, and cubemap flags were lost).
* **Optional texture packing** (`pack_textures`, streamed DX10 writer for
  multi-GB archives) and `pack_loose` / `exclude_assets` for scripted builds.
  Not in the GUI yet.
* **Loose files are written with real folders on every OS** (no more
  `seq\name.seq` file names outside Windows).
* `BUILD_EXE.bat` now bundles the two JSON tables into the exe.
* **OBTS and 8-byte XLKR** are parsed and remapped.

## Delta merging (optional)

By default, when two merged mods override the *same* record, the
last-loaded one's whole record wins (disclosed in the report) -- the same
convention zMerge/zEdit use. Point MERGEnasty at a **master search
folder** (your Fallout 4 `Data` folder, typically) and it instead
diffs each source's version of a conflicting record against that
record's *original* definition, subrecord by subrecord, so two mods that
change *different* fields of the same record (one retunes damage,
another retitles it) both survive instead of one silently losing.

* Add master search folders in the GUI under "Master search folder(s)
  (optional)", or via the console front-end's prompt. Leave it empty to
  skip this entirely -- behavior is then byte-for-byte identical to
  before this feature existed.
* Only single-occurrence subrecords are diffed this way. A repeating one
  (multiple `CTDA` conditions, say) isn't -- safely position-matching a
  variable-length list needs real per-record-type schema knowledge this
  tool deliberately doesn't claim to have (see "What it deliberately does
  NOT try to do" below) -- so a repeating subrecord's whole set still
  comes from whichever source loaded last, exactly as before.
* If two sources change the exact same field to different values, that's
  a genuine conflict MERGEnasty can't resolve for you: the last-loaded
  source's value is kept for that one field, and it's called out in the
  report separately from an ordinary delta merge.
* If the record's master (or any master, if you didn't add a search
  folder that has it) can't be found, that record just falls back to
  ordinary last-wins -- reported so you know a delta merge wasn't
  possible, never guessed at.
* This never reads more than the specific records it needs a baseline
  for, and the master file itself is never merged in as a source.

## Smash Patch (what the delta merge + leveled-list fixes add up to)

MERGEnasty studied [Wrye Bash's Bashed Patch](https://github.com/wrye-bash/wrye-bash)
and [Mator Smash](https://github.com/matortheeternal/smash) (and the actively
maintained fork at https://github.com/chuckseven1/smash) while building this --
not to copy their code (Wrye Bash is GPLv3, Smash is MPL 1.1; nothing from
either was copied in -- this is a from-scratch Python reimplementation of the
*ideas*, credited here), but to check MERGEnasty's own design against tools
that have solved this exact problem for other games, and to look for bugs in
MERGEnasty's own logic before shipping it. Two concrete things came out of
that:

* **A real bug fix.** MERGEnasty's leveled-list deep merge used to sum every
  contributing mod's *entire* entry list with no de-duping. That's wrong in
  the most common case: a leveled-list conflict happens because multiple
  merged mods each override the *same* list, so every contributor's list is
  "what it inherited, plus its own edit" -- not just its own addition.
  Blindly summing counted every inherited entry once per mod that still
  carried it, silently inflating that entry's drop chance/weight the more
  mods touched the list. It's now deduped by taking each distinct entry's
  *maximum* count across contributors instead of the sum -- an entry
  everyone inherited unchanged is counted once; a mod that deliberately
  lists an entry more than once to weight it keeps that weighting. The
  report's summary line and `_deep_merge_lvl`'s own docstring both explain
  this if you want the details.
* **The delta-merge system described above** (subrecord-level 3-way merge
  against each record's original master definition) is, in effect,
  MERGEnasty's own version of a Bashed/Smashed Patch: for every conflicting
  override among the mods you're merging, it keeps every source's edit that
  doesn't collide with another source's edit to the *same* field, instead of
  one mod's whole record silently overriding another's -- and, unlike a
  separate patch file, it's produced *as part of the merge itself*, exactly
  as if you'd hand-resolved every one of those conflicts in xEdit yourself.
  The report's "SMASH PATCH" section lists every record this applied to.

**What this deliberately doesn't attempt**, and why: Wrye Bash's Bashed
Patch for Fallout 4 is really about 19 separate "Importer" patchers (Actors,
ActorsAIPackages, Inventory, Names, Relations, Keywords, Enchantments, and
so on), each of which knows the exact byte layout of one specific field
inside a specific struct and imports *only that field* from mods tagged for
it. Building that with MERGEnasty's confidence bar -- every field layout
independently verified before it's trusted, never guessed at -- means
researching and proving out each struct layout one at a time. So far that's
been done for exactly one, the highest-value one: NPC_'s **ACBS** block
(level range, disposition, template flags, and similar -- what Wrye Bash's
Actors.ACBS tag covers), whose 20-byte, 9-field layout was independently
cross-checked against both Wrye Bash 3.15's own record definitions and the
Mutagen library's before being trusted (see `fieldmap.STRUCT_FIELD_LAYOUTS`
for the exact offsets and both sources). For that one struct, two mods that
each edit a *different* field packed inside the same ACBS (one retunes
disposition, another changes the level range) both survive, the same as if
they'd edited different subrecords entirely. Every other struct subrecord
still resolves at the *whole-subrecord* level: two mods that touch different
subrecords of the same record both survive; two mods packing different
edits into the same *unverified* subrecord still resolve to whichever
loaded last for that whole subrecord, reported as an ordinary conflict, not
silently guessed at. Extending this to more structs (Inventory counts,
AI package lists, faction ranks, and the rest of Wrye Bash's importer list)
is possible, but each one needs the same two-source verification before
it's trusted -- it hasn't been done for anything past ACBS yet.

Wrye Bash also supports an opt-in **Delev** tag, letting a specifically
tagged mod's *removal* of an inherited leveled-list entry be respected
instead of every merged mod's entries always being additive. MERGEnasty
doesn't implement this: Wrye Bash requires an explicit tag for exactly the
reason MERGEnasty's own philosophy already insists on -- an overridden list
missing an entry its master had could mean "this mod deliberately removed
it" or just as easily "this mod's override predates that entry being added
elsewhere and never touched it either way," and guessing wrong silently
deletes loot/spawns from every other merged mod's list too. Without a tag
system to ask the question explicitly, MERGEnasty stays on the safe side
(same as zMerge, and same as MERGEnasty's own leveled-list merging always
has been): entries are only ever added, never silently removed by a merge.

## What it does that zMerge doesn't

* **Leveled lists and formlists (LVLI/LVLN/FLST) are deep-merged.** If two
  of the mods you're merging each add something to the same leveled list,
  MERGEnasty combines both additions. zMerge/zEdit keep only whichever mod
  loaded last and silently drop the other mod's entry -- this is the
  single most common way a zMerge merge quietly breaks a mod's loot/spawn
  tables.
* **Keyword arrays (KWDA) are unioned**, not overwritten, when two merged
  mods both add keywords to the same overridden record.
* **VMAD scripts and CTDA condition references get their FormIDs
  correctly repointed** when the record they reference gets renumbered.
* **Compiled script fragment files keep their names.** A quest/scene/
  dialogue fragment is found by the script NAME stored in the record's own
  VMAD (e.g. `Fragments:Quests:QF_SomeQuest_0400B9F4`), not by the record's
  current FormID -- the number in the name is only the Creation Kit's naming
  habit at the moment the fragment was first compiled. MERGEnasty leaves the
  VMAD string and the `.pex` filename exactly as they were so they keep
  matching. (Earlier builds renamed the file to the new FormID without
  touching the VMAD string, which stopped merged fragments from running.)
* **A `.seq` file is generated for Start Game Enabled quests.** Fallout 4
  needs `Data\seq\<Plugin>.seq` -- listing the FormIDs of any quest flagged
  Start Game Enabled -- for those quests to initialize on a new game.
  Creation Kit generates this automatically at compile time; since a merge
  doesn't go through the CK, MERGEnasty generates it itself when needed.
* **The plugin header is always written as version 1.0.** zMerge is
  documented to sometimes write a 0.95 header while still using FormIDs
  from the extended range that only a 1.0 header supports -- LOOT and
  xEdit will call this "irreversible damage to your game saves." Every
  MERGEnasty output avoids this by construction.
* **Nothing is silently dropped.** Every subrecord MERGEnasty doesn't
  specifically understand is preserved byte-for-byte. Where it isn't
  fully sure a reference was fixed correctly (VMAD fragment trailers,
  CTDA function parameters, a CELL/WRLD touched by more than one merged
  mod), it says so in the report instead of guessing.
* **ESL eligibility is computed from the actual records**, not the
  cosmetic HEDR counter tools don't always keep accurate, and you're
  asked before the flag is applied.
* **Assets are combined for you**: BA2 archives are extracted and
  repacked into one `<name> - Main.ba2`, textures are dropped in loose
  (safer than re-building a chunked DX10 archive by hand), loose files
  and F4SE plugin DLLs are carried over, and it's all zipped up with the
  correct folder structure, renamed to the merged plugin's name. A
  checkbox (GUI) / prompt (console) lets you flip this to leave
  everything loose instead -- see "Loose vs. packed assets" below.
* **The merged Main.ba2 is always written in the widely-compatible
  "version 1" archive format**, never the newer version 7/8 next-gen
  header some tools/updates can produce. This came up while researching
  the community's **BA2 Archive Version Patcher** tool (which exists
  specifically to downgrade an archive that got written in the newer
  format back to one every BA2 reader/game version accepts) -- turned
  out MERGEnasty's own from-scratch BA2 writer already only ever
  produces version 1, so there's nothing to separately patch; the report
  says so explicitly so you don't wonder.
* **Malformed cubemap textures are detected and fixed automatically.**
  A `.dds` cubemap saved in the wrong format (not 128x128, not
  mipmapped, wrong pixel format) is a well-known cause of reflections
  randomly failing in-game -- the community "Fix Cubemaps" xEdit script
  exists just for this. MERGEnasty reads each loose texture's real DDS
  header (`DDSCAPS2_CUBEMAP` flag, not a filename guess) and, for any
  texture that's actually a cubemap, re-encodes it via a bundled copy of
  Microsoft's `texconv.exe` (MIT licensed, see
  `assets/tools/texconv/LICENSE`) using the same settings the community
  tool uses. Every texture this touched is listed in the report; if
  `texconv.exe` can't be run for some reason, the affected files are
  carried through unchanged and the report says so instead of silently
  skipping them. Can be turned off if you'd rather run your own pass.
* **The report tells you if a lot of loose data went in unpacked.** If
  more than 250MB of loose meshes/sounds/scripts/materials came from your
  source mods (nothing is packed automatically -- see above), the report
  notes it so you know the option exists, the same threshold a "worth
  packing?" size check would use. It's just a note, not a warning --
  nothing is at risk either way.

### Loose vs. packed assets

By default MERGEnasty repacks every source mod's own pre-packed "general"
BA2 content (scripts, materials, strings, sounds -- anything that isn't a
texture) into one new `<name> - Main.ba2`, matching every previous
release's only behavior. Unchecking "Pack assets into a Main.ba2" (GUI) or
answering no to the console prompt extracts that same content to loose
files instead and skips building a Main.ba2 at all.

This toggle only ever affects content that arrived pre-packed inside a
source mod's own `.ba2` archive. A file that arrived loose in a source
folder always stays loose in the output either way -- MERGEnasty doesn't
pack previously-loose files itself, so the merged output's shape stays a
predictable, minimal superset of what went in, and the default behaves
identically to every prior release for a source with no `.ba2` at all.
Neither packed nor loose is more "correct": packed loads slightly faster
and is fewer files to manage; loose is simpler to hand-edit or inspect
afterward, which some people prefer for a merge they intend to keep
patching in xEdit.
* **Compiled scripts are checked for stale hardcoded FormIDs.** A CK
  auto-filled script property is a FormID stored on the *record* (VMAD),
  which MERGEnasty already fixes directly -- no recompiling needed. The
  one thing that isn't fixable that way is a `.pex` script with a
  hardcoded `Game.GetFormFromFile()`-style literal baked into its
  bytecode at compile time; MERGEnasty can't safely patch compiled
  bytecode (that needs an actual Papyrus compiler and, usually, the
  `.psc` source most mods don't ship), so instead every `.pex` carried
  through is scanned for its own source's OLD FormID and flagged if
  found, so you know exactly which script to check.
* **A note is added whenever the merge touches CELL/WORLDSPACE content**,
  pointing at the PreVis/Precombines check every FO4 patch/merge that
  touches cells should get (see below).
* **CELL/WRLD content is merged cell-by-cell and worldspace-by-worldspace,
  not by an all-or-nothing decision per top-level CELL/WRLD group.** If two
  of your source mods each touch entirely different interior cells, or add
  different exterior cells to the same worldspace, both mods' cells survive
  in the merged output intact -- only a cell (or worldspace record) more
  than one source *actually* touches gets resolved as a conflict (see
  below), scoped to just that one cell rather than dropping every other
  cell either mod touched.
* **A rename-map file is written next to every merged output**
  (`<name>_rename_map.json`), recording exactly which new FormID every
  source record was assigned. Feed it back in (`rename_map_import_path`)
  the next time you re-merge the same source set -- e.g. after adding one
  more patch to the job later -- and MERGEnasty reuses the same FormID for
  any record it's already seen, so a patch you already built against the
  earlier merged output keeps pointing at the right records. The report
  says plainly whether this held fully (it can't if the re-merge itself
  adds or removes an external master -- see the report's note when this
  happens).
* **References to a plugin consumed by a DIFFERENT merge job in the same
  session are redirected, not left dangling.** If you run several separate
  merges in one session (e.g. one job for one mod family, another for a
  different family) and a source in job B masters a plugin that was
  itself one of job A's sources -- so it no longer exists standalone --
  pass job A's `<name>_rename_map.json` in as one of
  `consumed_plugin_rename_maps` for job B. Every reference that would
  otherwise point at that now-gone file gets transparently redirected to
  the record it became in job A's output instead, and the report lists
  every redirect used.
* **Script (VMAD) Struct and Array-of-Struct properties are fully
  understood, not just top-level properties.** Many mods attach scripts
  with Struct-typed properties (a bundle of
  related values, possibly including FormID references, packed into one
  property); MERGEnasty recurses into a Struct's or Array-of-Struct's own
  member list the same way it handles the top-level property list, so a
  FormID reference nested inside one gets correctly remapped instead of
  silently left stale.
* **A "merge into an existing master" mode preserves the base plugin's own
  FormIDs.** Passing `preserve_base_formids=True` treats the first source
  as the base plugin and keeps every record IT owns at its exact original
  FormID (not renumbered like every other source) -- for folding patches
  into an existing, already-mastered plugin rather than combining several
  mods into a brand-new one. Every other source's own new records are
  still renumbered normally. Name the merge's output the same as the base
  plugin's own filename so anything that already masters it by that name
  keeps resolving correctly (the report's `base_formids_preserved` line
  reminds you of this).
* **Object modifications (OMOD) keep their references straight.** An
  OMOD's attach point, attach-parent slots, includes, FormID-typed
  properties (keywords, enchantments, weapons, material swaps, damage
  types, actor values...) and its LNAM, MODS, MNAM and FNAM references are
  all remapped like any other reference. The DATA layout was checked
  against every one of the 3,990 OMOD records in Fallout4.esm and the six
  official DLC masters (each parses to exactly its last byte, and every
  remapped field lands on a record of the expected type). An OMOD with a
  layout outside what was verified (a non-empty item list, or an
  unfamiliar property value type) is carried over untouched and listed
  in the report as "possible unresolved references" instead of being
  guessed at.
* **Material swaps are remapped everywhere.** `MODS` (and `MO2S` to
  `MO5S` on armor and armor addons) hold a 4-byte material-swap FormID.
  Checked against every vanilla and DLC record: all are exactly 4 bytes
  and all point at a material swap record, on 17 record types plus
  ARMO and ARMA. They are now remapped on every record type.
* **Plugins with very large subrecords load correctly.** Vanilla files
  (for example `DLCRobot.esm`'s worldspace `OFST` and `CLSZ`) mark an
  oversized subrecord with an `XXXX` size marker followed by a size field
  of 0; MERGEnasty used to expect 0xFFFF there and refused to open such a
  file. It now accepts both and writes the vanilla form.
* **The new options are in the GUI and the console.** "Merge INTO an
  existing plugin" (keep the first mod's FormIDs), a rename map to reuse
  when re-merging the same set, and a list of other jobs' rename maps for
  consumed-plugin redirects. If the first mod's plugin filename differs
  from the output name while "keep FormIDs" is on, the log warns you.

## What it deliberately does NOT try to do

* **Hand-resolving two mods' edits to the SAME placed reference.** When
  several merged mods place or edit objects in the same cell, MERGEnasty
  now splices that cell's persistent/temporary/distant children reference
  by reference (see "Same-cell splicing" above), so every mod's own
  references survive. A single reference edited by more than one mod goes
  through the normal record conflict/delta merge like any other record; if
  that reference's shape can't be parsed, the old whole-cell last-wins
  fallback is used and flagged in the report.
* **Conflict resolution before merging.** Like zMerge, MERGEnasty expects
  the mods you're merging to already be clean and deconflicted (per the
  usual LOOT + xEdit steps) -- it's a merge tool, not a conflict resolver.
* **Recompiling Papyrus scripts.** Recompiling needs an actual Papyrus
  compiler plus the `.psc` source for every script involved (most mods
  ship only the compiled `.pex`) and the correct import path for every
  other mod's scripts it references -- a completely different job from
  binary FormID renumbering, and not something MERGEnasty tries to fake.
  The good news: it's very rarely needed. The FormID a script reads at
  runtime through a CK-auto-filled property lives on the *record*
  (VMAD), not in the compiled bytecode, and MERGEnasty already fixes
  that directly -- see above for the one case (a hardcoded FormID
  literal) that can't be fixed this way, and how MERGEnasty flags it
  instead of guessing.
* **Regenerating Precombined meshes / PreVis.** These are baked per cell
  by the Creation Kit's own geometry/visibility processing -- entirely
  outside a plugin's binary data, and not something a Python merge tool
  can generate or verify. When a merge carries CELL/WORLDSPACE content,
  the report says so and points you at the normal check (PJM's
  Precombine-Previs Patching Scripts, or a CK regen) -- the same step
  any FO4 patch or merge that touches cells needs, merged or not.
* Every possible record type's every possible FormID field. MERGEnasty
  knows, with confidence, the FormID-bearing fields that are documented
  and consistent across record types (VMAD, CTDA's reference field, KWDA,
  LVLO, FLST's LNAM, placed-object base objects, and a short list of other
  well-known single-FormID fields). Anywhere else, it leaves the bytes
  untouched rather than guess -- and it will tell you in the report if it
  couldn't fully verify a VMAD script fragment trailer.
* **FaceGen regeneration (what the community VEFS tool automates).**
  Creation Kit's FaceGen export genuinely is scriptable from the command
  line (`CreationKit.exe -ExportFaceGenData:<esp> W32`), so this was
  looked at seriously -- but doing it properly means launching and
  babysitting a real CK.exe process (no clean "done" signal to poll for,
  just watching for output files to appear), then chaining texconv and
  Archive2 and patching the resulting BA2's header, across however many
  NPC records the merge touched. That's a multi-process orchestration job
  with a lot of ways to hang or half-finish silently, and it needed more
  dedicated build-and-test time than this round had to do safely.
  MERGEnasty doesn't attempt it -- if your merge touches NPC appearance
  records from more than one source, regenerate FaceGen for the merged
  plugin the normal way afterward.
* **Interior ambience/sound patching (what the community DISASTER tool
  does).** DISASTER resolves which CELL/WRLD ambience settings win across
  a *complete* load order, which needs the full winning-override graph
  for every installed plugin, not just the handful of mod folders you
  hand MERGEnasty for one merge. That's a structurally different problem
  from anything else here -- MERGEnasty deliberately only ever looks at
  the folders you give it, never your whole Data folder/load order -- so
  it isn't something MERGEnasty can take on without changing what kind of
  tool it is. Run DISASTER itself against your full load order instead.
* **Generating Far Object LOD (what DynDOLOD / the Far Object LOD
  Improvement Project produce).** The per-plugin LOD rule JSON format
  (`hasdistantlod`, `bisfulllod`, `level0`-`level3` mesh paths per object)
  is understood, but the actual LOD meshes/billboards it points at have to
  come from xLODGen, an external tool with its own full-load-order terrain
  and object analysis -- not something a plugin-merge tool generates.
  MERGEnasty doesn't emit LOD rule stubs for a merge; run your normal
  DynDOLOD pass after merging, same as you would without MERGEnasty.

## Possible future work

Mator's **Merge Plugins Standalone** (the xEdit-script-based tool
MERGEnasty is closest in spirit to, MPL 1.1) was surveyed alongside Wrye
Bash and Smash while researching this round of changes, but not acted on
yet -- it's flagged here as a worthwhile future reference specifically for
comparing its own merge-decision logic (what it chooses to merge vs. flag
vs. leave alone) against MERGEnasty's, the same way Wrye Bash and Smash
were used to sanity-check the delta-merge/Smash Patch system above.

## How to point it at your mods

MERGEnasty merges **mod folders**, not loose .esp files -- the same way
zMerge/zEdit scope a merge. Each folder should contain that mod's own
plugin plus its own assets (exactly how your MO2 `mods\<ModName>\` folders
are already laid out). Add each one with "Add Mod Folder...", name the
output, and go.

## The report

Every merge writes `<name>_MERGEnasty_report.txt` next to the merged
plugin, listing what was deep-merged, what conflicts were resolved and how,
the ESL decision, and anything flagged for manual review. Read it,
especially the "review recommended" sections, before calling a merge done.

## Requirements

Python 3.9 or newer (standard python.org installer, Tkinter included) on
the machine you run it on. No other installs, no internet access needed at
merge time.


## Import a FOMOD into a merge

Use **Import FOMOD Archive** for an archive, or **Add Mod Folder** for an extracted FOMOD. Choose a workspace folder, then complete the installer wizard. MERGEnasty queues the installed files from the new staging subfolder when they contain exactly one root-level plugin. Imports with multiple plugins are retained in staging for review. Use the wizard's game Data field when you want it to inspect existing dependencies.

The Windows build uses .NET 9 or newer to publish the vendored Dylbill installer alongside MERGEnasty. Keep the `tools/standalone-fomod` folder beside the packaged MERGEnasty executable. The separate installer component and Nexus Mods engine retain their GPL-3.0 licenses and attribution in `vendor/standalone-fomod`. Dylbill source is pinned at `a1c53051aafa74dd9a1900ce2d109efef50a1bf4`.

This wizard is an import tool for merging. Release installer tests still run in MO2 and Vortex.

## Repository, CI & License

- See [ECOSYSTEM.md](ECOSYSTEM.md) for cross-links to related `KCisSICKnasty` repositories and customized forks.
- Automated Python/JSON syntax checks run via `.github/workflows/ci.yml`.
- Third-party `vendor/`, `build/`, `dist/`, and compiled binaries are excluded via `.gitignore`.
- Licensed under the [MIT License](LICENSE).
