"""
Resolves the MERGEnasty install root, whether running as plain .py files
(src/mergenasty/... next to an assets/ folder) or frozen into a single
.exe by PyInstaller (where bundled data lands under sys._MEIPASS)."""
import os
import sys


def base_dir() -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def assets_dir() -> str:
    return os.path.join(base_dir(), "assets")


def texconv_path() -> str:
    """Path to the bundled texconv.exe (Microsoft's DirectXTex command-line
    texture converter, MIT licensed -- see assets/tools/texconv/LICENSE),
    used by assets.py to fix malformed cubemap DDS files (see
    _fix_cubemaps_if_needed). Bundled the same way as the app icon/fonts, so
    it Just Works in both plain-.py and frozen-.exe form -- no separate
    install step for the user."""
    return os.path.join(assets_dir(), "tools", "texconv", "texconv.exe")
