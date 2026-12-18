# Resource Usage Matrix

Status values: APPLIED (code path exists and is exercised), COPIED (bytes copied into the repo), FIXTURE (used only as a test input), REFERENCED (read for format/logic reference, no code reused), DEFERRED (planned, not implemented), SKIPPED (deliberately not adopted, reason given).

Updated 2026-12-13. License tags are recorded from the local folder names and the licenses read earlier; cataloging is not redistribution clearance.

| # | Resource | Local reference | License | Status | SHA-256 / provenance | Note |
|---|---|---|---|---|---|---|
| 1 | memmap2 / Python mmap | stdlib `mmap` | PSF | DEFERRED | n/a | Parsers still read whole files; no mmap path yet |
| 2 | Kaitai Struct | none local | MIT (upstream) | DEFERRED | n/a | `specs/kaitai/` not created yet |
| 3 | ImHex Pattern Language | none local | GPL-2.0 | SKIPPED | n/a | No local copy; no format spec delivered |
| 4 | nom | none local | MIT | SKIPPED | n/a | Rust-only parser combinators |
| 5 | RapidJSON / simdjson | none local | MIT / Apache-2.0 | SKIPPED | n/a | stdlib `json` is sufficient at manifest sizes |
| 6 | mimalloc | none local | MIT | SKIPPED | n/a | PyInstaller onefile makes allocator swaps fragile |
| 7 | rayon | none local | MIT/Apache-2.0 | SKIPPED | n/a | Rust-only |
| 8 | Arrow / Parquet | none local | Apache-2.0 | DEFERRED | n/a | No diff volume that justifies a columnar store |
| 9 | petgraph | none local | MIT/Apache-2.0 | SKIPPED | n/a | Kahn + Tarjan implemented in `mergenasty/masters.py` |
| 10 | Z3 Theorem Prover | none local; optional pip `z3-solver` | MIT | APPLIED | n/a | `mergenasty/z3_proof.py`; falls back to a pure interval proof when z3 is absent |
| 11 | NetworkX | none local | BSD-3-Clause | SKIPPED | n/a | Not needed for the deterministic graph report |
| 12 | Myers / Patience diff | stdlib `difflib` | PSF | SKIPPED | n/a | No diff viewer shipped |
| 13 | roaring / pyroaring | none local | Apache-2.0 | SKIPPED | n/a | Interval tracker in `formids.py` covers occupancy without a wheel |
| 14 | bloomfilter / xorfilter | none local | BSD-2-Clause | SKIPPED | n/a | Interval membership is already O(log n) |
| 15 | xxHash / xxh3 | none local | BSD-2-Clause | DEFERRED | n/a | SHA-256 is the only trust hash today |
| 16 | FastCDC | none local | MIT | DEFERRED | n/a | Rollback snapshots use whole-file zlib |
| 17 | restic / rclone formats | none local | BSD-2-Clause / MIT | DEFERRED | n/a | No content-addressed backup store |
| 18 | SQLite WAL + R-Tree | stdlib `sqlite3` 3.53.4 with RTREE | Public domain | SKIPPED | n/a | No cross-session cache implemented |
| 19 | LMDB | none local | OpenLDAP | SKIPPED | n/a | Native dependency; not adopted |
| 20 | Canonical JSON RFC 8785 | spec only | IETF | APPLIED | n/a | `manifest.py` writes sorted keys, 2-space indent, LF, UTF-8 no BOM |
| 21 | in-toto | none local | Apache-2.0 | DEFERRED | n/a | Manifest already hashes inputs and output |
| 22 | SLSA provenance | spec only | Community spec | DEFERRED | n/a | No attestation emitter |
| 23 | ast-grep | none local | MIT | SKIPPED | n/a | External CLI; PEX scan is byte-level in `assets.py` |
| 24 | semgrep | none local | LGPL-2.1 | SKIPPED | n/a | External CLI; not adopted |
| 25 | xmlstarlet / lxml | lxml 6.2 in `D:\Claude\_Tools\venv` | MIT / GPL-2.0 | SKIPPED | n/a | FOMOD XML validated with stdlib `ElementTree` in `fomod.py` |
| 26 | schemathesis / jsonschema-rs | `jsonschema` in `D:\Claude\.venv-audit` | MIT | SKIPPED | n/a | Self-contained schema-lite validator in `manifest.py`; dev venv can cross-check |
| 27 | cue | none local | Apache-2.0 | SKIPPED | n/a | INI emitters stay template-driven |
| 28 | tree-sitter | none local | MIT | SKIPPED | n/a | Native dependency; targeted parsers are enough |
| 29 | regex-automata | none local | MIT/Apache-2.0 | SKIPPED | n/a | Python `re` on bounded input |
| 30 | xdelta3 | none local; PATH probe in `delta.py` | GPL-2.0 | APPLIED | n/a | Wrapper reports SKIP when the binary is absent; sidecar hashes always written |
| 31 | bsdiff / courgette | none local | BSD-2-Clause | SKIPPED | n/a | xdelta3 path is the supported one |
| 32 | libdeflate | none local | MIT | SKIPPED | n/a | zlib used for BA2 and snapshots |
| 33 | Oodle / Kraken | none local | Proprietary | SKIPPED | n/a | No decoder available |
| 34 | 7-Zip LZMA SDK | `D:\Claude\_Tools\bin\7z.cmd` | LGPL / BSD | REFERENCED | n/a | Present for release zips; new code does not invoke it |
| 35 | zstd dictionary training | none local | BSD-3-Clause | SKIPPED | n/a | zlib snapshots are adequate at current sizes |
| 36 | AFL++ / cargo-fuzz | none local | Apache-2.0 | DEFERRED | n/a | No fuzz harness yet |
| 37 | Atheris | none local | Apache-2.0 | DEFERRED | n/a | Planned parser fuzzing |
| 38 | Bogus / Faker | none local | MIT | REFERENCED | n/a | Fixtures are deterministic synthetic plugins written in tests, not Faker output |
| 39 | hyperfine | none local | MIT/Apache-2.0 | SKIPPED | n/a | No benchmark harness shipped yet |
| 40 | Criterion.rs / BenchmarkDotNet | none local | MIT/Apache-2.0 | SKIPPED | n/a | Rust/.NET-only |
| 41 | memray | none local | Apache-2.0 | DEFERRED | n/a | No profiler run recorded |
| 42 | pytest-xdist | `pytest` in `D:\Claude\.venv-audit` | MIT | DEFERRED | n/a | Suite runs in 1.76 s serially; xdist not needed yet |
| 43 | SARIF 2.1.0 | spec only | OASIS | APPLIED | n/a | `mergenasty/sarif.py`; `tools/run_gates.py --sarif` emits canonical JSON |
| 44 | ratatui / Textual | none local | MIT | SKIPPED | n/a | Plain-text `mergenasty/tui.py` plus stdlib web UI in `ui.py` |
| 45 | Graphviz / Mermaid CLI | none local | EPL-1.0 / MIT | APPLIED | n/a | `masters.to_mermaid` / `to_dot` emit text; no CLI binary needed |
| 46 | pandoc | none local | GPL-2.0 | SKIPPED | n/a | Docs authored directly |
| 47 | WiX / Inno Setup | none local | MS-RL / custom | SKIPPED | n/a | FOMOD is the delivery format |
| 48 | Sentry / OpenTelemetry | `opentelemetry` in `D:\Claude\.venv-audit` | MIT/Apache-2.0 | SKIPPED | n/a | No telemetry by design |
| 49 | Typst | none local | Apache-2.0 | SKIPPED | n/a | No PDF report requirement |
| 50 | just | `just.CMD` on PATH; `D:\Claude\Justfile` exists | MIT | REFERENCED | n/a | MERGEnasty has no justfile yet; commands are documented directly |

## Consulted references

| Reference | Path | License | Status | Use |
|---|---|---|---|---|
| CommonLibF4 (Luca) | `F:\Claude\Sources\CommonLibF4-Luca_mit` | MIT | REFERENCED | TES4 flag semantics (ESM 0x1, ESL 0x200, localized 0x80) |
| libpapyrus | `F:\Claude\Sources\libpapyrus_gpl3` | GPL-3.0 | REFERENCED | PEX layout checks; no code copied |
| Champollion | `F:\Claude\Sources\Champollion-1.3.2` | LGPL-3.0 | REFERENCED | PEX header/string-table expectations |
| nifskope_nif | `F:\Claude\Sources\nifskope_nif` | no top-level LICENSE | REFERENCED | NIF string table layout |
| Model and Material Fixes | `F:\Claude\Sources\Model and Material Fixes 111478 1.0.5_cc-by-nc-sa` | CC-BY-NC-SA | REFERENCED | BGSM texture slot ordering |
| f4se-code | `F:\Claude\Sources\f4se-code_mit` | MIT | REFERENCED | Runtime expectations only |
| creation-framework | `F:\Claude\Sources\creation-framework_mit` | MIT | REFERENCED | Fallback distribution concepts |
| modlist-companion | `F:\Claude\Sources\modlist-companion_gpl3` | GPL-3.0 | REFERENCED | Load-order UI ideas; no code copied |
| KC's FOMODs | `F:\Claude\Sources\KC's FOMODs` | KC-authored | FIXTURE | FOMOD XML layout; not modified |
| KC's Plugins Dubbed ESL FOMOD | `F:\Claude\Sources\KC's Plugins Dubbed ESL FOMOD` | KC-authored | FIXTURE | ESL conditional/typeDescriptor pattern |
| URC patch fixtures | `F:\Claude\Sources\URC Patch Blank...`, `...dferstat's URC Drawbridge...` | mod-page permissions | FIXTURE | Copied earlier with SHA-256 verification into `tests/fixtures` |

## Rules applied

- No file on `F:\` was modified; no downloaded `.exe` under `F:\Claude\Sources` was executed.
- No new third-party code was copied this pass. New modules are original and comment-free.
- `z3-solver`, `pyroaring`, `xxhash`, `zstandard` are not installed; every optional path degrades to a deterministic pure-Python result.
