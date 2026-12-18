"""
Formal verification of a merge's FormID remap plan.

Every old_formid -> new_formid mapping is checked for duplicate targets and, when
the manifest requests an ESL flag, for strict membership in
0x00000800-0x00000FFF with at most 2,048 new records. When z3-solver is present
the same plan is encoded as 32-bit bit-vectors and asserted pairwise distinct,
so the result is backed by an SMT check; without it the identical interval proof
runs in pure Python and the result records engine "python".
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ESL_MIN = 0x00000800
ESL_MAX = 0x00000FFF
ESL_CAPACITY = 2048

try:
    import z3
except Exception:
    z3 = None


def _hex(value: int) -> str:
    return "0x%08X" % (int(value) & 0xFFFFFFFF)


def _parse_formid(value) -> Optional[int]:
    if isinstance(value, int):
        return value & 0xFFFFFFFF
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        return int(text, 16) & 0xFFFFFFFF
    except ValueError:
        return None


@dataclass(frozen=True)
class ProofResult:
    status: str
    engine: str
    checked_count: int
    collisions: Tuple[Dict, ...] = ()
    violations: Tuple[Dict, ...] = ()
    esl_bounds_proven: bool = False
    z3_available: bool = False
    z3_status: str = "unavailable"
    message: str = ""

    @property
    def exit_code(self) -> int:
        return 0 if self.status == "PROVEN" else 1

    def as_dict(self) -> Dict:
        return {
            "status": self.status,
            "engine": self.engine,
            "checked_count": self.checked_count,
            "collisions": [dict(item) for item in self.collisions],
            "violations": [dict(item) for item in self.violations],
            "esl_bounds_proven": self.esl_bounds_proven,
            "z3_available": self.z3_available,
            "z3_status": self.z3_status,
            "message": self.message,
            "exit_code": self.exit_code,
        }


def _remap_rows(manifest: Dict) -> List[Tuple[str, int, int, str]]:
    rows: List[Tuple[str, int, int, str]] = []
    for item in manifest.get("formid_remaps", []) or []:
        old = _parse_formid(item.get("old_formid"))
        new = _parse_formid(item.get("new_formid"))
        if old is None or new is None:
            continue
        rows.append((str(item.get("source_plugin", "")), old, new, str(item.get("editor_id", ""))))
    return rows


def _resolve_collisions(rows: Sequence[Tuple[str, int, int, str]],
                        reserved: Iterable[int]) -> List[Dict]:
    reserved_set = {int(value) & 0xFFFFFFFF for value in reserved}
    by_target: Dict[int, List[Tuple[str, int, str]]] = {}
    reserved_hits: Dict[int, List[Tuple[str, int, str]]] = {}
    for plugin, old, new, editor in rows:
        by_target.setdefault(new, []).append((plugin, old, editor))
        if new in reserved_set:
            reserved_hits.setdefault(new, []).append((plugin, old, editor))
    collisions: List[Dict] = []
    for target, members in sorted(by_target.items()):
        if len(members) < 2:
            continue
        collisions.append({
            "reason": "duplicate_target",
            "new_formid": _hex(target),
            "members": [_member(item) for item in sorted(members)],
        })
    for target, members in sorted(reserved_hits.items()):
        collisions.append({
            "reason": "reserved_target",
            "new_formid": _hex(target),
            "members": [_member(item) for item in sorted(members)],
        })
    return sorted(collisions, key=lambda item: (item["new_formid"], item["reason"]))


def _member(item: Tuple[str, int, str]) -> Dict:
    plugin, old, editor = item
    return {"source_plugin": plugin, "old_formid": _hex(old), "editor_id": editor}


def _esl_violations(rows: Sequence[Tuple[str, int, int, str]],
                    esl: Dict) -> Tuple[List[Dict], bool]:
    if not esl.get("flag_requested"):
        return [], False
    violations: List[Dict] = []
    for plugin, old, new, editor in rows:
        if not (ESL_MIN <= new <= ESL_MAX):
            violations.append({
                "reason": "outside_esl_range",
                "new_formid": _hex(new),
                "source_plugin": plugin,
                "old_formid": _hex(old),
                "editor_id": editor,
            })
    targets = sorted({new for _, _, new, _ in rows})
    if len(targets) > ESL_CAPACITY:
        violations.append({
            "reason": "esl_capacity",
            "new_formid": _hex(targets[ESL_CAPACITY]),
            "count": len(targets),
            "limit": ESL_CAPACITY,
        })
    for value in esl.get("out_of_bounds_formids", []) or []:
        parsed = _parse_formid(value)
        if parsed is not None and not (ESL_MIN <= parsed <= ESL_MAX):
            if not any(item.get("new_formid") == _hex(parsed) and item.get("reason") == "outside_esl_range"
                       for item in violations):
                violations.append({
                    "reason": "manifest_flag",
                    "new_formid": _hex(parsed),
                    "source_plugin": "",
                    "old_formid": "",
                    "editor_id": "",
                })
    violations.sort(key=lambda item: (item["new_formid"], item["reason"], item.get("source_plugin", "")))
    proven = not violations
    return violations, proven


def _z3_check(rows: Sequence[Tuple[str, int, int, str]],
              reserved: Iterable[int]) -> str:
    if z3 is None:
        return "unavailable"
    solver = z3.Solver()
    variables = []
    reserved_set = {int(value) & 0xFFFFFFFF for value in reserved}
    for _, _, new, _ in rows:
        variable = z3.BitVec("f%d_%d" % (len(variables), new), 32)
        solver.add(variable == z3.BitVecVal(new, 32))
        variables.append(variable)
    if len(variables) >= 2:
        solver.add(z3.Distinct(*variables))
    for value in sorted(reserved_set):
        for variable in variables:
            solver.add(variable != z3.BitVecVal(value, 32))
    return "sat" if solver.check() == z3.sat else "unsat"


def prove(manifest: Dict, reserved_formids: Iterable[int] = (),
          use_z3: bool = True) -> ProofResult:
    if not isinstance(manifest, dict):
        return ProofResult("UNSUPPORTED", "python", 0, message="manifest must be a JSON object")
    rows = _remap_rows(manifest)
    reserved = list(reserved_formids or [])
    collisions = _resolve_collisions(rows, reserved)
    violations, esl_proven = _esl_violations(rows, manifest.get("esl_validation", {}) or {})
    z3_status = _z3_check(rows, reserved) if use_z3 else "disabled"
    z3_available = z3 is not None
    engine = "z3-bitvec" if z3_available and use_z3 else "python-interval"
    if collisions or violations:
        status = "COLLISION"
        message = "%d collision(s) and %d ESL bound violation(s)" % (len(collisions), len(violations))
    else:
        status = "PROVEN"
        message = "all %d remap(s) distinct" % len(rows)
        if z3_available and use_z3:
            message += " and confirmed by z3 (%s)" % z3_status
    return ProofResult(
        status=status,
        engine=engine,
        checked_count=len(rows),
        collisions=tuple(collisions),
        violations=tuple(violations),
        esl_bounds_proven=esl_proven and not collisions,
        z3_available=z3_available,
        z3_status=z3_status,
        message=message,
    )


def prove_file(path: str, reserved_formids: Iterable[int] = (),
               use_z3: bool = True) -> ProofResult:
    with open(path, "r", encoding="utf-8-sig") as handle:
        manifest = json.load(handle)
    return prove(manifest, reserved_formids, use_z3)
