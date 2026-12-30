"""Run with python3 -m unittest. No Studio, Wine, or user settings are touched."""

import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

import launcher
import runix as r


class RunixTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.session = r.Session(self.home / "cache")
        self.addCleanup(self.session.stop)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for ctx in (
            patch.object(r, "HOME", self.home),
            patch.object(r, "SANDBOX", False),
            patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.bin)}),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)

    def tool(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o755)
        return str(path)

    def fake_vinegar(self):
        # Some /bin/sh implementations interpret \t and \c in Wine paths with echo.
        return self.tool("vinegar", r'printf "%s\n" "$@"')

    def project(self, name="Example"):
        path = self.home / name
        path.mkdir()
        (path / r.PROJECT).write_text(json.dumps({"name": "Game", "tree": {"$className": "DataModel"}}))
        return path

    def test_first_run(self):
        self.assertEqual(r.detect(), [])
        with self.assertRaises(RuntimeError):
            self.session.launch()
        self.assertFalse(r.Library(self.home).projects())

    def test_native_without_project(self):
        path = self.fake_vinegar()
        self.session.backend = r.detect()
        self.assertEqual(self.session.backend, [path])
        self.session.launch()
        self.assertEqual(self.session.studios[0].wait(timeout=3), 0)
        self.assertEqual(r.tail(self.session.log("studio")), "run")
        self.assertEqual(r.studio_command([path], settings=True), [path, "manage"])

    def test_flatpak_install_and_recheck(self):
        path = self.tool(
            "flatpak",
            r"""
case "$1" in
info) test -f "$HOME/installed" ;;
install) printf "%s\n" "$@" > "$HOME/installed" ;;
*) exit 1 ;;
esac""",
        )
        self.assertEqual(r.detect(), [])
        self.session.install()
        self.assertEqual(
            (self.home / "installed").read_text().splitlines(),
            ["install", "--user", "--noninteractive", r.FLATHUB],
        )
        self.assertEqual(self.session.backend, [path, "run", r.VINEGAR_ID])
        self.assertEqual(
            r.studio_command(self.session.backend, Path("/tmp/a b/g.rbxlx")),
            [path, "run", "--filesystem=/tmp/a b", r.VINEGAR_ID, "run", r"Z:\tmp\a b\g.rbxlx"],
        )
        with patch.object(r, "SANDBOX", True):
            self.assertEqual(
                r.flatpak(), ["flatpak-spawn", "--host", f"--directory={self.home}", "flatpak"]
            )

    def test_failed_install(self):
        self.tool("flatpak", "echo offline; exit 1")
        with self.assertRaisesRegex(RuntimeError, "connection"):
            self.session.install()
        self.assertEqual(r.tail(self.session.log("setup")), "offline")
        self.assertEqual(self.session.backend, [])

    def test_cancel_stops_only_installer(self):
        self.tool("flatpak", "exit 1")
        with (
            patch.object(self.session, "spawn") as spawn,
            patch.object(
                self.session.cancel_install,
                "wait",
                side_effect=lambda _: self.session.cancel_install.set() or True,
            ),
        ):
            proc = spawn.return_value
            proc.poll.return_value = None
            proc.wait.side_effect = [subprocess.TimeoutExpired("flatpak", 5), 0]
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                self.session.install()
            proc.terminate.assert_called_once()
            proc.kill.assert_called_once()

    def test_setup_rechecks_before_retry(self):
        self.tool("flatpak", 'test "$1" = info')
        with patch.object(self.session, "spawn") as spawn:
            self.session.install()
            spawn.assert_not_called()
        self.assertEqual(self.session.backend[-1], r.VINEGAR_ID)

    def test_setup_error_hints(self):
        self.assertIn("disk", r.install_hint("No space left on device"))
        self.assertIn("session helper", r.install_hint("Portal call failed"))
        self.assertIn("permissions", r.install_hint("Permission denied"))
        self.assertIn("log", r.install_hint("unspecified failure"))

    def test_library_migration_and_invalid_project(self):
        game = self.project()
        other = self.project("other")
        (other / r.PROJECT).write_text("[]")
        legacy = self.home / "rojo-studio-launcher/projects.json"
        legacy.parent.mkdir()
        legacy.write_text(
            json.dumps({"roots": [str(self.home)], "extra": [str(game)], "last": str(game)})
        )
        lib = r.Library(self.home)
        self.assertEqual(lib.projects(), {game: "Game"})
        self.assertFalse(lib.auto)
        lib.auto = True
        lib.save()
        self.assertTrue(r.Library(self.home).auto)
        self.assertNotIn("auto", legacy.read_text())

    def test_build_preserves_original_and_separates_same_name(self):
        self.tool("rojo", 'echo built > "$3"')
        game = self.project()
        original = game / "Game.rbxlx"
        original.write_text("my work")
        place = self.session.build(game)
        self.assertNotEqual(place, self.session.build(self.project("second")))
        self.assertEqual(original.read_text(), "my work")
        self.assertEqual(place.read_text(), "built\n")
        self.tool("rojo", 'echo broken > "$3"; exit 1')
        with self.assertRaises(RuntimeError):
            self.session.build(game)
        self.assertEqual(place.read_text(), "built\n")

    def test_existing_listener_is_untouched(self):
        self.tool("rojo", "exit 1")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with patch.object(r, "PORT", listener.getsockname()[1]):
                with self.assertRaisesRegex(RuntimeError, "busy"):
                    self.session.serve(self.project())
                self.session.stop()
                with socket.create_connection(listener.getsockname(), timeout=1):
                    pass

    def test_missing_lint_tools(self):
        with self.assertRaisesRegex(RuntimeError, "selene missing, stylua missing"):
            self.session.lint(self.project())

    def test_desktop_entry_quotes_spaces(self):
        with patch.dict(
            os.environ, {"XDG_DATA_HOME": str(self.home), "APPIMAGE": "/tmp/Runix Launcher.AppImage"}
        ):
            desktop = launcher.install_desktop()
            self.assertIn('Exec="/tmp/Runix Launcher.AppImage"', desktop.read_text())

    @unittest.skipUnless(os.getenv("TEST_ROJO"), "set TEST_ROJO to a standalone Rojo executable")
    def test_real_rojo(self):
        (self.bin / "rojo").symlink_to(os.environ["TEST_ROJO"])
        self.fake_vinegar()
        self.session.backend = r.detect()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with patch.object(r, "PORT", port):
            self.session.start_project(self.project("sample game"))
            self.assertTrue(self.session.running())
            self.assertEqual(self.session.studios[0].wait(timeout=3), 0)
            (place,) = (self.session.cache / "places").glob("*/project.rbxlx")
            self.assertEqual(
                r.tail(self.session.log("studio")).splitlines(),
                ["run", str(PureWindowsPath("Z:/", place))],
            )
            self.session.restart(self.session.serving)
            self.assertTrue(self.session.running())
            self.session.stop()
            self.assertFalse(self.session.running())


if __name__ == "__main__":
    unittest.main()
