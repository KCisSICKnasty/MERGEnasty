# MERGEnasty Roadmap

Status as of 2026-12-13. Status values: DONE, IN PROGRESS, TODO. Row numbers refer to `RESOURCE_USAGE_MATRIX.md`.

Hard gates used everywhere:
- G1 `py "D:\Claude\MERGEnasty\tools\check_no_comments.py" --path "D:\Claude\MERGEnasty"` exits 0.
- G2 `py "D:\Claude\MERGEnasty\tools\run_gates.py" --path "D:\Claude\MERGEnasty"` exits 0 (Gate 4 may SKIP when xEdit is not requested).
- G3 `pytest` under `src/` exits 0.
- G4 `dist\MERGEnasty.exe --version` exits 0 and matches the embedded ProductVersion 1.0.0.0.

## M1 Core Manifest, Determinism & Gate Harness

- Status: DONE
- Resources: 20 (canonical JSON), 26 (schema validation approach), 43 (SARIF)
- Deliverables: `schemas/merge-manifest.schema.json`, `src/mergenasty/manifest.py`, `tests/fixtures/sample-merge-manifest.json`, `tools/make_sample_manifest.py`, `tools/run_gates.py`, `tools/check_no_comments.py`, `src/mergenasty/sarif.py`
- CLI: `manifest create`, `manifest verify`, `rollback --dry-run`, `run_gates.py --sarif`
- Acceptance gates: G1, G2, G3, byte-identical manifest round-trip, merge_id recomputation
- Remaining: schema-driven `--rollback <merge-manifest.json>` still uses the legacy package manifest; rollback v2 is tracked under M6

## M2 DAG Master Resolution, FormID Bitset & ESL Compaction

- Status: IN PROGRESS
- Resources: 9 (algorithm replaced), 10 (optional z3 proof), 13 (interval tracker instead of roaring), 45 (Mermaid/DOT export)
- Deliverables: `src/mergenasty/masters.py`, `src/mergenasty/formids.py`, `src/mergenasty/z3_proof.py`, `src/test_masters.py`, `src/test_formids.py`, `src/test_z3_proof.py`
- CLI: `resolve-masters <target> [--json] [--fail-on-cycle] [--emit-graph path]`, `prove-formids <manifest> [--json] [--no-z3]`
- Acceptance gates: 2-node and 3-node cycle detection, missing-master naming, shuffle-invariant topological order, 2,048-slot allocation then clean exhaustion, zero collisions
- Remaining: wire the interval allocator into the live merge path so `merge` reads and writes tracker state instead of ad-hoc counters

## M3 Papyrus/PEX Collision & Hardcoded FormID Scanning

- Status: IN PROGRESS
- Resources: 23, 24, 29 (external scanners rejected; local byte scanner preferred)
- Deliverables: existing `cli._scan_pex`, `assets` stale-reference scan, `papyrus_collisions[]` manifest block
- CLI: exposed only through `inspect --scan DIR`; no `--scan-papyrus` flag yet
- Acceptance gates: identical bodies collapse to one `identical` entry, differing bodies produce `conflict`, remapped hardcoded FormIDs are reported
- Remaining: dedicated `papyrus` subcommand, body-hash comparison across plugins, SARIF emission for conflicts

## M4 NIF/BGSM/DDS Rewriting, Validation & BA2 Repacking

- Status: IN PROGRESS
- Resources: 1 (mmap deferred), 2 (Kaitai deferred), 25, 32
- Deliverables: existing `src/mergenasty/nif.py`, `assets.py`, `ba2/archive.py`, `ba2/writer.py`
- CLI: asset work happens inside `merge`; no `--audit-assets`, `--rewrite-assets` or `--pack-ba2` surface yet
- Acceptance gates: DDS header validation, NIF texture-string rewrite, deterministic BA2 entry ordering, zero missing texture paths
- Remaining: standalone audit/rewrite/pack commands, `specs/kaitai/` specs

## M5 Non-Destructive Fallbacks & FOMOD Packaging

- Status: IN PROGRESS
- Resources: 34 (7z available for release zips), 45
- Deliverables: `src/mergenasty/fomod.py` (info.xml/ModuleConfig.xml generator, staging validation), existing merge fallback notes
- CLI: no `--emit-fallbacks` or `--build-fomod` subcommand yet
- Acceptance gates: every `<file source>` exists in staging, deterministic XML, zero XML comments, RobCo/SPID/KID/BOS/LLOS INI emitted only when hard-merging would break lookups
- Remaining: fallback emitter module, CLI wiring for the FOMOD builder, FOMOD validator run

## M6 End-to-End Fixture Integration, Benchmarking & Release Hardening

- Status: TODO
- Resources: 30 (xdelta3 wrapper), 36, 37, 38, 41, 42 (bench/fuzz deferred), 50 (task runner deferred)
- Deliverables: `src/test_ui.py`, `src/mergenasty/ui.py`, `src/mergenasty/tui.py`, `src/mergenasty/delta.py`, `dist/MERGEnasty.exe`, `dist/MERGEnasty.exe.sha256`, `app.manifest`, `tools/version_info.txt`
- CLI: `ui`, `tui`, `delta make`, `delta apply`, `--dry-run`, `--version`
- Acceptance gates: two identical merge runs produce byte-identical manifests, rollback restores SHA-256-verified bytes, exe smoke checks pass
- Remaining: end-to-end fixture runner over the five suite fixtures, benchmark harness, git pre-commit hook, rollback v2, release packager (CHANGELOG/FOMOD bundle), MO2 VFS runner, README/BBCode refresh
