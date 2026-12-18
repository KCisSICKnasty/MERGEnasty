"""
Console fallback front-end, used automatically when Tkinter isn't available
on the machine running MERGEnasty. Same underlying engine as the GUI --
nothing about the merge logic differs.
"""
from __future__ import annotations

import os
import sys

from . import main as mn

BANNER = r"""
  __  __ ____ ____   ____ ____  _   _  __       __
 |  \/  |  _ \  _ \ / ___| ___|| \ | |/ _\     / /___
 | |\/| | | | | | | | |  |  _|  |  \| |\ \    / / _ \
 | |  | | |_| |_| | |_| | |__| | . ` | \ \  / / (_) |
 |_|  |_|____/____/ \____|____/|_|\__|_|  \_\/ \___/
        M E R G E n a s t y  (console mode)
"""


def _prompt_folders():
    folders = []
    print("Enter mod folder paths one at a time (each containing that mod's")
    print("plugin plus its own assets). Leave blank and press Enter when done.\n")
    while True:
        path = input(f"Mod folder #{len(folders) + 1} (or Enter to finish): ").strip().strip('"')
        if not path:
            if len(folders) >= 2:
                break
            print("Need at least two mod folders to merge.")
            continue
        if not os.path.isdir(path):
            print(f"  Not a folder: {path}")
            continue
        folders.append(path)
    return folders


def ask_esl_console(result) -> bool:
    print()
    print(f"This merge QUALIFIES for the ESL (light master) flag.")
    print(f"Highest new-record object ID used: 0x{result.max_new_object_id:X} (limit 0xFFF).")
    for c in result.cautions:
        print("Note:", c)
    answer = input("Flag it as ESL now? [y/N]: ").strip().lower()
    return answer.startswith("y")


def _prompt_master_folders():
    print("\nOptional: folder(s) to search for baseline master files (e.g. your")
    print("Fallout 4\\Data folder). Lets MERGEnasty keep BOTH mods' edits when two")
    print("of them change different fields of the same overridden record, instead")
    print("of only the last-loaded one's edit surviving. Leave blank to skip.\n")
    folders = []
    while True:
        path = input(f"Master search folder #{len(folders) + 1} (or Enter to finish): ").strip().strip('"')
        if not path:
            break
        if not os.path.isdir(path):
            print(f"  Not a folder: {path}")
            continue
        folders.append(path)
    return folders


def _prompt_yes_no(question: str, default_yes: bool) -> bool:
    suffix = "[Y/n]" if default_yes else "[y/N]"
    answer = input(f"{question} {suffix}: ").strip().lower()
    if not answer:
        return default_yes
    return answer.startswith("y")


def _prompt_optional_path(question: str):
    while True:
        path = input(question).strip().strip('"')
        if not path:
            return None
        if os.path.isfile(path):
            return path
        print(f"  Not a file: {path}")


def _prompt_consumed_maps():
    maps = []
    while True:
        path = _prompt_optional_path(f"Other job's rename map #{len(maps) + 1} (or Enter to finish): ")
        if not path:
            return maps
        maps.append(path)


def main():
    print(BANNER)
    folders = _prompt_folders()
    master_folders = _prompt_master_folders()
    name = input("\nName for the merged plugin (no extension): ").strip()
    default_out = os.path.join(os.path.expanduser("~"), "Desktop", "MERGEnasty Output")
    out_dir = input(f"Output folder [{default_out}]: ").strip() or default_out
    print()
    pack_ba2 = _prompt_yes_no(
        "Pack non-texture assets into a Main.ba2? (No leaves everything loose)", default_yes=True)
    fix_cubemaps = _prompt_yes_no("Automatically fix malformed cubemap textures?", default_yes=True)

    preserve_base = _prompt_yes_no(
        "Merge INTO an existing plugin (keep the FIRST folder's FormIDs; name must match it)?", default_yes=False)
    rename_map_path = _prompt_optional_path("Rename map from an earlier run of this same merge (or Enter to skip): ")
    consumed_maps = _prompt_consumed_maps()

    print("\nWorking...\n")
    result = mn.run_merge(folders, name, out_dir, ask_esl_console, log=print,
                           master_search_folders=master_folders or None,
                           pack_general_into_ba2=pack_ba2, fix_cubemaps=fix_cubemaps,
                           rename_map_import_path=rename_map_path,
                           consumed_plugin_rename_maps=consumed_maps or None,
                           preserve_base_formids=preserve_base)

    if not result.ok:
        print("\nMERGE FAILED:\n" + result.error)
        sys.exit(1)

    print()
    print(result.warnings_text)
    print()
    print(f"Done. Package written to: {result.output_dir}")
    print(f"Zip: {result.zip_path}")


if __name__ == "__main__":
    main()
