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
        self.assertIsNone(checks.latest_release([{"tag_name": "v" + runix.VERSION}]))
        self.assertIsNone(checks.latest_release([{"tag_name": "v0.0.1"}]))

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

    def test_probe_timeout(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("glxinfo", 5)):
            self.assertEqual(checks.probe("glxinfo", "-B"), "")
