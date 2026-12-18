"""
ESL (light master) eligibility check for a merged Fallout 4 plugin.

We deliberately do NOT trust the HEDR "Next Object ID" counter -- it's a
Creation-Kit editing convenience, not something the game enforces, and
tools (zMerge included) are not always careful about keeping it accurate.
Instead we scan every actual record's own FormID and find the true highest
"new record" object id.

Rule (confirmed against Bethesda's own ESL documentation and the community
ESL-checker tooling): a plugin can carry the ESL flag only if every record
it *defines itself* (i.e. every FormID whose index byte equals this file's
own "self" index) has an object-id (low 3 bytes) no greater than 0xFFF.
That gives a maximum of 4096 new records (object ids 0x000-0xFFF), matching
the FE-prefixed short-form FormID space other plugins will see this file's
records as. Overriding an existing master's record never counts against
this limit -- only genuinely new records do.

We also flag (but do not hard-block on) new CELL/WRLD records, since some
long-standing community guidance treats those as risky in a light plugin;
FO4 itself has been reported to tolerate it, but we'd rather the user make
an informed call than find out the hard way.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from .binary import Plugin


@dataclass
class EslCheckResult:
    eligible: bool
    max_new_object_id: int
    new_record_count: int
    reasons_blocking: List[str] = field(default_factory=list)
    cautions: List[str] = field(default_factory=list)


def check_eligibility(plugin: Plugin) -> EslCheckResult:
    self_index = len(plugin.masters)
    max_obj = 0
    new_count = 0
    has_new_cell_or_wrld = False

    for rec in plugin.iter_records():
        idx = rec.form_id >> 24
        local = rec.form_id & 0x00FFFFFF
        if idx == self_index:
            new_count += 1
            if local > max_obj:
                max_obj = local
            if rec.type in (b"CELL", b"WRLD"):
                has_new_cell_or_wrld = True

    reasons = []
    if max_obj > 0xFFF:
        reasons.append(
            f"Highest new-record object ID is 0x{max_obj:X}, which exceeds "
            f"the ESL limit of 0xFFF (4096 new records)."
        )

    cautions = []
    if has_new_cell_or_wrld:
        cautions.append(
            "This merge defines new CELL/WRLD records. Some ESL guidance "
            "treats new cells/worldspaces in a light plugin as risky. "
            "Fallout 4 has generally tolerated this, but review with xEdit "
            "if you're unsure."
        )

    return EslCheckResult(
        eligible=(len(reasons) == 0),
        max_new_object_id=max_obj,
        new_record_count=new_count,
        reasons_blocking=reasons,
        cautions=cautions,
    )


def apply_esl_flag(plugin: Plugin) -> None:
    plugin.header.flags |= 0x00000200
