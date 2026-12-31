"""Offline checks for local diagnostics and GitHub version comparison."""

import io
import json
import os
import subprocess
import unittest
import urllib.error
from unittest.mock import patch

import checks
import runix


class ChecksTest(unittest.TestCase):
    def test_newest_numeric_preview(self):
        data = [
            {"tag_name": "v0.9.0"},
            {"tag_name": "v0.10.0", "prerelease": True},
            {"tag_name": "v3.0.0", "draft": True},
            {"tag_name": "v4.0.0/../../other"},
            {"tag_name": None},
        ]
        with (
            patch.object(runix, "VERSION", "0.2.0"),
            patch(
                "urllib.request.urlopen", return_value=io.BytesIO(json.dumps(data).encode())
            ) as request,
        ):
            self.assertEqual(checks.check_updates(), ("v0.10.0", True))
            self.assertEqual(request.call_args.args[0].full_url, checks.API)
            self.assertTrue(request.call_args.kwargs["context"].check_hostname)

    def test_current_and_older(self):
        with patch.object(runix, "VERSION", "0.3.0"):
            self.assertIsNone(checks.latest_release([{"tag_name": "v0.3.0"}]))
        self.assertIsNone(checks.latest_release([{"tag_name": "v0.0.1"}]))

    def test_dev_build_offers_matching_release(self):
        with patch.object(runix, "VERSION", "0.3.0-dev"):
            self.assertIsNone(checks.latest_release([{"tag_name": "v0.2.0"}]))
            self.assertEqual(checks.latest_release([{"tag_name": "v0.3.0"}]), ("v0.3.0", False))

    def test_invalid_or_unavailable_releases(self):
        for data in ([], {}, [{"tag_name": "v1"}]):
            with self.assertRaises((ValueError, TypeError)):
                checks.latest_release(data)
        with (
            patch("urllib.request.urlopen", side_effect=TimeoutError),
            self.assertRaisesRegex(RuntimeError, "connection"),
        ):
            checks.check_updates()
        error = urllib.error.HTTPError(checks.API, 403, "", {}, None)
        with (
            patch("urllib.request.urlopen", side_effect=error),
            self.assertRaisesRegex(RuntimeError, "limited"),
        ):
            checks.check_updates()
        with (
            patch("urllib.request.urlopen", return_value=io.BytesIO(b"not JSON")),
            self.assertRaisesRegex(RuntimeError, "read GitHub"),
        ):
            checks.check_updates()

    def test_gpu_and_software_devices(self):
        gl = "OpenGL renderer string: Test GPU\nOpenGL core profile version string: 4.6.0 Mesa"
        vk = """GPU0:
    apiVersion = 1.4.1
    deviceName = Test GPU
GPU1:
    apiVersion = 1.3.0
    deviceType = PHYSICAL_DEVICE_TYPE_CPU
    deviceName = llvmpipe"""
        with patch.object(checks, "probe", side_effect=[gl, vk]):
            self.assertEqual(
                list(checks.graphics()),
                [("OK", "OpenGL", "4.6 on Test GPU"), ("Found", "Vulkan", "1.4.1 on Test GPU")],
            )
        for invalid in (gl.replace("4.6", "4.3"), gl.replace("Test GPU", "llvmpipe")):
            with patch.object(checks, "probe", side_effect=[invalid, vk.split("GPU1:")[1]]):
                self.assertEqual([status for status, _, _ in checks.graphics()], ["Check", "Check"])

    def test_partial_report_without_display_or_tools(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(runix, "detect", return_value=[]),
            patch.object(runix, "executable", return_value=None),
            patch.object(checks, "probe", return_value=""),
        ):
            results = {key: status for status, key, _ in checks.diagnostics()}
        self.assertEqual(results["Display"], "Check")
        self.assertEqual(results["OpenGL"], "Unknown")
        self.assertEqual(results["Vulkan"], "Unknown")
        self.assertEqual(results["Vinegar"], "Check")
        self.assertEqual(results["rojo"], "Optional")

    def test_host_distribution_and_package(self):
        with (
            patch.object(runix, "SANDBOX", True),
            patch.object(
                checks, "probe", return_value='NAME=Fedora\nPRETTY_NAME="Fedora Linux 44"'
            ) as probe,
        ):
            self.assertEqual(checks.distribution(), "Fedora Linux 44")
            self.assertEqual(checks.package(), "Flatpak")
            probe.assert_called_once_with("cat", "/etc/os-release")
            probe.return_value = ""
            self.assertEqual(checks.distribution(), "Unknown host")
        with patch.object(runix, "SANDBOX", False):
            for env, expected in (
                ({}, "Source"),
                ({"RUNIX_NIX": "1"}, "Nix"),
                ({"APPIMAGE": "/private"}, "AppImage"),
            ):
                with patch.dict(os.environ, env, clear=True):
                    self.assertEqual(checks.package(), expected)

    def test_display_modes(self):
        for env, expected in (
            ({"DISPLAY": ":0"}, "X11"),
            ({"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-1"}, "XWayland"),
            ({"DISPLAY": ":1", "XDG_SESSION_TYPE": "wayland"}, "XWayland"),
            ({"WAYLAND_DISPLAY": "wayland-1"}, "Wayland without an X display. Enable XWayland."),
        ):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                detail = next(detail for _, name, detail in checks.diagnostics() if name == "Display")
                self.assertEqual(detail, expected)

    def test_sign_in_queries_only_local_registrations(self):
        for handler, status in (
            ("org.vinegarhq.Vinegar.desktop", "Found"),
            ("other.desktop", "Check"),
            ("", "Unknown"),
        ):
            with patch.object(checks, "probe", side_effect=["personal.desktop", handler]) as probe:
                results = list(checks.sign_in())
                self.assertEqual([row[0] for row in results], ["Found", status])
                self.assertNotIn(".desktop", checks.format_report(results))
                self.assertEqual(
                    [call.args for call in probe.call_args_list],
                    [
                        ("xdg-mime", "query", "default", "x-scheme-handler/" + scheme)
                        for scheme in ("https", "roblox-studio-auth")
                    ],
                )

    def test_hybrid_graphics(self):
        gl = "OpenGL renderer string: Mesa Intel(R) Graphics\nOpenGL core profile version string: 4.6 (Core Profile) Mesa"
        vk = "GPU0:\n apiVersion = 1.3.1\n deviceName = Intel Graphics\nGPU1:\n apiVersion = 1.4.0\n deviceName = AMD Radeon"
        with patch.object(checks, "probe", side_effect=[gl, vk]):
            opengl, vulkan = checks.graphics()
            self.assertEqual(opengl, ("OK", "OpenGL", "4.6 on Mesa Intel(R) Graphics"))
            self.assertEqual(
                vulkan, ("Found", "Vulkan", "1.3.1 on Intel Graphics, 1.4.0 on AMD Radeon")
            )

    def test_probe_timeout(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("glxinfo", 5)):
            self.assertEqual(checks.probe("glxinfo", "-B"), "")
