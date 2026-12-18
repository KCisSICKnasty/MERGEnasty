from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
from typing import List, Optional

from . import dnd
from . import fomod_import
from . import fonts
from . import paths
from . import settings as settings_mod
from . import theme
from . import main as mn

APP_TITLE = "MERGEnasty"
ICON_PATH = os.path.join(paths.assets_dir(), "mergenasty.ico")
LOGO_PATH = os.path.join(paths.assets_dir(), "logo.png")
PLUGIN_EXTS = (".esp", ".esm", ".esl")
ARCHIVE_EXTS = (".zip", ".7z", ".rar")
DEFAULT_OUTPUT = os.path.join(os.path.expanduser("~"), "Desktop", "MERGEnasty Output")
MIN_WIDTH = 700
MIN_HEIGHT = 720


class MergeNastyApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.prefs = settings_mod.load()
        self.root.title(APP_TITLE)
        try:
            if os.path.exists(ICON_PATH):
                self.root.iconbitmap(ICON_PATH)
                self.root.wm_iconbitmap(ICON_PATH)
        except tk.TclError:
            pass

        ui_family, number_family = fonts.load_ui_fonts()
        self.ui_family = ui_family or "Segoe UI"
        self.number_family = number_family or self.ui_family
        self.ui_font = (self.ui_family, theme.TYPE_SCALE["body"])
        self.ui_font_small = (self.ui_family, theme.TYPE_SCALE["caption"])
        self.ui_font_bold = (self.ui_family, theme.TYPE_SCALE["subtitle"], "bold")
        self.number_font = (self.number_family, theme.TYPE_SCALE["subtitle"])
        self.primary_font = (self.ui_family, 14, "bold")
        self.display_font = (self.number_family, theme.TYPE_SCALE["display"], "bold")

        self.root.configure(bg=theme.COLORS["bg"])
        self._apply_geometry()

        self._wrap_labels: List[tk.Label] = []
        self._logo_image = None
        self._drop_target: Optional[dnd.WindowsDropTarget] = None
        self._esl_used = 0
        self._last_exit = None
        self._configure_styles()

        self._esl_question_q: "queue.Queue" = queue.Queue()
        self._build_widgets()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Configure>", self._reflow)
        self.root.after(120, self._attach_drop_target)
        self.root.after(150, self._poll_esl_questions)

    def _apply_geometry(self):
        width = int(self.prefs.get("window_width") or 880)
        height = int(self.prefs.get("window_height") or 940)
        width = max(MIN_WIDTH, width)
        height = max(MIN_HEIGHT, height)
        width = min(width, self.root.winfo_screenwidth() - 40)
        height = min(height, self.root.winfo_screenheight() - 60)
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 3)
        self.root.geometry("%dx%d+%d+%d" % (width, height, x, y))
        self.root.minsize(MIN_WIDTH, MIN_HEIGHT)

    def _configure_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        colors = theme.COLORS
        style.configure(
            "MN.Vertical.TScrollbar",
            background=colors["surface_alt"],
            troughcolor=colors["bg"],
            bordercolor=colors["border"],
            arrowcolor=colors["ink_muted"],
            lightcolor=colors["surface_alt"],
            darkcolor=colors["surface_alt"],
            gripcount=0,
            relief="flat",
        )
        style.map("MN.Vertical.TScrollbar", background=[("active", colors["border"])])

    def _labeled(self, parent, text, muted=False, bold=False,
                 size=None, fg=None, bg=None) -> tk.Label:
        family = self.ui_family
        points = size or theme.TYPE_SCALE["body"]
        font = (family, points, "bold") if bold else (family, points)
        label = tk.Label(
            parent,
            text=text,
            font=font,
            fg=fg or (theme.COLORS["ink_muted"] if muted else theme.COLORS["ink"]),
            bg=bg or theme.COLORS["bg"],
            justify="left",
            anchor="w",
        )
        self._wrap_labels.append(label)
        return label

    def _entry(self, parent, width, textvariable=None) -> tk.Entry:
        colors = theme.COLORS
        return tk.Entry(
            parent,
            font=self.ui_font,
            width=width,
            textvariable=textvariable,
            bg=colors["surface"],
            fg=colors["ink"],
            insertbackground=colors["ink"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=colors["border"],
            highlightcolor=colors["border_focus"],
            disabledbackground=colors["surface"],
            disabledforeground=colors["ink_muted"],
        )

    def _button(self, parent, text, command, primary=False, font=None, width=None) -> tk.Button:
        colors = theme.COLORS
        options = {
            "text": text,
            "command": command,
            "font": font or self.ui_font,
            "relief": "flat",
            "bd": 0,
            "highlightthickness": 0,
            "cursor": "hand2",
            "padx": theme.SPACING["md"],
            "pady": theme.SPACING["sm"] if not primary else 10,
            "anchor": "center",
        }
        if width:
            options["width"] = width
        if primary:
            button = tk.Button(parent, bg=colors["primary"], fg=colors["white"],
                               activebackground=colors["primary_active"],
                               activeforeground=colors["white"], **options)
            button.bind("<Enter>", lambda event: self._tint(button, colors["primary_hover"]))
            button.bind("<Leave>", lambda event: self._tint(button, colors["primary"]))
        else:
            button = tk.Button(parent, bg=colors["surface_alt"], fg=colors["ink"],
                               activebackground=colors["border"],
                               activeforeground=colors["ink"], **options)
            button.bind("<Enter>", lambda event: self._tint(button, colors["border"]))
            button.bind("<Leave>", lambda event: self._tint(button, colors["surface_alt"]))
        return button

    def _tint(self, button: tk.Button, color: str):
        if str(button.cget("state")) != "disabled":
            button.configure(bg=color)

    def _check(self, parent, text, variable) -> tk.Checkbutton:
        colors = theme.COLORS
        return tk.Checkbutton(
            parent,
            text=text,
            variable=variable,
            font=self.ui_font,
            fg=colors["ink_muted"],
            bg=colors["bg"],
            activebackground=colors["bg"],
            activeforeground=colors["ink"],
            selectcolor=colors["surface"],
            highlightthickness=0,
            bd=0,
            anchor="w",
            justify="left",
            cursor="hand2",
        )

    def _listbox(self, parent, height) -> tk.Listbox:
        colors = theme.COLORS
        box = tk.Listbox(
            parent,
            height=height,
            font=self.ui_font,
            bg=colors["surface"],
            fg=colors["ink"],
            selectbackground=colors["selection"],
            selectforeground=colors["selection_ink"],
            highlightthickness=1,
            highlightbackground=colors["border"],
            highlightcolor=colors["border_focus"],
            relief="flat",
            bd=0,
            activestyle="none",
            exportselection=False,
        )
        return box

    def _scrollbar(self, parent, command) -> ttk.Scrollbar:
        return ttk.Scrollbar(parent, style="MN.Vertical.TScrollbar", command=command)

    def _divider(self, parent, padx=0, pady=(0, 0)) -> tk.Frame:
        bar = tk.Frame(parent, bg=theme.COLORS["border"], height=1)
        bar.pack(fill="x", padx=padx, pady=pady)
        return bar

    def _build_status_bar(self):
        colors = theme.COLORS
        bar = tk.Frame(self.root, bg=colors["surface"], highlightthickness=1,
                       highlightbackground=colors["border"])
        bar.pack(side="bottom", fill="x")
        inner = tk.Frame(bar, bg=colors["surface"])
        inner.pack(fill="x", padx=theme.SPACING["md"], pady=theme.SPACING["xs"])

        self.status_dot = tk.Label(inner, text="\u25cf", font=self.ui_font_small,
                                   fg=colors["ok"], bg=colors["surface"])
        self.status_dot.pack(side="left")
        self.status_var = tk.StringVar(value="Ready")
        tk.Label(inner, textvariable=self.status_var, font=self.ui_font_small,
                 fg=colors["ink"], bg=colors["surface"]).pack(side="left", padx=(6, 12))
        self.exit_var = tk.StringVar(value="exit -")
        tk.Label(inner, textvariable=self.exit_var, font=self.ui_font_small,
                 fg=colors["ink_muted"], bg=colors["surface"]).pack(side="left", padx=(0, 12))
        self.esl_var = tk.StringVar(value="ESL 0 / 2048")
        tk.Label(inner, textvariable=self.esl_var, font=self.ui_font_small,
                 fg=colors["ink_muted"], bg=colors["surface"]).pack(side="left")

        self._button(inner, "Inspect Manifest", self._inspect_manifest,
                     font=self.ui_font_small).pack(side="right", padx=(6, 0))
        self._button(inner, "Open Output Folder", self._open_output,
                     font=self.ui_font_small).pack(side="right")

    def _build_widgets(self):
        colors = theme.COLORS
        self._build_status_bar()

        banner = tk.Frame(self.root, bg=colors["surface"], highlightthickness=1,
                          highlightbackground=colors["border"])
        banner.pack(fill="x", padx=theme.SPACING["md"], pady=(theme.SPACING["md"], theme.SPACING["sm"]))
        banner_inner = tk.Frame(banner, bg=colors["surface"])
        banner_inner.pack(fill="x", padx=theme.SPACING["md"], pady=theme.SPACING["sm"])

        if os.path.exists(LOGO_PATH):
            try:
                image = tk.PhotoImage(file=LOGO_PATH)
                factor = max(1, image.height() // 46)
                if factor > 1:
                    image = image.subsample(factor, factor)
                self._logo_image = image
                tk.Label(banner_inner, image=image, bg=colors["surface"]).pack(
                    side="left", padx=(0, theme.SPACING["md"]))
            except tk.TclError:
                self._logo_image = None

        titles = tk.Frame(banner_inner, bg=colors["surface"])
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text="MERGEnasty", font=self.display_font,
                 fg=colors["ink"], bg=colors["surface"]).pack(anchor="w")
        tk.Label(titles, text="Deterministic Fallout 4 plugin merging",
                 font=self.ui_font_small, fg=colors["ink_muted"],
                 bg=colors["surface"]).pack(anchor="w")

        intro = self._labeled(
            self.root,
            "Load the plugins you want to merge, name the result, and wait. "
            "Drop .esp / .esm / .esl files or .zip / .7z archives straight onto the list.",
            muted=True,
        )
        intro.pack(fill="x", padx=theme.SPACING["md"], pady=(0, theme.SPACING["sm"]))

        list_frame = tk.Frame(self.root, bg=colors["bg"])
        list_frame.pack(fill="both", expand=False, padx=theme.SPACING["md"], pady=(0, theme.SPACING["sm"]))
        self.folder_list = self._listbox(list_frame, height=6)
        self.folder_list.pack(side="left", fill="both", expand=True)
        folder_scroll = self._scrollbar(list_frame, self.folder_list.yview)
        folder_scroll.pack(side="right", fill="y")
        self.folder_list.config(yscrollcommand=folder_scroll.set)

        btn_frame = tk.Frame(self.root, bg=colors["bg"])
        btn_frame.pack(fill="x", padx=theme.SPACING["md"], pady=(0, theme.SPACING["sm"]))
        self._button(btn_frame, "Add Mod(s)...", self._add_folder).pack(side="left")
        self._button(btn_frame, "Remove Selected", self._remove_selected).pack(side="left", padx=6)
        self._button(btn_frame, "Import FOMOD Archive...", self._import_fomod_archive).pack(side="left")

        self._labeled(
            self.root,
            "Master search folder(s) (optional -- e.g. your Fallout 4 Data folder):",
        ).pack(fill="x", padx=theme.SPACING["md"])
        self._labeled(
            self.root,
            "Lets MERGEnasty keep BOTH mods' edits when two of them change different fields of the same "
            "overridden record, instead of only the last-loaded one's edit surviving. Leave empty to skip.",
            muted=True, size=theme.TYPE_SCALE["caption"],
        ).pack(fill="x", padx=theme.SPACING["md"])

        master_frame = tk.Frame(self.root, bg=colors["bg"])
        master_frame.pack(fill="x", padx=theme.SPACING["md"], pady=(theme.SPACING["xs"], 0))
        self.master_folder_list = self._listbox(master_frame, height=2)
        self.master_folder_list.pack(side="left", fill="x", expand=True)
        master_scroll = self._scrollbar(master_frame, self.master_folder_list.yview)
        master_scroll.pack(side="right", fill="y")
        self.master_folder_list.config(yscrollcommand=master_scroll.set)

        master_buttons = tk.Frame(self.root, bg=colors["bg"])
        master_buttons.pack(fill="x", padx=theme.SPACING["md"], pady=(theme.SPACING["xs"], theme.SPACING["sm"]))
        self._button(master_buttons, "Add Master Folder...", self._add_master_folder).pack(side="left")
        self._button(master_buttons, "Remove Selected", self._remove_selected_master).pack(side="left", padx=6)

        name_frame = tk.Frame(self.root, bg=colors["bg"])
        name_frame.pack(fill="x", padx=theme.SPACING["md"], pady=theme.SPACING["xs"])
        self._labeled(name_frame, "Merged plugin name:", bg=colors["bg"]).pack(side="left")
        self.name_entry = self._entry(name_frame, 30)
        self.name_entry.pack(side="left", padx=theme.SPACING["sm"], fill="x", expand=True)

        out_frame = tk.Frame(self.root, bg=colors["bg"])
        out_frame.pack(fill="x", padx=theme.SPACING["md"], pady=theme.SPACING["xs"])
        self._labeled(out_frame, "Output folder:", bg=colors["bg"]).pack(side="left")
        self.out_var = tk.StringVar(value=self.prefs.get("output_folder") or DEFAULT_OUTPUT)
        self._entry(out_frame, 40, self.out_var).pack(
            side="left", padx=theme.SPACING["sm"], fill="x", expand=True)
        self._button(out_frame, "Browse...", self._pick_out_dir).pack(side="left")

        options_frame = tk.Frame(self.root, bg=colors["bg"])
        options_frame.pack(fill="x", padx=theme.SPACING["md"], pady=(theme.SPACING["xs"], 0))
        self.pack_ba2_var = tk.BooleanVar(value=bool(self.prefs.get("pack_ba2", True)))
        self._check(options_frame, "Pack assets into a Main.ba2 (uncheck to leave everything loose)",
                    self.pack_ba2_var).pack(fill="x")
        self.fix_cubemaps_var = tk.BooleanVar(value=bool(self.prefs.get("fix_cubemaps", True)))
        self._check(options_frame, "Fix malformed cubemap textures automatically",
                    self.fix_cubemaps_var).pack(fill="x")
        self.preserve_base_var = tk.BooleanVar(value=bool(self.prefs.get("preserve_base", False)))
        self._check(
            options_frame,
            "Merge INTO an existing plugin: keep the FIRST mod's FormIDs "
            "(name the result exactly like it)",
            self.preserve_base_var,
        ).pack(fill="x")

        rename_frame = tk.Frame(self.root, bg=colors["bg"])
        rename_frame.pack(fill="x", padx=theme.SPACING["md"], pady=theme.SPACING["xs"])
        self._labeled(rename_frame, "Rename map to reuse (re-merging the same set):",
                      bg=colors["bg"]).pack(side="left")
        self.rename_map_var = tk.StringVar(value="")
        self._entry(rename_frame, 24, self.rename_map_var).pack(
            side="left", padx=theme.SPACING["sm"], fill="x", expand=True)
        self._button(rename_frame, "Browse...", self._pick_rename_map).pack(side="left")

        self._labeled(
            self.root,
            "Other merge jobs' rename maps (optional -- when a source masters a plugin another job merged away):",
        ).pack(fill="x", padx=theme.SPACING["md"])
        consumed_frame = tk.Frame(self.root, bg=colors["bg"])
        consumed_frame.pack(fill="x", padx=theme.SPACING["md"], pady=(theme.SPACING["xs"], theme.SPACING["sm"]))
        self.consumed_list = self._listbox(consumed_frame, height=2)
        self.consumed_list.pack(side="left", fill="x", expand=True)
        self._button(consumed_frame, "Add...", self._add_consumed_map).pack(side="left", padx=6)
        self._button(consumed_frame, "Remove", self._remove_consumed_map).pack(side="left")

        merge_row = tk.Frame(self.root, bg=colors["bg"])
        merge_row.pack(fill="x", pady=(theme.SPACING["sm"], theme.SPACING["sm"]))
        self.merge_btn = self._button(merge_row, "Merge", self._start_merge,
                                      primary=True, font=self.primary_font, width=18)
        self.merge_btn.pack(anchor="center")

        utilities = tk.Frame(self.root, bg=colors["bg"])
        utilities.pack(fill="x", padx=theme.SPACING["md"], pady=(0, theme.SPACING["sm"]))
        self._divider(utilities, padx=0, pady=(0, theme.SPACING["sm"]))
        self._button(utilities, "Update 0.95 Plugin Headers to 1.0...",
                     self._update_headers).pack(anchor="center")

        count_row = tk.Frame(self.root, bg=colors["bg"])
        count_row.pack(fill="x", padx=theme.SPACING["md"])
        self.count_label = tk.Label(count_row, text="0 plugins queued", font=self.number_font,
                                    fg=colors["accent"], bg=colors["bg"])
        self.count_label.pack(side="left")

        log_frame = tk.Frame(self.root, bg=colors["bg"])
        log_frame.pack(fill="both", expand=True, padx=theme.SPACING["md"], pady=(theme.SPACING["xs"], theme.SPACING["md"]))
        self.log_box = tk.Text(
            log_frame,
            font=("Consolas", theme.TYPE_SCALE["caption"]),
            bg=colors["log_bg"],
            fg=colors["log_ink"],
            insertbackground=colors["ink"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=colors["border"],
            highlightcolor=colors["border_focus"],
            height=10,
            wrap="word",
        )
        self.log_box.pack(side="left", fill="both", expand=True)
        log_scroll = self._scrollbar(log_frame, self.log_box.yview)
        log_scroll.pack(side="right", fill="y")
        self.log_box.config(yscrollcommand=log_scroll.set)
        self.log_box.configure(state="disabled")

        for folder in self.prefs.get("master_folders") or []:
            if os.path.isdir(folder):
                self.master_folder_list.insert("end", folder)

        self._update_count()
        self._refresh_status()

    def _reflow(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        width = max(360, self.root.winfo_width() - 2 * theme.SPACING["xl"] - theme.SPACING["md"])
        for label in self._wrap_labels:
            try:
                label.configure(wraplength=width)
            except tk.TclError:
                pass

    def _attach_drop_target(self):
        try:
            self._drop_target = dnd.WindowsDropTarget(self.root, self._on_drop)
        except Exception:
            self._drop_target = None
        if self._drop_target is None or not self._drop_target.active:
            self._log("Drag-and-drop is unavailable on this system; use the buttons instead.")

    def _on_drop(self, paths_dropped: List[str]):
        added = 0
        for raw in paths_dropped:
            path = raw.strip().strip('"')
            extension = os.path.splitext(path)[1].lower()
            if extension in PLUGIN_EXTS:
                folder = os.path.dirname(path)
                if folder and folder not in list(self.folder_list.get(0, "end")):
                    self.folder_list.insert("end", folder)
                    added += 1
            elif extension in ARCHIVE_EXTS:
                self._import_fomod(path)
        if added:
            self._update_count()
            self._log("Added %d mod folder(s) from the drop." % added)

    def _add_folder(self):
        selected = filedialog.askdirectory(
            title="Select a mod folder (containing that mod's .esp and its assets)")
        if selected:
            if (Path(selected) / "fomod" / "ModuleConfig.xml").is_file():
                self._import_fomod(selected)
            else:
                self.folder_list.insert("end", selected)
                self._update_count()

    def _import_fomod_archive(self):
        source = filedialog.askopenfilename(
            title="Choose a FOMOD archive",
            filetypes=[("Mod archives", "*.zip *.7z *.rar")],
        )
        if source:
            self._import_fomod(source)

    def _import_fomod(self, source):
        installer = fomod_import.installer_path()
        if not installer.is_file():
            messagebox.showerror(APP_TITLE, "Build the FOMOD component with BUILD_EXE.bat before importing.")
            return
        parent = filedialog.askdirectory(title="Choose a work folder for the imported files")
        if not parent:
            return
        try:
            process, folder = fomod_import.begin_import(installer, source, parent)
        except OSError as error:
            messagebox.showerror(APP_TITLE, str(error))
            return

        def poll():
            status = process.poll()
            if status is None:
                self.root.after(250, poll)
            elif fomod_import.completed_import(folder, status):
                self.folder_list.insert("end", str(folder))
                self._update_count()
            elif status == 0:
                messagebox.showwarning(
                    APP_TITLE,
                    "MERGEnasty needs exactly one root-level plugin per merge input. "
                    "Installed files are in %s." % folder,
                )

        self.root.after(250, poll)

    def _remove_selected(self):
        for index in reversed(self.folder_list.curselection()):
            self.folder_list.delete(index)
        self._update_count()

    def _add_master_folder(self):
        selected = filedialog.askdirectory(
            title="Select a folder to search for baseline master files (e.g. Fallout 4\\Data)")
        if selected:
            self.master_folder_list.insert("end", selected)

    def _remove_selected_master(self):
        for index in reversed(self.master_folder_list.curselection()):
            self.master_folder_list.delete(index)

    def _pick_rename_map(self):
        selected = filedialog.askopenfilename(
            title="Select a rename map from an earlier run of this same merge",
            filetypes=[("Rename map", "*_rename_map.json"), ("JSON", "*.json"), ("All files", "*.*")])
        if selected:
            self.rename_map_var.set(selected)

    def _add_consumed_map(self):
        chosen = filedialog.askopenfilenames(
            title="Select the rename map(s) written by the other merge jobs",
            filetypes=[("Rename map", "*_rename_map.json"), ("JSON", "*.json"), ("All files", "*.*")])
        for path in chosen:
            self.consumed_list.insert("end", path)

    def _remove_consumed_map(self):
        for index in reversed(self.consumed_list.curselection()):
            self.consumed_list.delete(index)

    def _update_count(self):
        count = self.folder_list.size()
        self.count_label.config(text="%d plugin%s queued" % (count, "" if count == 1 else "s"))

    def _pick_out_dir(self):
        selected = filedialog.askdirectory(title="Select output folder")
        if selected:
            self.out_var.set(selected)

    def _log(self, text: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _refresh_status(self):
        colors = theme.COLORS
        state = self.status_var.get()
        color = colors["ok"] if state == "Ready" else (colors["warn"] if state == "Merging" else colors["bad"])
        self.status_dot.configure(fg=color)
        exit_text = "exit -" if self._last_exit is None else ("exit %d" % self._last_exit)
        self.exit_var.set(exit_text)
        self.esl_var.set("ESL %d / 2048" % self._esl_used)

    def _set_status(self, state: str, exit_code: Optional[int] = None):
        self.status_var.set(state)
        self._last_exit = exit_code
        self._refresh_status()

    def _open_output(self):
        target = self.out_var.get().strip()
        if not target or not os.path.isdir(target):
            messagebox.showinfo(APP_TITLE, "The output folder does not exist yet.")
            return
        try:
            os.startfile(target)
        except OSError as error:
            messagebox.showerror(APP_TITLE, str(error))

    def _latest_manifest(self) -> Optional[str]:
        root_dir = self.out_var.get().strip()
        if not root_dir or not os.path.isdir(root_dir):
            return None
        best = None
        best_stamp = -1.0
        base_depth = root_dir.rstrip("\\/").count(os.sep)
        for current, dirs, files in os.walk(root_dir):
            if current.count(os.sep) - base_depth > 4:
                dirs[:] = []
            if "merge-manifest.json" in files:
                candidate = os.path.join(current, "merge-manifest.json")
                try:
                    stamp = os.path.getmtime(candidate)
                except OSError:
                    continue
                if stamp > best_stamp:
                    best = candidate
                    best_stamp = stamp
        return best

    def _inspect_manifest(self):
        from . import manifest as manifest_mod
        path = self._latest_manifest()
        if not path:
            messagebox.showinfo(
                APP_TITLE,
                "No merge-manifest.json found under the output folder.\n"
                "Run a merge or pick the folder that contains one.",
            )
            return
        try:
            data = manifest_mod.load_manifest(path)
        except (OSError, ValueError) as error:
            messagebox.showerror(APP_TITLE, "Manifest could not be validated:\n%s" % error)
            return
        esl = data.get("esl_validation", {}) or {}
        plugin = data.get("output_plugin", {}) or {}
        lines = [
            "manifest: %s" % path,
            "plugin: %s" % plugin.get("filename", ""),
            "merge_id: %s" % data.get("merge_id", ""),
            "mode: %s" % data.get("mode", ""),
            "remaps: %d" % len(data.get("formid_remaps", []) or []),
            "new records: %d / 2048" % int(esl.get("new_record_count", 0)),
            "esl eligible: %s" % bool(esl.get("eligible")),
        ]
        for line in lines:
            self._log(line)
        messagebox.showinfo(APP_TITLE, "\n".join(lines))

    def _update_headers(self):
        from .esp.header_version import update_headers
        files = filedialog.askopenfilenames(
            title="Select plugins to update (Cancel to pick a folder instead)",
            filetypes=[("Fallout 4 plugins", "*.esp *.esm *.esl")])
        targets = list(files)
        if not targets:
            folder = filedialog.askdirectory(title="Select a folder of plugins to update (searched recursively)")
            if not folder:
                return
            targets = [folder]
        if not messagebox.askyesno(
            "Update plugin headers",
            "Change every selected plugin with a 0.95 header to 1.0?\n"
            "Only the header version bytes are rewritten.",
        ):
            return
        update_headers(targets, log=self._log)

    def _start_merge(self):
        folders = list(self.folder_list.get(0, "end"))
        master_folders = list(self.master_folder_list.get(0, "end"))
        name = self.name_entry.get().strip()
        out_dir = self.out_var.get().strip()
        if len(folders) < 2:
            messagebox.showwarning(APP_TITLE, "Add at least two mod folders to merge.")
            return
        if not name:
            messagebox.showwarning(APP_TITLE, "Give the merged plugin a name.")
            return
        invalid = "\\/:*?\"<>|"
        if any(character in name for character in invalid):
            messagebox.showwarning(APP_TITLE, "Plugin name can't contain any of: %s" % invalid)
            return

        self.merge_btn.configure(state="disabled", text="Merging...")
        self._set_status("Merging", None)
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

        def ask_esl_threadsafe(result):
            done = threading.Event()
            answer = {"value": False}
            self._esl_question_q.put((result, done, answer))
            done.wait()
            return answer["value"]

        pack_ba2 = self.pack_ba2_var.get()
        fix_cubemaps = self.fix_cubemaps_var.get()
        preserve_base = self.preserve_base_var.get()
        rename_map_path = self.rename_map_var.get().strip() or None
        consumed_maps = list(self.consumed_list.get(0, "end")) or None

        def worker():
            result = mn.run_merge(
                folders, name, out_dir, ask_esl_threadsafe,
                log=lambda text: self.root.after(0, self._log, text),
                master_search_folders=master_folders or None,
                pack_general_into_ba2=pack_ba2, fix_cubemaps=fix_cubemaps,
                rename_map_import_path=rename_map_path,
                consumed_plugin_rename_maps=consumed_maps,
                preserve_base_formids=preserve_base,
            )
            self.root.after(0, self._finish, result)

        threading.Thread(target=worker, daemon=True).start()

    def _poll_esl_questions(self):
        try:
            while True:
                result, done, answer = self._esl_question_q.get_nowait()
                message = (
                    "This merge qualifies for the ESL (light master) flag.\n\n"
                    "New records use object IDs up to 0x%X (limit is 0xFFF).\n\n"
                    % result.max_new_object_id
                )
                for caution in result.cautions:
                    message += "Note: " + caution + "\n\n"
                message += "Flag it as ESL now?"
                answer["value"] = messagebox.askyesno(APP_TITLE, message)
                done.set()
        except queue.Empty:
            pass
        self.root.after(150, self._poll_esl_questions)

    def _finish(self, result: "mn.RunResult"):
        self.merge_btn.configure(state="normal", text="Merge")
        if result.esl_result is not None:
            self._esl_used = int(result.esl_result.new_record_count)
        if not result.ok:
            self._set_status("Failed", 1)
            self._log("ERROR: " + result.error)
            messagebox.showerror(APP_TITLE, "Merge failed:\n\n%s" % result.error[:800])
            return
        self._set_status("Ready", 0)
        self._log("")
        self._log(result.warnings_text)
        self._log("")
        self._log("Done. Package written to:\n%s\nZip: %s" % (result.output_dir, result.zip_path))
        messagebox.showinfo(
            APP_TITLE,
            "Merge complete.\n\nOutput folder:\n%s\n\n"
            "A full report was written alongside the plugin." % result.output_dir,
        )

    def _on_close(self):
        try:
            if self._drop_target is not None:
                self._drop_target.detach()
        except Exception:
            pass
        try:
            self.prefs.update({
                "window_width": self.root.winfo_width(),
                "window_height": self.root.winfo_height(),
                "output_folder": self.out_var.get().strip(),
                "master_folders": list(self.master_folder_list.get(0, "end")),
                "pack_ba2": bool(self.pack_ba2_var.get()),
                "fix_cubemaps": bool(self.fix_cubemaps_var.get()),
                "preserve_base": bool(self.preserve_base_var.get()),
            })
            settings_mod.save(self.prefs)
        except Exception:
            pass
        self.root.destroy()


def main():
    root = tk.Tk()
    MergeNastyApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
