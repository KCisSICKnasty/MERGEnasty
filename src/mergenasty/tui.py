"""
Read-only Conflict Explorer for a validated merge manifest.

The default renderer is plain text so it works over SSH, in CI logs and in any
terminal without extra packages. It shows the merge summary and filterable
sections for FormID remaps, Papyrus collisions, asset rewrites, fallbacks and
rollback state, and never writes to the manifest or its plugins.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, Iterable, List, Optional, Sequence

SECTIONS = ("summary", "remaps", "papyrus", "assets", "fallbacks", "rollback")


def _hex(value) -> str:
    try:
        return "0x%08X" % (int(str(value), 16) & 0xFFFFFFFF)
    except (TypeError, ValueError):
        return str(value)


def _shorten(value: str, width: int) -> str:
    text = str(value)
    if width <= 0 or len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def _column(rows: Sequence[Sequence[str]], width: int, limit: int = 60) -> List[str]:
    if not rows:
        return ["  (none)"]
    widths = [0] * len(rows[0])
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(str(cell)))
    total = sum(widths) + 2 * (len(widths) - 1)
    scale = 1.0 if total <= width else max(0.2, (width - 2 * (len(widths) - 1)) / max(1, total))
    out = []
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            budget = max(3, min(limit, int(widths[index] * scale) + 1))
            cells.append(_shorten(cell, budget).ljust(budget))
        out.append("  " + "  ".join(cells).rstrip())
    return out


def summary_lines(manifest: Dict) -> List[str]:
    plugin = manifest.get("output_plugin", {}) or {}
    esl = manifest.get("esl_validation", {}) or {}
    rollback = manifest.get("rollback", {}) or {}
    flags = plugin.get("flags", {}) or {}
    esl_state = "ESL flagged" if esl.get("flag_applied") else (
        "ESL blocked" if esl.get("flag_requested") else "full plugin")
    return [
        "merge_id      %s" % (manifest.get("merge_id", "") or "(none)"),
        "output        %s" % (plugin.get("filename", "") or "(none)"),
        "tool_version  %s" % (manifest.get("tool_version", "") or "(none)"),
        "mode          %s" % (manifest.get("mode", "") or "(none)"),
        "flags         esm=%s esl=%s localized=%s" % (
            flags.get("esm"), flags.get("esl"), flags.get("localized")),
        "esl           %s (%s new records)" % (esl_state, esl.get("new_record_count", 0)),
        "inputs        %d" % len(manifest.get("inputs", []) or []),
        "remaps        %d" % len(manifest.get("formid_remaps", []) or []),
        "papyrus       %d" % len(manifest.get("papyrus_collisions", []) or []),
        "assets        %d" % len(manifest.get("asset_rewrites", []) or []),
        "fallbacks     %d" % len(manifest.get("fallbacks", []) or []),
        "rollback      %s (%d entries)" % (rollback.get("state", "n/a"),
                                           len(rollback.get("entries", []) or [])),
    ]


def section_rows(manifest: Dict, section: str) -> List[List[str]]:
    if section == "remaps":
        return [[str(item.get("source_plugin", "")), _hex(item.get("old_formid", "0")),
                 _hex(item.get("new_formid", "0")), str(item.get("record_type", "")),
                 str(item.get("editor_id", "")), str(item.get("reason", ""))]
                for item in manifest.get("formid_remaps", []) or []]
    if section == "papyrus":
        return [[str(item.get("script_name", "")), str(item.get("status", "")),
                 ",".join(item.get("source_plugins", []) or []),
                 ",".join(_hex(value) for value in item.get("hardcoded_formids", []) or [])]
                for item in manifest.get("papyrus_collisions", []) or []]
    if section == "assets":
        return [[str(item.get("asset_type", "")), str(item.get("old_path", "")),
                 str(item.get("new_path", "")), str(item.get("dest_sha256", ""))[:12]]
                for item in manifest.get("asset_rewrites", []) or []]
    if section == "fallbacks":
        return [[str(item.get("system", "")), str(item.get("output_file", "")),
                 str(item.get("reason", ""))[:60]]
                for item in manifest.get("fallbacks", []) or []]
    if section == "rollback":
        rollback = manifest.get("rollback", {}) or {}
        rows = [["state", str(rollback.get("state", "")), str(rollback.get("backup_dir", ""))]]
        for item in rollback.get("entries", []) or []:
            rows.append([str(item.get("action", "")), str(item.get("original_path", "")),
                         str(item.get("original_sha256", ""))[:12]])
        return rows
    return []


HEADERS = {
    "remaps": ["source_plugin", "old_formid", "new_formid", "type", "editor_id", "reason"],
    "papyrus": ["script", "status", "plugins", "hardcoded_formids"],
    "assets": ["type", "old_path", "new_path", "dest_sha256"],
    "fallbacks": ["system", "output_file", "reason"],
    "rollback": ["action", "path", "sha256"],
}


def _filter(rows: Iterable[Sequence[str]], query: str) -> List[List[str]]:
    needle = query.strip().lower()
    if not needle:
        return [list(row) for row in rows]
    return [list(row) for row in rows if any(needle in str(cell).lower() for cell in row)]


def render(manifest: Dict, section: str = "all", query: str = "", width: int = 120) -> str:
    lines = ["MERGEnasty Conflict Explorer", "=" * min(width, 30)]
    if section in ("all", "summary"):
        lines.extend(summary_lines(manifest))
        lines.append("")
    for name in SECTIONS[1:]:
        if section not in ("all", name):
            continue
        rows = _filter(section_rows(manifest, name), query)
        label = name.upper()
        count = len(rows)
        lines.append("%s (%d)" % (label, count))
        lines.append("-" * len("%s (%d)" % (label, count)))
        if rows:
            lines.extend(_column([HEADERS[name]] + rows, width))
        else:
            lines.append("  (none)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def load(path: str) -> Dict:
    import json
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def run(path: str, section: str = "all", query: str = "",
        stream=None, width: int = 120) -> int:
    stream = stream or sys.stdout
    try:
        manifest = load(path)
    except (OSError, ValueError) as exc:
        print("cannot read manifest: %s" % exc, file=sys.stderr)
        return 1
    if section not in ("all",) + SECTIONS:
        print("unknown section: %s" % section, file=sys.stderr)
        return 1
    stream.write(render(manifest, section, query, width))
    return 0
