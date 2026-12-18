import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mergenasty import settings as settings_mod
from mergenasty import theme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_contrast_targets():
    results = {row["name"]: row for row in theme.audit_text()}
    assert results["body on window"]["aa_text"] is True
    assert results["muted on window"]["aa_text"] is True
    assert results["muted on surface"]["aa_text"] is True
    assert results["white on primary button"]["aa_text"] is True
    assert results["selection ink on accent"]["aa_text"] is True
    assert results["white on primary hover"]["aa_large"] is True
    assert results["accent border on surface"]["aa_large"] is True
    assert results["log text on log surface"]["aaa_text"] is True


def test_tokens_are_hex_and_scaled():
    for name, value in theme.COLORS.items():
        assert value.startswith("#") and len(value) == 7, name
    levels = [theme.SPACING[key] for key in ("xs", "sm", "md", "lg", "xl", "xxl")]
    assert levels == sorted(levels) and len(set(levels)) == len(levels)
    sizes = [theme.TYPE_SCALE[key] for key in ("caption", "body", "subtitle", "title", "heading", "display", "hero")]
    assert sizes == sorted(sizes)


def test_settings_round_trip():
    previous = os.environ.get("APPDATA")
    with tempfile.TemporaryDirectory() as temp:
        os.environ["APPDATA"] = temp
        try:
            defaults = settings_mod.load()
            assert defaults["window_width"] == 880
            assert defaults["master_folders"] == []
            payload = dict(defaults)
            payload.update({
                "window_width": 1024,
                "window_height": 800,
                "output_folder": "D:\\Claude\\Claude outputs",
                "master_folders": ["D:\\Steam\\Fallout 4\\Data"],
                "pack_ba2": False,
            })
            path = settings_mod.save(payload)
            assert os.path.isfile(path)
            loaded = settings_mod.load()
            assert loaded["window_width"] == 1024
            assert loaded["window_height"] == 800
            assert loaded["output_folder"] == "D:\\Claude\\Claude outputs"
            assert loaded["master_folders"] == ["D:\\Steam\\Fallout 4\\Data"]
            assert loaded["pack_ba2"] is False
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
            assert text.endswith("\n")
            assert "\\\\u" not in text
            keys = list(json.loads(text).keys())
            assert keys == sorted(keys)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{ not json")
            fallback = settings_mod.load()
            assert fallback["window_width"] == 880
        finally:
            if previous is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = previous


def test_settings_ignores_wrong_types():
    previous = os.environ.get("APPDATA")
    with tempfile.TemporaryDirectory() as temp:
        os.environ["APPDATA"] = temp
        try:
            folder = os.path.join(temp, "MERGEnasty")
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as handle:
                json.dump({"window_width": "wide", "master_folders": ["ok", 5],
                           "pack_ba2": "yes", "output_folder": 7}, handle)
            loaded = settings_mod.load()
            assert loaded["window_width"] == 880
            assert loaded["master_folders"] == ["ok"]
            assert loaded["pack_ba2"] is True
            assert loaded["output_folder"] == ""
        finally:
            if previous is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = previous


def main():
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print("ok", test.__name__)
    print("ALL THEME/SETTINGS TESTS PASSED", len(tests))


if __name__ == "__main__":
    main()
