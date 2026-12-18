from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict

DEFAULTS: Dict[str, Any] = {
    "window_width": 880,
    "window_height": 940,
    "output_folder": "",
    "master_folders": [],
    "pack_ba2": True,
    "fix_cubemaps": True,
    "preserve_base": False,
}


def settings_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "MERGEnasty", "settings.json")


def load() -> Dict[str, Any]:
    data = dict(DEFAULTS)
    data["master_folders"] = []
    try:
        with open(settings_path(), "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data
    for key, default in DEFAULTS.items():
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(default, bool):
            if isinstance(value, bool):
                data[key] = value
        elif isinstance(default, int):
            if isinstance(value, int) and not isinstance(value, bool):
                data[key] = value
        elif isinstance(default, str):
            if isinstance(value, str):
                data[key] = value
        elif isinstance(default, list):
            if isinstance(value, list):
                data[key] = [item for item in value if isinstance(item, str)]
    return data


def save(values: Dict[str, Any]) -> str:
    path = settings_path()
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    payload = {key: values[key] for key in sorted(DEFAULTS) if key in values}
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n",
                                         dir=folder, delete=False, suffix=".tmp")
    try:
        json.dump(payload, handle, indent=2, sort_keys=True, ensure_ascii=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        os.replace(handle.name, path)
    except OSError:
        try:
            handle.close()
        finally:
            if os.path.exists(handle.name):
                os.remove(handle.name)
        raise
    return path
