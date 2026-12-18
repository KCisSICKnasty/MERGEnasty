"""
Deterministic merge-manifest helpers for MERGEnasty.

One manifest describes a single merge run: the inputs and their hashes, the
FormID remaps, the ESL gate result, asset rewrites, Papyrus collisions,
non-destructive fallback configs and the rollback plan. Canonical ordering and
stable serialization make two identical runs byte-identical, which is what the
round-trip and rollback gates rely on.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1.0.0"
SCHEMA_FILENAME = "merge-manifest.schema.json"
CHUNK = 1024 * 1024


def _resource_root() -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return str(getattr(sys, "_MEIPASS"))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


_REPO_ROOT = _resource_root()
SCHEMA_PATH = os.path.join(_REPO_ROOT, "schemas", SCHEMA_FILENAME)

FORMID_PATTERN = re.compile(r"^0x[0-9A-F]{8}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
DATETIME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


class ManifestError(ValueError):
    def __init__(self, path: str, errors: List[str]):
        self.path = path
        self.errors = list(errors)
        message = f"invalid merge manifest: {path}"
        if self.errors:
            message += " (" + "; ".join(self.errors[:5]) + ")"
        super().__init__(message)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def _validate_node(value: Any, schema: Dict, path: str, errors: List[str]) -> None:
    expected = schema.get("type")
    if expected is not None:
        options = expected if isinstance(expected, list) else [expected]
        if not any(_type_matches(value, option) for option in options):
            errors.append(f"{path}: expected type {'/'.join(options)}")
            return
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: expected const {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value {value!r} is not one of {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: shorter than {schema['minLength']} characters")
        pattern = schema.get("pattern")
        if pattern and re.search(pattern, value) is None:
            errors.append(f"{path}: does not match {pattern}")
        if schema.get("format") == "date-time" and DATETIME_PATTERN.match(value) is None:
            errors.append(f"{path}: not an ISO-8601 UTC timestamp")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if schema.get("uniqueItems") and len(value) != len({json.dumps(item, sort_keys=True) for item in value}):
            errors.append(f"{path}: duplicate items")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                _validate_node(item, item_schema, f"{path}[{index}]", errors)
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                errors.append(f"{path}.{name}: required property is missing")
        properties = schema.get("properties", {})
        for name, item in value.items():
            if name in properties:
                _validate_node(item, properties[name], f"{path}.{name}", errors)
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}.{name}: additional property is not allowed")


def load_schema(path: Optional[str] = None) -> Dict:
    schema_path = path or SCHEMA_PATH
    with open(schema_path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def validate_manifest(data: Any, schema_path: Optional[str] = None) -> List[str]:
    errors: List[str] = []
    if not isinstance(data, dict):
        return ["$: manifest must be a JSON object"]
    _validate_node(data, load_schema(schema_path), "$", errors)
    return errors


def compute_merge_id(data: Dict) -> str:
    inputs = sorted(data.get("inputs", []), key=lambda item: (item.get("load_order_index", 0), item.get("filename", "")))
    digest = hashlib.sha256()
    digest.update(b"mergenasty-merge-id\x00")
    digest.update(str(data.get("tool_version", "")).encode("utf-8"))
    digest.update(b"\x00")
    digest.update(str((data.get("output_plugin") or {}).get("filename", "")).encode("utf-8"))
    digest.update(b"\x00")
    for item in inputs:
        digest.update(str(item.get("filename", "")).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(item.get("sha256", "")).encode("ascii", "ignore"))
        digest.update(b"\n")
    return digest.hexdigest()


def canonicalize(data: Dict) -> Dict:
    result = json.loads(json.dumps(data))
    if isinstance(result.get("inputs"), list):
        result["inputs"] = sorted(result["inputs"], key=lambda item: (item.get("load_order_index", 0), item.get("filename", "")))
    if isinstance(result.get("formid_remaps"), list):
        result["formid_remaps"] = sorted(result["formid_remaps"], key=lambda item: (item.get("source_plugin", ""), item.get("old_formid", "")))
    if isinstance(result.get("asset_rewrites"), list):
        result["asset_rewrites"] = sorted(result["asset_rewrites"], key=lambda item: (item.get("asset_type", ""), item.get("old_path", "")))
    if isinstance(result.get("papyrus_collisions"), list):
        for item in result["papyrus_collisions"]:
            item["source_plugins"] = sorted(set(item.get("source_plugins", [])))
            item["body_sha256s"] = sorted(set(item.get("body_sha256s", [])))
            item["hardcoded_formids"] = sorted(set(item.get("hardcoded_formids", [])))
        result["papyrus_collisions"] = sorted(result["papyrus_collisions"], key=lambda item: item.get("script_name", ""))
    if isinstance(result.get("fallbacks"), list):
        result["fallbacks"] = sorted(result["fallbacks"], key=lambda item: (item.get("system", ""), item.get("output_file", "")))
    esl = result.get("esl_validation")
    if isinstance(esl, dict) and isinstance(esl.get("out_of_bounds_formids"), list):
        esl["out_of_bounds_formids"] = sorted(set(esl["out_of_bounds_formids"]))
    rollback = result.get("rollback")
    if isinstance(rollback, dict) and isinstance(rollback.get("entries"), list):
        rollback["entries"] = sorted(rollback["entries"], key=lambda item: item.get("original_path", ""))
    return result


def dumps(data: Dict) -> str:
    return json.dumps(canonicalize(data), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_manifest(path: str, data: Dict) -> Dict:
    text = dumps(data)
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("wb", dir=parent, prefix=".manifest-", suffix=".tmp", delete=False)
    temp_path = handle.name
    try:
        handle.write(text.encode("utf-8"))
        handle.flush()
        handle.close()
        os.replace(temp_path, path)
    except OSError:
        try:
            handle.close()
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        raise
    return {"path": os.path.abspath(path), "sha256": sha256_bytes(text.encode("utf-8")), "bytes": len(text.encode("utf-8"))}


def load_manifest(path: str, schema_path: Optional[str] = None) -> Dict:
    with open(path, "r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    errors = validate_manifest(data, schema_path)
    if errors:
        raise ManifestError(os.path.abspath(path), errors)
    return data
