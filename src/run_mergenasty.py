"""
MERGEnasty entry point. Scriptable subcommands run first; otherwise the
graphical front end, falling back to the console front end when Tkinter
isn't available on this Python install.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

COMMANDS = {
    "inspect", "esl", "merge", "manifest", "rollback", "verify",
    "resolve-masters", "prove-formids", "tui", "ui", "delta",
}


def _hide_console():
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes
        handle = ctypes.windll.kernel32.GetConsoleWindow()
        if handle:
            ctypes.windll.user32.ShowWindow(handle, 0)
    except Exception:
        pass


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("--version", "-V"):
        from mergenasty import __version__
        print("MERGEnasty %s" % __version__)
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "--dry-run":
        from mergenasty.cli import dry_run_summary
        target = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
            os.getcwd(), "tests", "fixtures", "sample-merge-manifest.json")
        return dry_run_summary(target, "--json" in sys.argv[3:])
    if len(sys.argv) > 1 and sys.argv[1] in ("--update-headers", "--update-headers-dry-run"):
        from mergenasty.esp.header_version import update_headers
        update_headers(sys.argv[2:], dry_run=sys.argv[1].endswith("dry-run"))
        return 0
    if len(sys.argv) > 1 and (sys.argv[1] in COMMANDS or sys.argv[1] in ("-h", "--help", "help")):
        from mergenasty.cli import main as cli_main
        if sys.argv[1] in ("help",):
            sys.argv[1] = "--help"
        sys.exit(cli_main(sys.argv[1:]))
    _hide_console()
    try:
        import tkinter
    except ImportError:
        from mergenasty import console
        console.main()
        return 0

    try:
        from mergenasty import gui
        gui.main()
    except Exception as e:
        print(f"GUI failed to start ({e}); falling back to console mode.\n")
        from mergenasty import console
        console.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
