"""Exercise the desktop controls on a virtual X display."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import launcher
import runix


@unittest.skipUnless(os.getenv("TEST_WINDOW") == "1", "set TEST_WINDOW=1 under Xvfb")
class WindowTest(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk

        for name, module in (
            ("tk", tk),
            ("ttk", ttk),
            ("filedialog", filedialog),
            ("messagebox", messagebox),
        ):
            ctx = patch.object(launcher, name, module, create=True)
            ctx.start()
            self.addCleanup(ctx.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.session = runix.Session(self.home / "cache")
        self.library = runix.Library(self.home)
        for ctx in (
            patch.object(runix, "Session", return_value=self.session),
            patch.object(runix, "Library", return_value=self.library),
            patch.object(runix, "detect", return_value=[]),
            patch.object(runix, "flatpak", return_value=["flatpak"]),
            patch.object(runix, "executable", return_value=None),
            patch.object(self.session, "launch"),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.app = launcher.Window(self.root)
        self.settle()

    def settle(self):
        end = time.monotonic() + 4
        while self.app.busy and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.root.update()
        self.assertFalse(self.app.busy)
        self.assertFalse(self.app.failed)

    def click(self, text):
        def buttons(parent):
            for child in parent.winfo_children():
                if isinstance(child, launcher.tk.Button) and child["text"].strip().startswith(text):
                    yield child
                yield from buttons(child)

        button = next(buttons(self.root))
        self.assertEqual(str(button["state"]), "normal")
        button.invoke()
        self.settle()

    def test_consent_install_launch_and_project_picker(self):
        def install():
            self.session.backend = ["/fake/vinegar"]

        with patch.object(self.session, "install", side_effect=install) as installer:
            with patch.object(launcher.messagebox, "askyesno", return_value=False):
                self.click("Install Vinegar")
                installer.assert_not_called()
            with patch.object(launcher.messagebox, "askyesno", return_value=True):
                self.click("Install Vinegar")
                installer.assert_called_once()
        self.session.launch.assert_not_called()
        self.click("Launch Studio")
        self.session.launch.assert_called_once_with(settings=False)
        self.click("Projects")
        (self.home / runix.PROJECT).write_text('{"name":"Demo","tree":{"$className":"DataModel"}}')
        with patch.object(launcher.filedialog, "askdirectory", return_value=str(self.home)):
            self.click("+ Add folder")
        self.assertEqual(self.app.selected(), self.home)
        self.click("Activity")
        self.click("Build & lint")
        self.assertEqual(self.app.log, "task")
