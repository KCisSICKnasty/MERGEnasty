import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from mergenasty import manifest as manifest_mod

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
OUT = os.path.join(FIXTURES, "sample-merge-manifest.json")


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fixture_hash(name, fallback):
    for entry in sorted(os.listdir(FIXTURES)):
        if entry.lower().endswith(name.lower()):
            return manifest_mod.sha256_file(os.path.join(FIXTURES, entry))
    return _digest(fallback)


def build():
    input_a = _fixture_hash(".esp", "ModA.esp")
    output_hash = _digest("MERGEnasty.Sample.esp")
    data = {
        "schema_version": "1.0.0",
        "merge_id": "",
        "mode": "apply",
        "tool_version": "1.0.0",
        "output_plugin": {
            "filename": "MERGEnasty.Sample.esp",
            "path": "MERGEnasty.Sample.esp",
            "sha256": output_hash,
            "size_bytes": 4096,
            "flags": {"esm": False, "esl": True, "localized": False},
            "masters": ["Fallout4.esm", "ModA.esp", "ModB.esp"],
        },
        "inputs": [
            {
                "filename": "ModA.esp",
                "source_path": "inputs/ModA.esp",
                "sha256": input_a,
                "size_bytes": 2048,
                "load_order_index": 0,
                "record_count": 12,
            },
            {
                "filename": "ModB.esp",
                "source_path": "inputs/ModB.esp",
                "sha256": _digest("ModB.esp"),
                "size_bytes": 1024,
                "load_order_index": 1,
                "record_count": 4,
            },
        ],
        "formid_remaps": [
            {
                "source_plugin": "ModA.esp",
                "old_formid": "0x01000800",
                "new_formid": "0x00000800",
                "record_type": "WEAP",
                "editor_id": "SampleWeapon",
                "reason": "compact_esl",
            }
        ],
        "esl_validation": {
            "flag_requested": True,
            "flag_applied": True,
            "eligible": True,
            "min_new_formid": "0x00000800",
            "max_new_formid": "0x00000800",
            "new_record_count": 1,
            "out_of_bounds_formids": [],
            "xedit_error_count": 0,
        },
        "asset_rewrites": [
            {
                "asset_type": "nif",
                "old_path": "Meshes/ModA/Sample.nif",
                "new_path": "Meshes/ModA/Sample.nif",
                "source_sha256": _digest("Meshes/ModA/Sample.nif"),
                "dest_sha256": _digest("Meshes/ModA/Sample.nif"),
            }
        ],
        "papyrus_collisions": [
            {
                "script_name": "ModA:SampleScript",
                "status": "identical",
                "source_plugins": ["ModA.esp", "ModB.esp"],
                "body_sha256s": [_digest("ModA:SampleScript")],
                "hardcoded_formids": [],
            }
        ],
        "fallbacks": [
            {
                "system": "robco",
                "output_file": "F4SE/Plugins/RobCo_Patcher/formList/MERGEnasty_Sample.ini",
                "sha256": _digest("robco-sample"),
                "reason": "Keep shared FormList edits out of the merged plugin.",
            }
        ],
        "rollback": {
            "enabled": True,
            "backup_dir": None,
            "state": "pending",
            "restored_at_utc": None,
            "entries": [],
        },
    }
    data["merge_id"] = manifest_mod.compute_merge_id(data)
    errors = manifest_mod.validate_manifest(data)
    if errors:
        raise SystemExit("sample manifest is invalid: " + "; ".join(errors))
    written = manifest_mod.write_manifest(OUT, data)
    print(json.dumps({"path": written["path"], "sha256": written["sha256"],
                      "bytes": written["bytes"], "errors": errors}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(build())
