import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mergenasty import gui as gui_mod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "F_Claude_Sources_URC_Patch_Blank_with_instructions_97850_1_0_1762275608__Leah's URC Patch Blank.esp")


def build_app():
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    return root, gui_mod.MergeNastyApp(root)


def test_window_and_bindings():
    previous = os.environ.get("APPDATA")
    with tempfile.TemporaryDirectory() as temp:
        os.environ["APPDATA"] = temp
        root, app = build_app()
        try:
            assert app.root.minsize() == (gui_mod.MIN_WIDTH, gui_mod.MIN_HEIGHT)
            assert app.root.title() == "MERGEnasty"
            assert app.status_var.get() == "Ready"
            assert app.esl_var.get() == "ESL 0 / 2048"
            assert app.exit_var.get() == "exit -"
            assert app.merge_btn.cget("state") == "normal"
            assert app.folder_list.size() == 0
            assert app.out_var.get().startswith(os.path.expanduser("~"))
            assert app.pack_ba2_var.get() is True
            assert app.fix_cubemaps_var.get() is True
            assert app.preserve_base_var.get() is False
            app.root.update_idletasks()
            app._reflow()
            for label in app._wrap_labels:
                assert int(label.cget("wraplength")) > 0
        finally:
            app._on_close()
        try:
            root.destroy()
        except Exception:
            pass
        assert os.path.isfile(os.path.join(temp, "MERGEnasty", "settings.json"))
        os.environ["APPDATA"] = previous if previous is not None else ""


def test_drop_plugin_and_archive_folder():
    previous = os.environ.get("APPDATA")
    with tempfile.TemporaryDirectory() as temp:
        os.environ["APPDATA"] = temp
        root, app = build_app()
        try:
            if not os.path.isfile(FIXTURE):
                assert True
            else:
                app._on_drop([FIXTURE])
                assert app.folder_list.size() == 1
                assert app.folder_list.get(0) == os.path.dirname(FIXTURE)
                app._on_drop([FIXTURE])
                assert app.folder_list.size() == 1
            app._set_status("Merging")
            assert app.status_var.get() == "Merging"
            app._set_status("Failed", 2)
            assert app.exit_var.get() == "exit 2"
        finally:
            app._on_close()
        try:
            root.destroy()
        except Exception:
            pass
        if previous is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = previous


def test_status_refresh_esl():
    previous = os.environ.get("APPDATA")
    with tempfile.TemporaryDirectory() as temp:
        os.environ["APPDATA"] = temp
        root, app = build_app()
        try:
            app._esl_used = 137
            app._refresh_status()
            assert app.esl_var.get() == "ESL 137 / 2048"
            app._set_status("Ready", 0)
            assert app.exit_var.get() == "exit 0"
        finally:
            app._on_close()
        try:
            root.destroy()
        except Exception:
            pass
        if previous is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = previous


def main():
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print("ok", test.__name__)
    print("ALL GUI TESTS PASSED", len(tests))


if __name__ == "__main__":
    main()
