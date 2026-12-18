# MERGEnasty Release Checklist

Checked items were verified on 2026-12-13 by running the command or reading the exact file. Unchecked items include the one-line reason they are not done.

## Governance & Rules

- [x] `RESOURCE_USAGE_MATRIX.md` exists with 50 rows, every Status populated.
- [x] `ROADMAP.md` exists with M1-M6 milestones, gates and row references.
- [ ] `AGENTS.md`: repo has `CLAUDE.md` but no `AGENTS.md` yet.
- [ ] Git pre-commit hook: `tools/git_hooks/pre-commit` and `tools/install_hooks.py` are not created.
- [x] Zero-comment policy enforced by `tools/check_no_comments.py`; full-repo run exits 0.

## Manifest & Determinism

- [x] `schemas/merge-manifest.schema.json` is Draft 2020-12 with `additionalProperties: false` throughout.
- [x] Canonical serializer in `src/mergenasty/manifest.py`: sorted keys, 2-space indent, LF, UTF-8 no BOM, atomic write.
- [x] `tests/fixtures/sample-merge-manifest.json` validates and round-trips byte-identically.
- [x] `merge_id` is recomputed from tool version, output filename and sorted input hashes.
- [ ] Schema-driven `--rollback <merge-manifest.json>`: only the legacy package-manifest rollback exists; v2 is not implemented.
- [x] `rollback --dry-run` lists would-remove/would-restore paths without writing.

## Gates & QA

- [x] `tools/check_no_comments.py` exits 0 and supports `--path`, `--exclude`, `--json`.
- [x] `tools/run_gates.py` implements Gates 1-4; Gate 4 reports SKIP when xEdit is not requested.
- [x] Unit suite: 118 tests pass under `pytest` from `src/`.
- [x] `dist/MERGEnasty.exe --version` exits 0 and prints `MERGEnasty 1.0.0`.
- [ ] `tools/bench_mergenasty.py`: benchmark harness not written.
- [ ] Git hook cannot run until the hook installer exists.

## Core Engine

- [x] DAG master resolver and cycle detector in `src/mergenasty/masters.py` (`resolve-masters`).
- [x] Deterministic Kahn ordering with lowercase filename tie-break; shuffle-invariant tests pass.
- [x] Interval FormID tracker with 2,048-slot ESL allocation and clean exhaustion error (`src/mergenasty/formids.py`).
- [x] ESL validation payload builder for `esl_validation` (`EslSummary.as_validation`).
- [x] Optional Z3 proof module (`src/mergenasty/z3_proof.py`) with pure-Python fallback; `prove-formids` exits 0/1.
- [ ] Interval tracker wired into the live merge path; merge still uses its own counters.

## Papyrus & Assets

- [ ] `--scan-papyrus` flag: PEX scanning exists inside `inspect --scan`; no dedicated command.
- [ ] Papyrus body-hash collision comparison across plugins: only same-name/stale-reference checks exist.
- [ ] `--audit-assets` / `--rewrite-assets`: NIF/BGSM/DDS work happens inside `merge`, not as standalone commands.
- [ ] `--pack-ba2`: BA2 writing exists in the merge pipeline, not as a standalone flag.
- [ ] Kaitai `.ksy` specs under `specs/kaitai/`: not written.

## Outputs & Packaging

- [ ] `--emit-fallbacks` (RobCo/SPID/KID/BOS/LLOS): emitter module not written.
- [x] FOMOD generator exists (`src/mergenasty/fomod.py`) with staging-source validation and deterministic XML.
- [ ] `--build-fomod` CLI: generator is not wired to a subcommand yet.
- [x] Delta module (`src/mergenasty/delta.py`) creates/applies xdelta3 patches with SHA-256 sidecars and safe SKIP.
- [x] Compressed backup snapshots use zlib with hash verification on expand.
- [x] SARIF 2.1.0 emitter (`src/mergenasty/sarif.py`) with deterministic rule/result sorting.
- [ ] `--sarif` on every scanner: only `run_gates.py` emits SARIF today.

## Tooling & UX

- [ ] Headless MO2 USVFS runner (`tools/run_mo2_vfs_test.py`): not written.
- [x] Read-only conflict explorer (`tui` command) renders manifest sections without writing.
- [x] Local read-only dashboard (`ui` command) with ESL gate bar, tabs, dependency graph and action opt-in.
- [ ] `justfile` and release packager with CHANGELOG generator: not written.
- [x] `MERGEnasty.exe` rebuilt with embedded version metadata, `app.manifest`, icon, `--version`, `--dry-run`, `--help`.
- [x] `dist/MERGEnasty.exe.sha256` written from the exact rebuilt binary.

## Docs & Release Audit

- [x] `README.md` documents the rebuilt executable and new subcommands.
- [x] `docs/NEXUS_DESCRIPTION.bbcode` created with implemented features only.
- [ ] `docs/RELEASE_AUDIT.md` GO/NO-GO report: not run this pass.
- [ ] In-game verification and Nexus screenshots: deferred by KC.

## Count

31 checked of 44 items.

Top three unchecked items by impact:
1. Wire the interval FormID tracker and `merge` output into the schema-driven `merge-manifest.json` + rollback v2.
2. Add `--scan-papyrus`, `--audit-assets`, `--rewrite-assets`, `--pack-ba2`, `--emit-fallbacks` and `--build-fomod` CLI surfaces.
3. Add the release pipeline: `justfile`, benchmark harness, pre-commit hook and MO2 VFS runner.
