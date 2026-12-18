"""
Delta patches and compressed rollback snapshots.

Binary deltas use xdelta3 when it is on PATH, with an explicit SKIP result when
it is not. A patch always carries a sidecar JSON record with the source, target
and delta SHA-256 values and the byte savings ratio, and applying a patch writes
to a temporary file and only replaces the target after the reconstructed hash
matches. Compressed rollback snapshots use zlib so they work with no external
tool at all.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import zlib
from typing import Dict, Optional

CHUNK = 1024 * 1024
XDELTA = "xdelta3"
SIDECAR_SUFFIX = ".json"


class DeltaError(Exception):
    pass


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def tool_path(name: str = XDELTA) -> Optional[str]:
    return shutil.which(name)


def available() -> bool:
    return tool_path() is not None


def _sidecar(patch_path: str) -> str:
    return patch_path + SIDECAR_SUFFIX


def _write_json(path: str, payload: Dict) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    temp_path = os.path.join(parent, "." + os.path.basename(path) + ".tmp")
    with open(temp_path, "wb") as handle:
        handle.write(text.encode("utf-8"))
    os.replace(temp_path, path)


def make_delta(old_file: str, new_file: str, patch_path: str,
               timeout: int = 600) -> Dict:
    for path in (old_file, new_file):
        if not os.path.isfile(path):
            return {"status": "FAILED", "reason": "missing input: %s" % path}
    executable = tool_path()
    if executable is None:
        return {
            "status": "SKIP",
            "reason": "xdelta3 is not on PATH; install it to create binary deltas",
            "old_file": os.path.abspath(old_file),
            "new_file": os.path.abspath(new_file),
        }
    os.makedirs(os.path.dirname(os.path.abspath(patch_path)) or ".", exist_ok=True)
    command = [executable, "-f", "-e", "-s", old_file, new_file, patch_path]
    try:
        completed = subprocess.run(command, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "FAILED", "reason": str(exc), "command": command}
    if completed.returncode != 0:
        return {
            "status": "FAILED",
            "reason": (completed.stderr or b"").decode("utf-8", "replace").strip(),
            "exit_code": completed.returncode,
            "command": command,
        }
    old_size = os.path.getsize(old_file)
    new_size = os.path.getsize(new_file)
    delta_size = os.path.getsize(patch_path)
    record = {
        "format": "xdelta3",
        "source_path": os.path.abspath(old_file),
        "source_sha256": sha256_file(old_file),
        "target_path": os.path.abspath(new_file),
        "target_sha256": sha256_file(new_file),
        "target_size": new_size,
        "delta_path": os.path.abspath(patch_path),
        "delta_sha256": sha256_file(patch_path),
        "delta_size": delta_size,
        "base_size": old_size,
        "savings_bytes": max(0, new_size - delta_size),
        "savings_ratio": round(delta_size / new_size, 6) if new_size else 0.0,
    }
    _write_json(_sidecar(patch_path), record)
    return {"status": "OK", **record}


def read_sidecar(patch_path: str) -> Optional[Dict]:
    path = _sidecar(patch_path)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def apply_delta(old_file: str, patch_path: str, out_path: str,
                expected_sha256: Optional[str] = None, timeout: int = 600) -> Dict:
    if not os.path.isfile(old_file):
        return {"status": "FAILED", "reason": "missing base: %s" % old_file}
    if not os.path.isfile(patch_path):
        return {"status": "FAILED", "reason": "missing patch: %s" % patch_path}
    record = read_sidecar(patch_path) or {}
    target_sha = (expected_sha256 or record.get("target_sha256") or "").lower()
    if expected_sha256 and record.get("target_sha256") and expected_sha256.lower() != record["target_sha256"].lower():
        return {"status": "FAILED", "reason": "expected hash does not match patch sidecar"}
    if record.get("source_sha256") and sha256_file(old_file) != record["source_sha256"]:
        return {"status": "FAILED", "reason": "base file hash does not match patch sidecar"}
    executable = tool_path()
    if executable is None:
        return {
            "status": "SKIP",
            "reason": "xdelta3 is not on PATH; cannot apply a binary delta",
            "patch": os.path.abspath(patch_path),
        }
    parent = os.path.dirname(os.path.abspath(out_path)) or "."
    os.makedirs(parent, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("wb", dir=parent, prefix=".delta-", suffix=".tmp", delete=False)
    temp_path = handle.name
    handle.close()
    try:
        command = [executable, "-f", "-d", "-s", old_file, patch_path, temp_path]
        completed = subprocess.run(command, capture_output=True, timeout=timeout)
        if completed.returncode != 0:
            return {
                "status": "FAILED",
                "reason": (completed.stderr or b"").decode("utf-8", "replace").strip(),
                "exit_code": completed.returncode,
                "command": command,
            }
        digest = sha256_file(temp_path)
        if target_sha and digest != target_sha:
            return {"status": "FAILED", "reason": "reconstructed hash mismatch",
                    "expected": target_sha, "actual": digest}
        os.replace(temp_path, out_path)
        temp_path = ""
        return {"status": "OK", "out_path": os.path.abspath(out_path), "sha256": digest,
                "bytes": os.path.getsize(out_path)}
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)


def compress_backup(source: str, out_path: str, level: int = 9) -> Dict:
    if not os.path.isfile(source):
        return {"status": "FAILED", "reason": "missing source: %s" % source}
    raw = open(source, "rb").read()
    packed = zlib.compress(raw, level)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "wb") as handle:
        handle.write(packed)
    record = {
        "format": "zlib",
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_size": len(raw),
        "packed_size": len(packed),
        "packed_sha256": hashlib.sha256(packed).hexdigest(),
    }
    _write_json(_sidecar(out_path), record)
    return {"status": "OK", **record}


def expand_backup(snapshot: str, out_path: str) -> Dict:
    if not os.path.isfile(snapshot):
        return {"status": "FAILED", "reason": "missing snapshot: %s" % snapshot}
    record = read_sidecar(snapshot) or {}
    try:
        raw = zlib.decompress(open(snapshot, "rb").read())
    except zlib.error as exc:
        return {"status": "FAILED", "reason": "corrupt snapshot: %s" % exc}
    digest = hashlib.sha256(raw).hexdigest()
    if record.get("source_sha256") and digest != record["source_sha256"]:
        return {"status": "FAILED", "reason": "snapshot hash mismatch",
                "expected": record["source_sha256"], "actual": digest}
    parent = os.path.dirname(os.path.abspath(out_path)) or "."
    os.makedirs(parent, exist_ok=True)
    temp_path = os.path.join(parent, "." + os.path.basename(out_path) + ".tmp")
    with open(temp_path, "wb") as handle:
        handle.write(raw)
    os.replace(temp_path, out_path)
    return {"status": "OK", "out_path": os.path.abspath(out_path), "sha256": digest,
            "bytes": len(raw)}
