"""
Deterministic FOMOD installer generator.

Reads a validated merge manifest and the staging folder the merge produced,
then emits fomod\\info.xml and fomod\\ModuleConfig.xml in the same layout KC's
SICKnasty Suite installers use. Every referenced source is checked against the
staging folder before anything is written, all ordering is explicit, and the
XML is UTF-8 without a BOM with LF line endings and no comments.
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ElementTree
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

from . import manifest as manifest_mod

AUTHOR = "KCisSICKnasty"
WEBSITE = "https://www.nexusmods.com/profile/kcissicknasty"
XML_DECLARATION = '<?xml version="1.0" encoding="utf-8"?>'
CONFIG_SCHEMA_URL = "http://qconsulting.ca/fo3/ModConfig5.0.xsd"
XSI_URL = "http://www.w3.org/2001/XMLSchema-instance"
BASE_MASTERS = {
    "fallout4.esm",
    "dlcrobot.esm",
    "dlccoast.esm",
    "dlcworkshop01.esm",
    "dlcworkshop02.esm",
    "dlcworkshop03.esm",
}
SYSTEM_ORDER = ("robco", "spid", "kid", "bos", "llos")
SYSTEM_LABELS = {
    "robco": "RobCo Patcher",
    "spid": "SPID Distribution",
    "kid": "KID Keywords",
    "bos": "Base Object Swapper",
    "llos": "Levelled List Injection",
}
SYSTEM_DIRS = {
    "robco": "F4SE\\Plugins\\RobCo_Patcher",
    "spid": "",
    "kid": "",
    "bos": "",
    "llos": "",
}


def _sha256_text(text: str) -> str:
    return manifest_mod.sha256_bytes(text.encode("utf-8"))


def _win(path: str) -> str:
    return path.replace("/", "\\").lstrip("\\")


def _strip_data(path: str) -> str:
    text = _win(path)
    if text.lower().startswith("data\\"):
        text = text[5:]
    return text


def _basename(path: str) -> str:
    return os.path.basename(_win(path))


def _stem(path: str) -> str:
    return os.path.splitext(_basename(path))[0]


def normalize_systems(systems: Optional[Sequence[str]]) -> Optional[List[str]]:
    if systems is None:
        return None
    if isinstance(systems, str):
        items = systems.split(",")
    else:
        items = list(systems)
    selected = []
    for item in items:
        name = str(item).strip().lower()
        if not name:
            continue
        if name not in SYSTEM_ORDER:
            raise ValueError(f"unknown fallback system: {item}")
        if name not in selected:
            selected.append(name)
    return [name for name in SYSTEM_ORDER if name in selected]


def _staging_index(root: str) -> Dict[str, str]:
    index: Dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace("\\", "/").lower()
            index[rel] = full
    return index


def _resolve_staged(source: str, index: Dict[str, str]) -> Optional[str]:
    candidates = []
    normalized = _strip_data(source).replace("\\", "/").lower()
    candidates.append(normalized)
    candidates.append("data/" + normalized)
    if normalized.startswith("data/"):
        candidates.append(normalized[5:])
    for candidate in candidates:
        found = index.get(candidate)
        if found is not None:
            return found
    return None


def _summary(data: Dict) -> str:
    plugin = data["output_plugin"]
    esl = data["esl_validation"]
    parts = [f"Merged plugin {plugin['filename']}"]
    if plugin["masters"]:
        parts.append(f"{len(plugin['masters'])} master(s)")
    if esl["flag_applied"]:
        parts.append("ESL-flagged light plugin")
    elif esl["eligible"]:
        parts.append("ESL-eligible full plugin")
    else:
        parts.append("full plugin")
    if data["asset_rewrites"]:
        parts.append(f"{len(data['asset_rewrites'])} asset rewrite(s)")
    if data["fallbacks"]:
        systems = ", ".join(name.upper() for name in SYSTEM_ORDER if any(item["system"] == name for item in data["fallbacks"]))
        parts.append(f"{systems} fallback config(s)")
    return "; ".join(parts) + "."


def _esl_note(data: Dict) -> str:
    esl = data["esl_validation"]
    if esl["flag_requested"] and not esl["flag_applied"]:
        return "ESL flag was requested but blocked; installed as a full plugin."
    if esl["flag_applied"]:
        return "Installed as an ESL-flagged light plugin."
    if esl["eligible"]:
        return "ESL-eligible but not flagged."
    return "Installed as a full plugin."


def _core_sources(data: Dict, index: Dict[str, str], missing: List[str]) -> List[str]:
    filename = data["output_plugin"]["filename"]
    if _resolve_staged(filename, index) is None:
        missing.append(filename)
    return [filename]


def _archive_sources(data: Dict, index: Dict[str, str]) -> List[str]:
    stem = _stem(data["output_plugin"]["filename"])
    candidates = []
    for item in data["asset_rewrites"]:
        if item["asset_type"] == "ba2":
            candidates.append(_strip_data(item["new_path"]))
    candidates.append(stem + " - Main.ba2")
    candidates.append(stem + " - Textures.ba2")
    found = []
    for name in candidates:
        if name in found:
            continue
        if _resolve_staged(name, index) is not None:
            found.append(name)
    return sorted(found, key=lambda item: item.lower())


def _fallback_groups(data: Dict, index: Dict[str, str], selected: Optional[List[str]],
                     missing: List[str]) -> List[Dict]:
    groups = []
    for system in SYSTEM_ORDER:
        if selected is not None and system not in selected:
            continue
        entries = [item for item in data["fallbacks"] if item["system"] == system]
        if not entries:
            continue
        plugins = []
        for item in sorted(entries, key=lambda entry: entry["output_file"].lower()):
            source = _strip_data(item["output_file"])
            if _resolve_staged(source, index) is None:
                missing.append(item["output_file"])
            plugins.append({
                "name": _stem(source),
                "source": source,
                "destination": source,
                "description": item["reason"],
                "sha256": item["sha256"],
            })
        groups.append({"name": SYSTEM_LABELS[system], "type": "SelectAny", "plugins": plugins})
    return groups


def _dependency_block(required_files: Sequence[str], recommended_via: Optional[str]) -> List[str]:
    lines: List[str] = []
    if required_files:
        lines.append("            <typeDescriptor>")
        lines.append("              <dependencyType>")
        lines.append('                <defaultType name="NotUsable" />')
        lines.append("                <patterns>")
        lines.append("                  <pattern>")
        lines.append('                    <dependencies operator="And">')
        for name in required_files:
            lines.append(f"                      <fileDependency file={quoteattr(name)} state=\"Active\" />")
        lines.append("                    </dependencies>")
        lines.append('                    <type name="Required" />')
        lines.append("                  </pattern>")
        lines.append("                </patterns>")
        lines.append("              </dependencyType>")
        lines.append("            </typeDescriptor>")
        return lines
    if recommended_via:
        lines.append("            <typeDescriptor>")
        lines.append("              <dependencyType>")
        lines.append('                <defaultType name="Optional" />')
        lines.append("                <patterns>")
        lines.append("                  <pattern>")
        lines.append('                    <dependencies operator="And">')
        lines.append(f"                      <fileDependency file={quoteattr(recommended_via)} state=\"Active\" />")
        lines.append("                    </dependencies>")
        lines.append('                    <type name="Recommended" />')
        lines.append("                  </pattern>")
        lines.append("                </patterns>")
        lines.append("              </dependencyType>")
        lines.append("            </typeDescriptor>")
        return lines
    lines.append("            <typeDescriptor>")
    lines.append('              <type name="Required" />')
    lines.append("            </typeDescriptor>")
    return lines


def _render_info(data: Dict, groups: Sequence[str]) -> str:
    lines = [XML_DECLARATION, "<fomod>"]
    lines.append(f"  <Name>{escape(_stem(data['output_plugin']['filename']))}</Name>")
    lines.append(f"  <Author>{escape(AUTHOR)}</Author>")
    lines.append(f"  <Version>{escape(str(data['tool_version']))}</Version>")
    lines.append(f"  <Website>{escape(WEBSITE)}</Website>")
    lines.append(f"  <Description>{escape(_summary(data))}</Description>")
    lines.append("  <Groups>")
    for name in groups:
        lines.append(f"    <element>{escape(name)}</element>")
    lines.append("  </Groups>")
    lines.append("</fomod>")
    return "\n".join(lines) + "\n"


def _render_module_config(data: Dict, steps: Sequence[Dict]) -> str:
    core_name = data["output_plugin"]["filename"]
    masters = [name for name in data["output_plugin"]["masters"] if name.lower() not in BASE_MASTERS]
    lines = [XML_DECLARATION]
    lines.append(f'<config xmlns:xsi={quoteattr(XSI_URL)} xsi:noNamespaceSchemaLocation={quoteattr(CONFIG_SCHEMA_URL)}>')
    lines.append(f"  <moduleName>{escape(_stem(core_name))}</moduleName>")
    lines.append('  <installSteps order="Explicit">')
    for step in steps:
        lines.append(f"    <installStep name={quoteattr(step['name'])}>")
        lines.append('      <optionalFileGroups order="Explicit">')
        for group in step["groups"]:
            lines.append(f"        <group name={quoteattr(group['name'])} type={quoteattr(group['type'])}>")
            lines.append('          <plugins order="Explicit">')
            for plugin in group["plugins"]:
                lines.append(f"            <plugin name={quoteattr(plugin['name'])}>")
                lines.append(f"              <description>{escape(plugin['description'])}</description>")
                lines.append("              <files>")
                lines.append(f"                <file source={quoteattr(plugin['source'])} destination={quoteattr(plugin['destination'])} priority=\"0\" />")
                lines.append("              </files>")
                if plugin.get("required_files"):
                    lines.extend(_dependency_block(plugin["required_files"], None))
                elif plugin.get("recommended_via"):
                    lines.extend(_dependency_block([], plugin["recommended_via"]))
                else:
                    lines.append("              <typeDescriptor>")
                    lines.append('                <type name="Optional" />')
                    lines.append("              </typeDescriptor>")
                lines.append("            </plugin>")
            lines.append("          </plugins>")
            lines.append("        </group>")
        lines.append("      </optionalFileGroups>")
        lines.append("    </installStep>")
    lines.append("  </installSteps>")
    lines.append("</config>")
    return "\n".join(lines) + "\n"


def _build_steps(data: Dict, sources: Dict[str, List[str]], fallback_groups: List[Dict]) -> List[Dict]:
    core_name = data["output_plugin"]["filename"]
    masters = [name for name in data["output_plugin"]["masters"] if name.lower() not in BASE_MASTERS]
    core_description = f"{core_name}. {_esl_note(data)}"
    core_plugin = {
        "name": _stem(core_name),
        "source": core_name,
        "destination": core_name,
        "description": core_description,
        "required_files": masters,
    }
    steps = [{
        "name": "Core Merged Plugin",
        "groups": [{"name": "Merged Plugin", "type": "SelectExactlyOne", "plugins": [core_plugin]}],
    }]
    archive_plugins = []
    for source in sources["archives"]:
        archive_plugins.append({
            "name": _stem(source),
            "source": source,
            "destination": source,
            "description": f"Archive packaged with {core_name}.",
            "recommended_via": core_name,
        })
    if archive_plugins:
        steps.append({
            "name": "BA2 Archives",
            "groups": [{"name": "Archives", "type": "SelectAny", "plugins": archive_plugins}],
        })
    if fallback_groups:
        for group in fallback_groups:
            for plugin in group["plugins"]:
                plugin["recommended_via"] = core_name
        steps.append({"name": "Optional Fallbacks", "groups": fallback_groups})
    return steps


def _validate_xml(text: str) -> None:
    if "<!--" in text:
        raise ValueError("generated XML contains a comment")
    ElementTree.fromstring(text)


def plan_fomod(data: Dict, staging_dir: str,
               systems: Optional[Sequence[str]] = None) -> Dict:
    staging = os.path.abspath(staging_dir)
    if not os.path.isdir(staging):
        raise ValueError(f"not a folder: {staging}")
    selected = normalize_systems(systems)
    esl = data["esl_validation"]
    if esl["flag_applied"] and (esl["out_of_bounds_formids"] or esl["xedit_error_count"] > 0):
        raise ValueError("manifest is ESL-inconsistent: flag applied with out-of-bounds FormIDs or xEdit errors")
    index = _staging_index(staging)
    missing: List[str] = []
    core = _core_sources(data, index, missing)
    archives = _archive_sources(data, index)
    fallback_groups = _fallback_groups(data, index, selected, missing)
    if missing:
        return {"ok": False, "missing_sources": sorted(set(missing)), "steps": [], "files": []}
    sources = {"core": core, "archives": archives}
    steps = _build_steps(data, sources, fallback_groups)
    groups = ["Core Merged Plugin"]
    if archives:
        groups.append("BA2 Archives")
    groups.extend(group["name"] for group in fallback_groups)
    info_text = _render_info(data, groups)
    config_text = _render_module_config(data, steps)
    _validate_xml(info_text)
    _validate_xml(config_text)
    plugin_count = sum(len(group["plugins"]) for step in steps for group in step["groups"])
    file_count = sum(len(plugin.get("files", [plugin])) for step in steps for group in step["groups"] for plugin in group["plugins"])
    files = [
        {"path": "fomod/info.xml", "sha256": _sha256_text(info_text), "bytes": len(info_text.encode("utf-8"))},
        {"path": "fomod/ModuleConfig.xml", "sha256": _sha256_text(config_text), "bytes": len(config_text.encode("utf-8"))},
    ]
    return {
        "ok": True,
        "staging_dir": staging,
        "steps": steps,
        "groups": groups,
        "sources": sources,
        "missing_sources": [],
        "info_text": info_text,
        "config_text": config_text,
        "files": files,
        "counts": {
            "steps": len(steps),
            "groups": sum(len(step["groups"]) for step in steps),
            "plugins": plugin_count,
            "files": file_count,
        },
    }


def _write_atomic(path: str, text: str) -> None:
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    temp_path = os.path.join(parent, "." + os.path.basename(path) + ".tmp")
    with open(temp_path, "wb") as handle:
        handle.write(text.encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp_path, path)


def build_fomod(manifest_path: str, out_dir: str, dry_run: bool = False,
                systems: Optional[Sequence[str]] = None) -> Dict:
    try:
        data = manifest_mod.load_manifest(manifest_path)
    except (OSError, ValueError) as exc:
        errors = getattr(exc, "errors", [str(exc)])
        return {"ok": False, "manifest_path": os.path.abspath(manifest_path), "errors": list(errors)}
    staging = os.path.abspath(out_dir)
    try:
        plan = plan_fomod(data, staging, systems)
    except ValueError as exc:
        return {"ok": False, "manifest_path": os.path.abspath(manifest_path), "errors": [str(exc)]}
    result = {
        "ok": bool(plan["ok"]),
        "dry_run": bool(dry_run),
        "manifest_path": os.path.abspath(manifest_path),
        "staging_dir": staging,
        "name": _stem(data["output_plugin"]["filename"]),
        "version": str(data["tool_version"]),
        "steps": [step["name"] for step in plan.get("steps", [])],
        "counts": plan.get("counts", {}),
        "files": plan.get("files", []),
        "missing_sources": plan.get("missing_sources", []),
        "written": [],
        "errors": [],
    }
    if not plan["ok"]:
        result["errors"] = [f"missing staged source: {name}" for name in plan["missing_sources"]]
        return result
    if dry_run:
        return result
    written = []
    for item in plan["files"]:
        target = os.path.join(staging, *item["path"].split("/"))
        text = plan["info_text"] if item["path"].endswith("info.xml") else plan["config_text"]
        _write_atomic(target, text)
        digest = manifest_mod.sha256_file(target)
        if digest != item["sha256"]:
            result["ok"] = False
            result["errors"].append(f"post-write hash mismatch: {item['path']}")
            return result
        written.append({"path": os.path.relpath(target, staging).replace("\\", "/"), "sha256": digest, "bytes": item["bytes"]})
    result["written"] = written
    return result
