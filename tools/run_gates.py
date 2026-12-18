import argparse
import importlib.util
import json
import os
import subprocess
import sys
from typing import Dict, List, Optional, Sequence

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mergenasty import manifest as manifest_mod
from mergenasty import sarif as sarif_mod

DEFAULT_MANIFEST = os.path.join(ROOT, "tests", "fixtures", "sample-merge-manifest.json")
LINT_EXCLUDES = ("vendor/*", "legacy/*", "dist/*", "build/*", ".git/*")
ESL_MIN = 0x00000800
ESL_MAX = 0x00000FFF
ESL_CAPACITY = 2048


def _load_lint():
    path = os.path.join(ROOT, "tools", "check_no_comments.py")
    spec = importlib.util.spec_from_file_location("check_no_comments", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gate_comments(root: str) -> Dict:
    module = _load_lint()
    result = module.run(root, LINT_EXCLUDES)
    violations = result["violations"]
    return {
        "gate": "gate1-comments",
        "status": "PASS" if result["count"] == 0 else "FAIL",
        "detail": "%d file(s) scanned, %d comment violation(s)" % (result["scanned"], result["count"]),
        "violations": violations[:50],
        "count": result["count"],
    }


def gate_manifest(path: str) -> Dict:
    if not os.path.isfile(path):
        return {"gate": "gate2-manifest", "status": "FAIL",
                "detail": "manifest not found: %s" % path, "violations": [], "count": 1}
    try:
        data = manifest_mod.load_manifest(path)
    except (OSError, ValueError) as exc:
        errors = getattr(exc, "errors", [str(exc)])
        return {"gate": "gate2-manifest", "status": "FAIL",
                "detail": "; ".join(errors[:5]), "violations": errors, "count": len(errors)}
    problems: List[str] = []
    first = manifest_mod.dumps(data)
    second = manifest_mod.dumps(manifest_mod.canonicalize(data))
    if first != second:
        problems.append("canonical serialization is not stable")
    with open(path, "rb") as handle:
        on_disk = handle.read()
    if on_disk != first.encode("utf-8"):
        problems.append("file is not canonical UTF-8 LF JSON with sorted keys")
    if manifest_mod.compute_merge_id(data) != data.get("merge_id"):
        problems.append("merge_id does not match the input hashes")
    return {
        "gate": "gate2-manifest",
        "status": "PASS" if not problems else "FAIL",
        "detail": "schema valid, canonical, merge_id verified" if not problems else "; ".join(problems),
        "violations": problems,
        "count": len(problems),
    }


def gate_esl(data: Dict) -> Dict:
    esl = data.get("esl_validation", {}) or {}
    problems: List[str] = []
    if not isinstance(esl, dict):
        return {"gate": "gate3-esl", "status": "FAIL", "detail": "esl_validation is not an object",
                "violations": ["esl_validation"], "count": 1}
    targets = []
    for item in data.get("formid_remaps", []) or []:
        try:
            targets.append(int(str(item.get("new_formid", "0")), 16))
        except ValueError:
            problems.append("unparseable new_formid: %s" % item.get("new_formid"))
    unique = sorted(set(targets))
    declared = sorted(int(str(value), 16) for value in esl.get("out_of_bounds_formids", []) or [])
    outside = [value for value in unique if not (ESL_MIN <= value <= ESL_MAX)]
    problems.extend("FormID outside ESL range: 0x%08X" % value for value in outside)
    problems.extend("declared out-of-bounds FormID: 0x%08X" % value for value in declared)
    if len(unique) > ESL_CAPACITY:
        problems.append("new_record_count %d exceeds %d" % (len(unique), ESL_CAPACITY))
    if unique and int(esl.get("new_record_count", 0)) != len(unique):
        problems.append("new_record_count does not match formid_remaps")
    if esl.get("flag_applied") and (outside or declared or int(esl.get("xedit_error_count", 0)) > 0):
        problems.append("flag_applied is true while bounds or xEdit errors are present")
    if unique and esl.get("flag_applied"):
        if int(str(esl.get("min_new_formid", "0x0")), 16) != unique[0]:
            problems.append("min_new_formid does not match the remap plan")
        if int(str(esl.get("max_new_formid", "0x0")), 16) != unique[-1]:
            problems.append("max_new_formid does not match the remap plan")
    return {
        "gate": "gate3-esl",
        "status": "PASS" if not problems else "FAIL",
        "detail": "%d new FormID(s), bounds 0x00000800-0x00000FFF" % len(unique) if not problems
        else "; ".join(problems),
        "violations": problems,
        "count": len(problems),
    }


def gate_xedit(data: Dict, skip: bool, xedit: Optional[str], script: Optional[str]) -> Dict:
    declared = int((data.get("esl_validation", {}) or {}).get("xedit_error_count", 0))
    if skip:
        return {"gate": "gate4-xedit", "status": "SKIP",
                "detail": "xEdit run skipped by request; manifest declares %d error(s)" % declared,
                "violations": [], "count": 0}
    if declared:
        return {"gate": "gate4-xedit", "status": "FAIL",
                "detail": "manifest declares %d xEdit error(s)" % declared,
                "violations": ["xedit_error_count=%d" % declared], "count": declared}
    if not xedit:
        return {"gate": "gate4-xedit", "status": "SKIP",
                "detail": "no --xedit path supplied; manifest declares zero errors",
                "violations": [], "count": 0}
    if not os.path.isfile(xedit):
        return {"gate": "gate4-xedit", "status": "FAIL", "detail": "xEdit not found: %s" % xedit,
                "violations": ["missing xedit"], "count": 1}
    command = [xedit, "-fo4", "-autoload"]
    if script:
        command.append("-script:%s" % script)
    try:
        completed = subprocess.run(command, capture_output=True, timeout=1800, cwd=os.path.dirname(xedit))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"gate": "gate4-xedit", "status": "FAIL", "detail": str(exc),
                "violations": [str(exc)], "count": 1}
    stderr = (completed.stderr or b"").decode("utf-8", "replace")
    ok = completed.returncode == 0
    return {"gate": "gate4-xedit", "status": "PASS" if ok else "FAIL",
            "detail": "exit %d" % completed.returncode,
            "violations": [] if ok else [stderr[-500:] or "xEdit exit %d" % completed.returncode],
            "count": 0 if ok else 1}


def _sarif_results(gates: Sequence[Dict]) -> List[Dict]:
    mapping = {
        "gate1-comments": "MN001",
        "gate2-manifest": "MN002",
        "gate3-esl": "MN004",
        "gate4-xedit": "MN005",
    }
    results = []
    for gate in gates:
        if gate["status"] != "FAIL":
            continue
        rule = mapping.get(gate["gate"], "MN002")
        for index, item in enumerate(gate.get("violations") or [gate.get("detail", "failed")]):
            if isinstance(item, dict):
                uri = item.get("file", ".")
                line = int(item.get("line", 1))
                column = int(item.get("col", 1))
                message = "%s at %s" % (item.get("token_type", "violation"), item.get("text", ""))
            else:
                uri, line, column, message = ".", 1, 1, str(item)
            results.append(sarif_mod.make_result(rule, "error", message, uri, line, column))
    return results


def run_gates(root: str, manifest_path: str, skip_xedit: bool = False,
              xedit: Optional[str] = None, script: Optional[str] = None,
              sarif_path: Optional[str] = None) -> Dict:
    root = os.path.abspath(root)
    gates = [gate_comments(root)]
    data: Dict = {}
    manifest_gate = gate_manifest(manifest_path)
    gates.append(manifest_gate)
    if manifest_gate["status"] == "PASS":
        data = manifest_mod.load_manifest(manifest_path)
        gates.append(gate_esl(data))
    else:
        gates.append({"gate": "gate3-esl", "status": "FAIL",
                      "detail": "skipped because the manifest is invalid",
                      "violations": ["invalid manifest"], "count": 1})
    gates.append(gate_xedit(data, skip_xedit, xedit, script))
    failed = [gate for gate in gates if gate["status"] == "FAIL"]
    result = {
        "root": root,
        "manifest": os.path.abspath(manifest_path),
        "gates": gates,
        "passed": len(gates) - len(failed),
        "failed": len(failed),
        "status": "PASS" if not failed else "FAIL",
        "exit_code": 0 if not failed else 1,
    }
    if sarif_path:
        document = sarif_mod.build(sarif_mod.gate_rules(), _sarif_results(gates),
                                   tool_version="1.0.0",
                                   execution_successful=not failed)
        result["sarif"] = sarif_mod.write(sarif_path, document)
    return result


def _print_table(result: Dict) -> None:
    print("MERGEnasty gates")
    print("%-16s %-6s %s" % ("GATE", "STATUS", "DETAIL"))
    for gate in result["gates"]:
        print("%-16s %-6s %s" % (gate["gate"], gate["status"], gate["detail"]))
    print("result %s (%d passed, %d failed)" % (result["status"], result["passed"], result["failed"]))
    if result.get("sarif"):
        print("sarif %s" % result["sarif"]["path"])


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run MERGEnasty acceptance gates.")
    parser.add_argument("--path", default=ROOT)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--skip-xedit", action="store_true")
    parser.add_argument("--xedit")
    parser.add_argument("--xedit-script")
    parser.add_argument("--sarif")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = run_gates(args.path, args.manifest, args.skip_xedit, args.xedit,
                       args.xedit_script, args.sarif)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        _print_table(result)
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
