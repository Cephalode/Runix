#!/usr/bin/env python3
"""Runix desktop application."""

import argparse
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import checks
import runix as r

HERE = Path(__file__).resolve().parent
BG, INK, MUTED, WHITE = "#f2f4f0", "#122e29", "#526860", "#ffffff"
GREEN, LIME, DARK, LINE = "#116b51", "#bdf58a", "#103d34", "#dbe3dc"
ERROR = "#aa3927"
FONT = "DejaVu Sans"
ROJO_GUIDE = "https://rojo.space/docs/v7/getting-started/installation/"


def install_desktop():
    data = Path(os.environ.get("XDG_DATA_HOME") or r.HOME / ".local/share")
    icons = data / "icons/hicolor/256x256/apps"
    icons.mkdir(parents=True, exist_ok=True)
    icon = icons / f"{r.APP_ID}.png"
    if (HERE / "icon.png").resolve() != icon.resolve():
        shutil.copyfile(HERE / "icon.png", icon)
    if os.environ.get("APPIMAGE"):
        command = [os.environ["APPIMAGE"]]
    else:
        command = [sys.executable, str(HERE / "launcher.py")]

    def quote(value):
        for char in ("\\", '"', "`", "$"):
            value = value.replace(char, "\\" + char)
        return '"' + value.replace("%", "%%").replace("\\", "\\\\") + '"'

    target = data / "applications" / (r.APP_ID + ".desktop")
    target.parent.mkdir(parents=True, exist_ok=True)
    template = (HERE / "runix.desktop").read_text()
    target.write_text(template.replace("Exec=runix", "Exec=" + " ".join(map(quote, command))))
    return target


def label(parent, text, size=11, color=INK, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        fg=color,
        bg=parent["bg"],
        anchor="w",
        justify="left",
        font=(FONT, size, "bold" if bold else "normal"),
        **kw,
    )


def frame(parent, color=None, **kw):
    return tk.Frame(parent, bg=color or parent["bg"], **kw)


def landscape(parent):
    """An isometric block landscape drawn in the window's coordinate space."""
    c = tk.Canvas(parent, width=326, height=220, bg=DARK, highlightthickness=0)
    c.place(relx=1, rely=0.5, x=-4, anchor="e")
    for x in range(-400, 700, 36):
        for dx in (-440, 440):
            c.create_line(x, 0, x + dx, 220, fill="#1c4b41")

    def block(x, y, w, h, palette):
        a = w / 2
        c.create_polygon(x - w, y, x, y + a, x, y + a + h, x - w, y + h, fill=palette[1])
        c.create_polygon(x + w, y, x, y + a, x, y + a + h, x + w, y + h, fill=palette[2])
        c.create_polygon(x - w, y, x, y - a, x + w, y, x, y + a, fill=palette[0])

    grass = ("#bdf58a", "#6ab578", "#41896a")
    stone = ("#7ad9ae", "#40977a", "#25765f")
    pine = ("#61c497", "#248465", "#17604e")
    sun = ("#ffdc84", "#ffaf4f", "#d47235")
    block(161, 134, 106, 23, stone)
    block(161, 117, 106, 17, grass)
    block(214, 111, 43, 20, stone)
    block(214, 103, 43, 8, grass)
    for x, y, h in ((115, 98, 34), (146, 88, 44), (185, 145, 25), (223, 101, 43), (89, 120, 25)):
        block(x, y - 10, 5, 12, ("#c99668", "#925d3f", "#624632"))
        block(x, y - h, 14, h - 9, pine)
        block(x, y - h - 10, 10, 13, stone)
    block(157, 118, 20, 12, stone)
    block(157, 71, 22, 20, sun)
    for x, y, w in ((73, 60, 6), (188, 34, 4), (268, 84, 5), (244, 163, 4), (49, 147, 3)):
        c.create_line(x - w, y, x + w, y, fill=LIME, width=2)
        c.create_line(x, y - w, x, y + w, fill=LIME, width=2)


class Window:
    def __init__(self, root, preferred=None):
        self.root = root
        root.report_callback_exception = self.on_error
        self.failed = False
        root.title(r.NAME)
        root.configure(bg=BG)
        root.geometry("830x670")
        root.minsize(790, 640)
        root.tk.call("tk", "scaling", 1.35)
        self.icon = tk.PhotoImage(file=str(HERE / "icon.png"))
        root.iconphoto(True, self.icon)
        self.small = self.icon.subsample(7)
        self.lib, self.session = r.Library(), r.Session()
        self.results = queue.Queue()
        self.busy = False
        self.tab = "Studio"
        self.log = "studio"
        self.projects = {}
        self.message = tk.StringVar()
        self.setup_status = tk.StringVar()
        self.installing = False
        self.setup_error = None
        self.report = []
        self.observations = {
            name: tk.StringVar(value="Untested")
            for name in ("Sign-in", "Graphics", "Save and reopen", "Rojo sync")
        }
        self.update_status = (
            "Manual checks include previews. Updates are never installed automatically."
        )
        self.release_url = checks.RELEASES
        self.log_widget = None
        self.auto = tk.BooleanVar(value=self.lib.auto)
        if preferred:
            path = Path(preferred).expanduser().resolve()
            if not isinstance(r.read_object(path / r.PROJECT).get("tree"), dict):
                raise ValueError(f"Expected a Rojo project in {path}")
            self.lib.add(path)
            if self.lib.last != str(path):
                self.lib.auto = False
                self.auto.set(False)
            self.lib.last, self.lib.developer = str(path), True
            self.lib.save()
        if self.lib.developer:
            self.tab = "Projects"
        header = frame(root, WHITE, padx=26, pady=15)
        header.pack(fill="x")
        tk.Label(header, image=self.small, bg=WHITE).pack(side="left")
        label(header, r.NAME, 15, bold=True).pack(side="left", padx=10)
        self.nav = frame(header)
        self.nav.pack(side="right")
        footer = frame(root, padx=28, pady=12)
        footer.pack(side="bottom", fill="x")
        self.notice = label(footer, "", 10, textvariable=self.message, wraplength=565)
        self.notice.pack(side="left", fill="x", expand=True)
        label(footer, f"v{r.VERSION}   •   Linux", 9, MUTED).pack(side="right")
        self.body = frame(root, padx=28, pady=12)
        self.body.pack(fill="both", expand=True)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.draw()
        self.check(initial=True)
        self.poll_id = self.root.after(50, self.poll)

    def on_error(self, kind, error, traceback):
        self.failed = True
        self.say(str(error), True)
        sys.excepthook(kind, error, traceback)

    def button(
        self, parent, text, command, primary=False, enabled=True, active=False, allow_busy=False
    ):
        bg = LIME if primary else ("#dbf1e3" if active else parent["bg"])
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=INK if primary else GREEN,
            font=(FONT, 10, "bold"),
            bd=0,
            relief="flat",
            highlightthickness=1,
            highlightbackground=bg,
            highlightcolor=GREEN,
            cursor="hand2",
            activebackground="#a7e775" if primary else "#def0e5",
            activeforeground=INK,
            padx=15,
            pady=9,
            disabledforeground="#85978c",
        )
        if not enabled or (self.busy and not allow_busy):
            button.configure(state="disabled", cursor="")
        return button

    def say(self, message, error=False):
        self.notice.configure(fg=ERROR if error else MUTED)
        self.message.set(message)

    def work(self, message, task, success, log=None, callback=None, on_failure=None):
        if self.busy:
            return
        if log:
            self.log = log
        self.busy = True
        self.say(message)
        self.draw()

        def worker():
            try:
                result = task()
                self.results.put((None, result))
            except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                self.results.put((str(exc), None))

        self.success, self.callback, self.on_failure = success, callback, on_failure
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        if self.installing:
            elapsed = int(time.monotonic() - self.install_started)
            stage = self.session.install_stage
            if self.session.cancel_install.is_set():
                stage = "Cancelling setup"
            self.setup_status.set(f"{stage}    {elapsed // 60}:{elapsed % 60:02d}")
        if self.busy and not self.results.empty():
            error, value = self.results.get()
            self.busy = False
            if self.installing:
                self.installing = False
                self.setup_error = error
                if not error:
                    self.tab = "Studio"
            if error and self.on_failure:
                self.on_failure(error)
            self.say(error or self.success, bool(error))
            self.draw()
            if not error and self.callback:
                self.callback(value)
        if not self.busy:
            for child in self.session.studios[:]:
                if child.poll() is not None:
                    self.session.studios.remove(child)
                    if child.returncode:
                        self.say("Vinegar exited with an error. See Activity for details.", True)
            if self.session.server and not self.session.running():
                self.session.stop()
                self.say("Rojo stopped. See Activity for details.", True)
                self.draw()
        if self.log_widget:
            content = r.tail(self.session.log(self.log)) or "No output yet."
            if self.log_widget.get("1.0", "end-1c") != content:
                self.log_widget.configure(state="normal")
                self.log_widget.delete("1.0", "end")
                self.log_widget.insert("1.0", content)
                self.log_widget.see("end")
                self.log_widget.configure(state="disabled")
        self.poll_id = self.root.after(350, self.poll)

    def check(self, initial=False):
        def checked(backend):
            self.session.backend = backend
            self.draw()
            project = self.selected()
            if initial and project and self.lib.developer and self.lib.auto and backend:
                self.start(project)

        self.work("Checking for Vinegar…", r.detect, "", callback=checked)

    def navigate(self, tab):
        self.tab = tab
        if tab in ("Studio", "Projects"):
            self.lib.developer = tab == "Projects"
            self.lib.save()
        if not self.busy:
            self.say("")
        if tab == "Diagnostics" and not self.report:
            self.refresh_report()
        else:
            self.draw()

    def draw(self):
        self.log_widget = None
        for parent in (self.nav, self.body):
            for widget in parent.winfo_children():
                widget.destroy()
        active = "Diagnostics" if self.tab == "Studio test" else self.tab
        for tab in ("Studio", "Projects", "Activity", "Diagnostics"):
            self.button(self.nav, tab, lambda t=tab: self.navigate(t), active=active == tab).pack(
                side="left", padx=2
            )
        {
            "Studio": self.studio,
            "Projects": self.developer,
            "Activity": self.activity,
            "Diagnostics": self.diagnostics,
            "Studio test": self.studio_test,
        }[self.tab]()

    def row(self, title, detail, action, command, enabled=True):
        box = frame(self.body, WHITE, padx=18, pady=9)
        box.pack(fill="x", pady=(0, 2))
        self.button(box, action, command, enabled=enabled).pack(side="right")
        label(box, title, 11, bold=True).pack(fill="x")
        label(box, detail, 10, MUTED, wraplength=510).pack(fill="x", pady=(4, 0))

    def link(self, url):
        try:
            subprocess.Popen([*r.host_command(), "xdg-open", url], start_new_session=True)
        except OSError:
            self.say("Open " + url, True)

    def studio(self):
        ready = bool(self.session.backend)
        has_flatpak = bool(r.flatpak())
        hero = frame(self.body, DARK, height=218)
        hero.pack(fill="x")
        hero.pack_propagate(False)
        landscape(hero)
        label(hero, "ROBLOX STUDIO   /   LINUX", 9, LIME, True).place(x=24, y=23)
        label(hero, "Open Studio" if ready else "Set up Studio", 23, WHITE, True).place(x=22, y=50)
        detail = (
            "Create a new experience or open a recent place.\nSign in through Studio when prompted."
            if ready
            else "Vinegar runs Roblox Studio on Linux using Wine.\nIt downloads Studio the first time you open it."
        )
        label(hero, detail, 11, "#dbebe2").place(x=24, y=97)
        if ready:
            text, action = "Launch Studio    →", lambda: self.launch(False)
        elif has_flatpak:
            text, action = "Install Vinegar    →", self.install
        else:
            text, action = "Get Flatpak    ↗", lambda: self.link("https://flatpak.org/setup/")
        self.button(hero, text, action, True).place(x=24, y=151)
        label(self.body, "Setup" if not ready else "Your setup", 13, bold=True).pack(
            anchor="w", pady=(18, 10)
        )
        if ready:
            kind = "Flatpak" if self.session.backend[-1] == r.VINEGAR_ID else "Native installation"
            self.row(
                "Vinegar",
                kind + " detected. Manage Wine, graphics and updates.",
                "Settings",
                lambda: self.launch(True),
            )
        else:
            self.row(
                "1   Flatpak",
                "Detected on this computer."
                if has_flatpak
                else "Follow your distribution’s guide, then check again.",
                "Check again",
                self.check,
            )
            self.row(
                "2   Vinegar",
                "Install from Flathub or use the native package for your system."
                if not r.SANDBOX
                else "Install the Vinegar Flatpak from Flathub.",
                "Install guide",
                lambda: self.link("https://vinegarhq.org/Vinegar/Installation.html"),
            )
        self.row(
            "Rojo projects",
            "Optional tools for syncing code, building places and linting.",
            "Projects",
            lambda: self.navigate("Projects"),
        )
        if ready and not r.SANDBOX and not os.environ.get("RUNIX_NIX"):
            self.row(
                "Application menu",
                "Keep the launcher in its current location after adding it.",
                "Add shortcut",
                lambda: self.say(f"Added {install_desktop().name}"),
            )
        label(
            self.body,
            "Independent community launcher. Roblox does not officially support Linux.",
            9,
            MUTED,
        ).pack(anchor="w", pady=6)

    def install(self):
        if messagebox.askyesno(
            "Install Vinegar?",
            "Download Vinegar and its required runtimes from "
            "Flathub for your user account? This may also add the Flathub remote.",
        ):
            self.tab = "Activity"
            self.installing = True
            self.install_started = time.monotonic()
            self.setup_error = None
            self.setup_status.set("Starting setup")
            self.session.cancel_install.clear()
            self.session.install_stage = "Starting setup"
            self.report = []
            self.work(
                "Installing Vinegar and its runtime…",
                self.session.install,
                "Vinegar is ready. Launch Studio to finish setup.",
                "setup",
            )

    def cancel_setup(self):
        self.session.cancel_install.set()
        self.say("Stopping the installer. Already installed components will be kept.")

    def launch(self, settings):
        self.work(
            "Opening Vinegar…",
            lambda: self.session.launch(settings=settings),
            "Vinegar started. First-time setup may take a few minutes.",
            "settings" if settings else "studio",
        )

    def selected(self):
        path = Path(self.lib.last) if isinstance(self.lib.last, str) else None
        return path if path in self.projects else None

    def add(self):
        path = filedialog.askdirectory(title="Choose a Rojo project or parent folder", mustexist=True)
        if path:
            self.lib.add(Path(path))
            self.lib.last = path
            self.lib.auto = False
            self.auto.set(False)
            self.lib.save()
            self.draw()
            if not self.projects:
                self.say("No valid default.project.json found within three levels.", True)

    def folders(self):
        win = tk.Toplevel(self.root)
        win.title("Project folders")
        win.transient(self.root)
        win.grab_set()
        box = tk.Listbox(win, width=70, height=8, font=(FONT, 10), bg=WHITE, fg=INK)
        for folder in self.lib.folders:
            box.insert("end", str(folder))
        box.pack(padx=16, pady=16)

        def remove():
            if box.curselection():
                idx = box.curselection()[0]
                self.lib.folders.pop(idx)
                self.lib.auto = False
                self.auto.set(False)
                self.lib.save()
                box.delete(idx)
                self.draw()

        self.button(win, "Remove from list", remove).pack(pady=(0, 12))

    def start(self, project):
        self.work(
            "Building and starting Rojo…",
            lambda: self.session.start_project(project),
            "Click Connect in the Rojo plugin inside Studio.",
            "studio",
        )

    def developer(self):
        top = frame(self.body)
        top.pack(fill="x", pady=(0, 12))
        label(top, "Rojo projects", 17, bold=True).pack(side="left")
        self.button(top, "Folders", self.folders).pack(side="right")
        self.button(top, "+ Add folder", self.add, True).pack(side="right", padx=8)
        if not self.busy:
            self.projects = self.lib.projects()
        project = self.selected()
        if not project and self.projects:
            project = next(iter(self.projects))
        available = bool(r.executable("rojo"))
        running = self.session.running()
        box = frame(self.body, WHITE, padx=16, pady=16)
        box.pack(fill="x", pady=(0, 12))
        choices = list(self.projects)
        picker = ttk.Combobox(
            box,
            values=[f"{self.projects[p]}   —   {p}" for p in choices],
            state="disabled" if self.busy else "readonly",
            font=(FONT, 11),
        )
        picker.pack(fill="x", ipady=5)
        if project:
            picker.current(choices.index(project))
        else:
            picker.set("Add a folder containing default.project.json")

        def pick(event):
            self.lib.last = str(choices[picker.current()])
            self.lib.auto = False
            self.auto.set(False)
            self.lib.save()
            self.draw()

        picker.bind("<<ComboboxSelected>>", pick)
        controls = frame(box)
        controls.pack(fill="x", pady=(14, 0))
        enabled = bool(project and available)
        self.button(
            controls,
            "Open with Rojo",
            lambda: self.start(project),
            True,
            enabled and bool(self.session.backend) and not self.session.sample,
        ).pack(side="left")
        self.button(
            controls,
            "Build",
            lambda: self.work(
                "Building…",
                lambda: self.session.build(project),
                "Built",
                "task",
                lambda file: self.say(f"Built {file}"),
            ),
            enabled=enabled,
        ).pack(side="left")
        if running and not self.session.sample:
            self.button(
                controls,
                "Restart Rojo",
                lambda: self.work(
                    "Restarting Rojo…", lambda: self.session.restart(project), "Ready.", "rojo"
                ),
                enabled=enabled,
            ).pack(side="left")
        self.button(
            controls,
            "Lint",
            lambda: self.work("Linting…", lambda: self.session.lint(project), "Lint passed.", "task"),
            enabled=bool(project),
        ).pack(side="left")

        def toggle():
            self.lib.auto = self.auto.get()
            self.lib.last = str(project)
            self.lib.save()

        tk.Checkbutton(
            box,
            text="Open the selected project automatically on startup",
            variable=self.auto,
            command=toggle,
            font=(FONT, 10),
            bg=WHITE,
            fg=INK,
            selectcolor=WHITE,
            activebackground=WHITE,
            state="normal" if project and not self.busy else "disabled",
        ).pack(anchor="w", pady=(12, 0))
        if not self.session.backend:
            self.row(
                "Vinegar required to launch",
                "You can still build and lint projects.",
                "Set up Studio",
                lambda: self.navigate("Studio"),
            )
        if self.session.sample:
            self.row(
                "Rojo test in progress",
                "Disconnect the plugin and stop the test before opening another project.",
                "Studio test",
                lambda: self.navigate("Studio test"),
            )
        elif available:
            detail = (
                f"Serving {self.session.serving.name} on localhost:{r.PORT}" if running else "Stopped"
            )
            self.row(
                "Rojo server",
                detail,
                "Stop" if running else "Start",
                lambda: self.work(
                    "Updating server…",
                    self.session.stop if running else lambda: self.session.serve(project),
                    "Stopped." if running else "Ready.",
                    "rojo",
                ),
                running or enabled,
            )
        self.row(
            "Rojo plugin" if available else "Install Rojo",
            "Click Connect in Studio to sync. Use trusted projects only."
            if available
            else "Install the CLI and Studio plugin, then reopen Projects.",
            "Setup guide",
            lambda: self.link(ROJO_GUIDE),
        )
        label(
            self.body,
            "Generated places are disposable. Use Save As in Studio to keep your edits.",
            10,
            MUTED,
        ).pack(anchor="w", pady=10)

    def refresh_report(self):
        def display(report):
            self.report = report
            self.draw()

        self.work(
            "Checking local tools and graphics…",
            lambda: list(checks.diagnostics()),
            "Local checks complete.",
            callback=display,
        )

    def copy_report(self):
        self.root.clipboard_clear()
        manual = [
            (value.get(), name, "Reported by tester")
            for name, value in self.observations.items()
            if value.get() != "Untested"
        ]
        self.root.clipboard_append(checks.format_report(self.report + manual))
        self.say("Copied the system report without activity logs.")

    def check_updates(self):
        def checked(release):
            if release:
                tag, preview = release
                self.update_status = (
                    f"{tag}{' preview' if preview else ''} is available. Open Releases to download it."
                )
                self.release_url = f"{checks.RELEASES}/tag/{tag}"
            else:
                self.update_status = "You’re up to date. No newer release or preview found."
            self.draw()

        def failed(error):
            self.update_status = error

        self.release_url = checks.RELEASES
        self.update_status = "Checking GitHub for releases and previews…"
        self.work("Checking GitHub…", checks.check_updates, "", callback=checked, on_failure=failed)

    def studio_test(self):
        top = frame(self.body)
        top.pack(fill="x", pady=(0, 10))
        label(top, "Studio test", 17, bold=True).pack(side="left")
        self.button(top, "Copy report", self.copy_report, True, enabled=bool(self.report)).pack(
            side="right"
        )
        self.button(top, "Back", lambda: self.navigate("Diagnostics")).pack(side="right")
        ready = bool(self.session.backend)
        self.row(
            "1   Sign in and check graphics",
            "Sign in through Studio or your browser. Create a blank place and move the camera. Check for flicker or missing objects.",
            "Launch Studio" if ready else "Set up Studio",
            (lambda: self.launch(False)) if ready else (lambda: self.navigate("Studio")),
        )
        box = frame(self.body, WHITE, padx=18, pady=9)
        box.pack(fill="x", pady=(0, 2))
        label(box, "2   Save and reopen", 11, bold=True).pack(fill="x")
        label(
            box,
            "Insert a part. Save to a new local file, close the place, then reopen the file and check that the part is still there.",
            10,
            MUTED,
            wraplength=650,
        ).pack(fill="x", pady=(4, 0))
        if self.session.sample:
            color = "blue" if self.session.sample_green else "green"
            self.row(
                "3   Check live sync in Runix Test only",
                f"Connect the Rojo plugin to localhost:{r.PORT} in the sample. Select RunixBlock and press F. Change its color here and check Studio.",
                f"Turn {color}",
                self.change_sample,
            )
            self.row(
                "Finish the test",
                "Disconnect the plugin and close the sample before stopping. Stop removes the temporary files.",
                "Stop test",
                lambda: self.work("Stopping Rojo…", self.session.stop, "Test files removed."),
            )
        elif self.session.running():
            self.row(
                "3   Optional Rojo sync",
                "Stop the current server in Projects before opening the test place.",
                "Projects",
                lambda: self.navigate("Projects"),
            )
        elif not r.executable("rojo"):
            self.row(
                "3   Optional Rojo sync",
                "Install the Rojo CLI and Studio plugin, then return here to try a temporary sample.",
                "Setup guide",
                lambda: self.link(ROJO_GUIDE),
            )
        else:
            self.row(
                "3   Optional Rojo sync",
                "Close other places first. Open a temporary place with a blue block. Connect the Rojo plugin only in Runix Test.",
                "Open sample",
                lambda: self.work(
                    "Building the sample…",
                    self.session.start_sample,
                    "Connect in Runix Test only.",
                    "task",
                ),
                ready,
            )
        label(
            self.body, "Your observations  •  Included in copied reports until you quit", 10, MUTED
        ).pack(anchor="w", pady=(14, 6))
        results = frame(self.body)
        results.pack(fill="x")
        for name, value in self.observations.items():
            box = frame(results)
            box.pack(side="left", fill="x", expand=True)
            label(box, name, 10, bold=True).pack(anchor="w")
            ttk.Combobox(
                box,
                state="readonly",
                width=13,
                textvariable=value,
                values=("Untested", "Passed", "Failed"),
            ).pack(anchor="w", pady=4)

    def change_sample(self):
        self.session.change_sample()
        self.draw()
        self.say("Sample file changed. Check the block in Studio.")

    def diagnostics(self):
        top = frame(self.body)
        top.pack(fill="x", pady=(0, 10))
        label(top, "Diagnostics", 17, bold=True).pack(side="left")
        self.button(top, "Refresh", self.refresh_report, True).pack(side="right")
        self.button(top, "Copy report", self.copy_report, enabled=bool(self.report)).pack(side="right")
        self.button(top, "Studio test", lambda: self.navigate("Studio test")).pack(side="right")
        updates = frame(self.body, WHITE, padx=14, pady=9)
        updates.pack(side="bottom", fill="x", pady=(10, 0))
        self.button(updates, "Releases ↗", lambda: self.link(self.release_url)).pack(side="right")
        self.button(updates, "Check for updates", self.check_updates, True).pack(side="right")
        label(updates, f"Runix {r.VERSION}", 11, bold=True).pack(fill="x")
        label(updates, self.update_status, 10, MUTED, wraplength=395).pack(fill="x", pady=(4, 0))
        panel = frame(self.body, WHITE, padx=12, pady=8)
        panel.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(panel)
        scroll.pack(side="right", fill="y")
        report = tk.Text(
            panel,
            height=8,
            width=1,
            wrap="word",
            bd=0,
            highlightthickness=0,
            bg=WHITE,
            fg=INK,
            font=(FONT, 10),
            tabs=(105, 245),
            tabstyle="wordprocessor",
            yscrollcommand=scroll.set,
        )
        report.pack(fill="both", expand=True)
        scroll.configure(command=report.yview)
        report.tag_configure("row", spacing1=7, spacing3=7, lmargin2=245)
        report.tag_configure("name", font=(FONT, 10, "bold"))
        for status, name, detail in self.report:
            color = {"Check": ERROR, "Found": GREEN, "OK": GREEN}.get(status, MUTED)
            report.tag_configure(status, foreground=color, font=(FONT, 10, "bold"))
            report.insert(
                "end",
                status + "\t",
                ("row", status),
                name + "\t",
                ("row", "name"),
                detail + "\n",
                "row",
            )
        if not self.report:
            report.insert(
                "end",
                "Checking this computer…" if self.busy else "Check failed. Select Refresh to retry.",
            )
        report.configure(state="disabled")

    def activity(self):
        label(self.body, "Activity", 17, bold=True).pack(anchor="w", pady=(0, 10))
        if self.log == "setup" and (self.installing or self.setup_error):
            setup = frame(self.body, WHITE, padx=14, pady=12)
            setup.pack(fill="x", pady=(0, 10))
            if self.installing:
                self.button(setup, "Cancel setup", self.cancel_setup, allow_busy=True).pack(
                    side="right"
                )
                label(setup, "", bold=True, textvariable=self.setup_status).pack(fill="x")
                progress = ttk.Progressbar(setup, mode="indeterminate")
                progress.pack(fill="x", pady=(8, 0), padx=(0, 12))
                progress.start(20)
            else:
                self.button(setup, "Retry setup", self.install, True).pack(side="right")
                self.button(
                    setup,
                    "Install guide",
                    lambda: self.link("https://vinegarhq.org/Vinegar/Installation.html"),
                ).pack(side="right")
                label(setup, self.setup_error, 10, ERROR, wraplength=430).pack(fill="x")
        bar = frame(self.body)
        bar.pack(fill="x")

        def select(log):
            self.log = log
            self.draw()

        for name, title in (
            ("studio", "Studio"),
            ("rojo", "Rojo"),
            ("task", "Build & lint"),
            ("settings", "Settings"),
            ("setup", "Setup"),
        ):
            self.button(bar, title, lambda n=name: select(n), active=self.log == name).pack(side="left")
        self.log_widget = tk.Text(
            self.body,
            height=12,
            bg=INK,
            fg="#e1f6e6",
            bd=0,
            wrap="char",
            padx=16,
            pady=14,
            font=("DejaVu Sans Mono", 10),
            state="disabled",
        )
        self.log_widget.pack(fill="both", expand=True, pady=10)
        label(
            self.body, "Logs stay on this computer. Review account details before sharing.", 10, MUTED
        ).pack(anchor="w")

    def close(self):
        if self.installing:
            if messagebox.askyesno("Cancel setup?", "Stop the installer and return to Runix?"):
                self.cancel_setup()
            return
        if self.busy:
            self.say("Please wait for setup or the current command to finish.", True)
            return
        self.root.after_cancel(self.poll_id)
        self.session.stop()
        self.root.destroy()


def main():
    global tk, ttk, messagebox, filedialog
    parser = argparse.ArgumentParser(description=r.NAME)
    parser.add_argument("--version", action="version", version=f"{r.NAME} {r.VERSION}")
    parser.add_argument("--project", help="select a trusted Rojo project")
    parser.add_argument("--install-desktop", action="store_true")
    parser.add_argument(
        "--diagnostics", action="store_true", help="print local checks without opening a window"
    )
    parser.add_argument(
        "--smoke-test", action="store_true", help="open the UI briefly without launching Studio"
    )
    args = parser.parse_args()
    if args.diagnostics:
        print(checks.format_report(checks.diagnostics()))
        return
    if args.install_desktop:
        print(install_desktop())
        return
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        portable = HERE / "dist/Runix-x86_64.AppImage"
        if portable.is_file() and not os.getenv("APPIMAGE"):
            os.execv(portable, [str(portable), *sys.argv[1:]])
        parser.error("Install Python with Tk support or use the AppImage.")
    try:
        root = tk.Tk(className="Runix")
    except tk.TclError as err:
        parser.error(f"Unable to open the desktop window. Check X11 or XWayland. {err}")
    try:
        window = Window(root, args.project)
    except (ValueError, OSError) as err:
        messagebox.showerror(r.NAME, str(err))
        root.destroy()
        return 1
    if args.smoke_test:
        window.lib.auto = False
        root.after(1500, root.destroy)
    root.mainloop()
    return int(window.failed)


if __name__ == "__main__":
    sys.exit(main())
