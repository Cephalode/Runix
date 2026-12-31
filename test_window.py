"""Exercise the desktop controls on a virtual X display."""

import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import checks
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
        self.addCleanup(self.session.stop)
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
        self.addCleanup(lambda: self.root.after_cancel(self.app.poll_id))
        self.settle()

    def settle(self):
        end = time.monotonic() + 4
        while self.app.busy and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.root.update()
        self.assertFalse(self.app.busy)
        self.assertFalse(self.app.failed)

    def click(self, text, wait=True):
        def buttons(parent):
            for child in parent.winfo_children():
                if isinstance(child, launcher.tk.Button) and child["text"].strip().startswith(text):
                    yield child
                yield from buttons(child)

        button = next(buttons(self.root))
        self.assertEqual(str(button["state"]), "normal")
        button.invoke()
        if wait:
            self.settle()

    def test_cancel_and_retry_setup(self):
        def cancelled():
            if self.session.cancel_install.wait(3):
                raise RuntimeError("Setup cancelled.")

        with patch.object(launcher.messagebox, "askyesno", return_value=True):
            with patch.object(self.session, "install", side_effect=cancelled):
                self.click("Install Vinegar", wait=False)
                self.assertTrue(self.app.installing)
                self.click("Cancel setup")
                self.assertIn("cancelled", self.app.setup_error)
            with patch.object(self.session, "install", side_effect=RuntimeError("Offline")):
                self.click("Retry setup")
                self.assertEqual(self.app.setup_error, "Offline")
                self.assertFalse(self.session.cancel_install.is_set())
            with patch.object(self.session, "install"):
                self.click("Retry setup")
                self.assertEqual(self.app.tab, "Studio")
                self.assertIsNone(self.app.setup_error)

    def test_diagnostics_and_manual_update(self):
        report = [("Check", "OpenGL", "Software rendering")]
        with (
            patch.object(checks, "diagnostics", return_value=report),
            patch.object(checks, "check_updates", return_value=("v9.0.0", True)) as request,
        ):
            self.click("Diagnostics")
            self.click("Refresh")
            self.click("Copy report")
            self.assertIn("Software rendering", self.root.clipboard_get())
            request.assert_not_called()
            self.click("Check for updates")
            self.assertIn("v9.0.0 preview", self.app.update_status)
            with patch.object(self.app, "link") as link:
                self.click("Releases")
                link.assert_called_once_with(checks.RELEASES + "/tag/v9.0.0")
            request.side_effect = RuntimeError("Offline")
            self.click("Check for updates")
            self.assertEqual(self.app.update_status, "Offline")
            self.assertEqual(self.app.release_url, checks.RELEASES)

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

    def test_studio_observations_are_explicit(self):
        report = [("Found", "Studio login", "Handler registered")]
        with patch.object(checks, "diagnostics", return_value=report):
            self.click("Diagnostics")
            self.click("Studio test")
            self.click("Copy report")
            self.assertEqual(self.root.clipboard_get(), checks.format_report(report))
            self.session.launch.assert_not_called()
            with patch.object(self.app, "link") as link:
                self.click("Setup guide")
                link.assert_called_once_with(launcher.ROJO_GUIDE)
            self.app.observations["Graphics"].set("Passed")
            self.app.observations["Sign-in"].set("Failed")
            self.click("Back")
            self.click("Refresh")
            self.click("Copy report")
            copied = self.root.clipboard_get()
            self.assertIn("Graphics • Passed • Reported by tester", copied)
            self.assertIn("Sign-in • Failed • Reported by tester", copied)
            self.assertNotIn("Rojo sync", copied)
            self.assertFalse(self.library.file.exists())

    @unittest.skipUnless(os.getenv("TEST_ROJO"), "set TEST_ROJO to exercise the sample controls")
    def test_studio_sample_controls(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.session.backend = ["fake-vinegar"]
        with (
            patch.object(runix, "PORT", port),
            patch.object(runix, "executable", return_value=os.environ["TEST_ROJO"]),
            patch.object(checks, "diagnostics", return_value=[("Info", "Display", "X11")]),
        ):
            self.click("Diagnostics")
            self.click("Studio test")
            self.click("Open sample")
            place = self.session.launch.call_args.args[0]
            self.assertTrue(place.is_file())
            self.click("Turn green")
            self.assertTrue(self.session.sample_green)
            self.click("Projects")
            self.click("Studio test")
            self.click("Turn blue")
            self.assertFalse(self.session.sample_green)
            self.click("Stop test")
            self.assertFalse(self.session.running())
            self.assertFalse(place.exists())
            self.assertEqual(self.app.observations["Rojo sync"].get(), "Untested")
