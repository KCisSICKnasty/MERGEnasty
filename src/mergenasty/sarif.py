"""
Canonical SARIF 2.1.0 diagnostics for MERGEnasty.

Gate failures, Papyrus collisions, ESL bounds violations and asset problems are
emitted as SARIF so VS Code, CI runners and other agents can render them without
parsing human text. Rules are sorted by id, results by rule id, URI and region,
and the document is serialized with sorted keys, two-space indentation, LF line
endings and no BOM, so repeated runs are byte-identical.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from typing import Dict, Iterable, List, Optional, Sequence

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_NAME = "MERGEnasty"
LEVELS = ("error", "warning", "note", "none")


def _level(value: str) -> str:
    normalized = str(value or "warning").lower()
    if normalized not in LEVELS:
        raise ValueError("unsupported SARIF level: %s" % value)
    return normalized


def make_rule(rule_id: str, name: str, description: str, level: str = "warning",
              help_uri: Optional[str] = None) -> Dict:
    rule = {
        "id": rule_id,
        "name": name,
        "shortDescription": {"text": description},
        "defaultConfiguration": {"level": _level(level)},
    }
    if help_uri:
        rule["helpUri"] = help_uri
    return rule


def make_result(rule_id: str, level: str, message: str, uri: str,
                line: int = 1, column: int = 1) -> Dict:
    return {
        "ruleId": rule_id,
        "level": _level(level),
        "message": {"text": message},
        "locations": [{
            "physicalLocation": {
                "artifactLocation": {"uri": str(uri).replace("\\", "/")},
                "region": {"startLine": max(1, int(line)), "startColumn": max(1, int(column))},
            }
        }],
    }


def build(rules: Sequence[Dict], results: Sequence[Dict], tool_version: str = "1.0.0",
          information_uri: str = "", execution_successful: bool = True) -> Dict:
    ordered_rules = sorted(rules, key=lambda item: str(item.get("id", "")))
    ordered_results = sorted(results, key=_result_key)
    driver = {
        "name": TOOL_NAME,
        "version": str(tool_version),
        "rules": ordered_rules,
    }
    if information_uri:
        driver["informationUri"] = information_uri
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [{
            "tool": {"driver": driver},
            "invocations": [{"executionSuccessful": bool(execution_successful)}],
            "results": ordered_results,
        }],
    }


def _result_key(item: Dict) -> tuple:
    location = (item.get("locations") or [{}])[0]
    physical = location.get("physicalLocation", {})
    region = physical.get("region", {})
    artifact = physical.get("artifactLocation", {})
    return (
        str(item.get("ruleId", "")),
        str(artifact.get("uri", "")).lower(),
        int(region.get("startLine", 1)),
        int(region.get("startColumn", 1)),
        str(item.get("message", {}).get("text", "")),
    )


def canonical_json(document: Dict) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write(path: str, document: Dict) -> Dict:
    text = canonical_json(document)
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("wb", dir=parent, prefix=".sarif-", suffix=".tmp", delete=False)
    temp_path = handle.name
    try:
        handle.write(text.encode("utf-8"))
        handle.flush()
        handle.close()
        os.replace(temp_path, path)
    except OSError:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise
    return {"path": os.path.abspath(path), "sha256": _sha256(text), "bytes": len(text.encode("utf-8"))}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def counts(document: Dict) -> Dict[str, int]:
    summary = {level: 0 for level in LEVELS}
    for run in document.get("runs", []):
        for item in run.get("results", []):
            summary[_level(item.get("level", "warning"))] += 1
    return summary


def gate_rules() -> List[Dict]:
    return [
        make_rule("MN001", "comments-in-script", "Script contains a comment", "error"),
        make_rule("MN002", "manifest-schema", "Merge manifest violates its schema", "error"),
        make_rule("MN003", "manifest-determinism", "Merge manifest is not byte-identical", "error"),
        make_rule("MN004", "esl-bounds", "ESL FormID outside 0x00000800-0x00000FFF", "error"),
        make_rule("MN005", "xedit-errors", "xEdit reported load or record errors", "error"),
        make_rule("MN006", "papyrus-conflict", "Conflicting PEX bodies or hardcoded FormIDs", "error"),
        make_rule("MN007", "papyrus-identical", "Identical PEX bodies shared by plugins", "note"),
        make_rule("MN008", "asset-missing", "Referenced asset path is missing", "error"),
        make_rule("MN009", "dds-invalid", "DDS header is malformed", "error"),
    ]
