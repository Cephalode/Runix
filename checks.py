"""Read-only diagnostics and on-demand Runix release checks."""

import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import urllib.error
import urllib.request
from http.client import HTTPException
from pathlib import Path

import runix as r

RELEASES = "https://github.com/Cephalode/Runix/releases"
API = "https://api.github.com/repos/Cephalode/Runix/releases?per_page=100"


def latest_release(data):
    """Only accept Runix's numeric version tags. Never follow a URL from the response."""
    if not isinstance(data, list):
        raise TypeError("Invalid release list")
    releases = {}
    for item in data:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = item.get("tag_name")
        if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag):
            continue
        releases[tuple(map(int, tag[1:].split(".")))] = (tag, bool(item.get("prerelease")))
    if not releases:
        raise ValueError("No published versions")
    newest = max(releases)
    current = tuple(map(int, r.VERSION.removesuffix("-dev").split(".")))
    if newest > current or (newest == current and r.VERSION.endswith("-dev")):
        return releases[newest]
    return None


def check_updates():
    request = urllib.request.Request(API, headers={"User-Agent": f"Runix/{r.VERSION}"})
    try:
        context = ssl.create_default_context()
        # Portable Python can default to a missing /etc/ssl/cert.pem.
        if not ssl.get_default_verify_paths().cafile and not os.environ.get("SSL_CERT_FILE"):
            for bundle in (
                "/etc/ssl/certs/ca-certificates.crt",
                "/etc/pki/tls/certs/ca-bundle.crt",
                "/etc/ssl/certs/ca-bundle.crt",
            ):
                if Path(bundle).is_file():
                    context.load_verify_locations(cafile=bundle)
                    break
        with urllib.request.urlopen(request, timeout=8, context=context) as response:
            return latest_release(json.loads(response.read(2_000_000)))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise RuntimeError("GitHub limited requests. Try again later or open Releases.") from exc
        raise RuntimeError(f"GitHub returned HTTP {exc.code}. Try again later.") from exc
    except (OSError, HTTPException) as exc:
        raise RuntimeError("Could not reach GitHub. Check your connection and system clock.") from exc
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Could not read GitHub releases. Open Releases to check manually.") from exc


def probe(*command):
    """Run a fixed, non-interactive system query on the desktop that runs Studio."""
    args = list(command)
    if r.SANDBOX:
        args = [*r.host_command(), "--watch-bus", "--env=LC_ALL=C", *args]
    try:
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def graphics():
    gl = probe("glxinfo", "-B")
    renderer = re.search(r"^OpenGL renderer string: (.+)", gl, re.MULTILINE)
    version = re.search(r"^OpenGL (?:core profile )?version string: (\d+)\.(\d+)", gl, re.MULTILINE)
    if renderer and version:
        name = renderer[1].strip()
        if re.search("llvmpipe|softpipe|swrast|software rasterizer", name, re.IGNORECASE):
            yield "Check", "OpenGL", f"Software rendering ({name}). Check the GPU driver."
        elif tuple(map(int, version.groups())) < (4, 4):
            yield "Check", "OpenGL", f"{version[1]}.{version[2]} on {name}. Vinegar needs 4.4 or later."
        else:
            yield "OK", "OpenGL", f"{version[1]}.{version[2]} on {name}"
    else:
        yield (
            "Unknown",
            "OpenGL",
            "Check the display and install glxinfo (Mesa utilities) to test OpenGL 4.4.",
        )

    vk = probe("vulkaninfo", "--summary")
    devices = []
    for section in re.split(r"^GPU\d+:", vk, flags=re.MULTILINE):
        name = re.search(r"deviceName\s*=\s*(.+)", section)
        api = re.search(r"apiVersion\s*=\s*([0-9.]+)", section)
        if name and api and "PHYSICAL_DEVICE_TYPE_CPU" not in section:
            devices.append(f"{api[1]} on {name[1].strip()}")
    if devices:
        yield "Found", "Vulkan", ", ".join(devices)
    elif "PHYSICAL_DEVICE_TYPE_CPU" in vk:
        yield "Check", "Vulkan", "Only software devices found. Check your Vulkan driver."
    else:
        yield "Unknown", "Vulkan", "Install vulkan-tools and check the driver to verify Vulkan support."


def distribution():
    if r.SANDBOX:
        # The runtime's /etc/os-release describes Freedesktop, not the user's desktop.
        release = probe("cat", "/etc/os-release")
        name = re.search(r"^PRETTY_NAME=(.+)$", release, re.MULTILINE)
        return name[1].strip("\"'") if name else "Unknown host"
    try:
        return platform.freedesktop_os_release()["PRETTY_NAME"]
    except OSError:
        return "Unknown distribution"


def package():
    if r.SANDBOX:
        return "Flatpak"
    if os.getenv("RUNIX_NIX"):
        return "Nix"
    return "AppImage" if os.getenv("APPIMAGE") else "Source"


def sign_in():
    for name, scheme, hint in (
        ("Browser", "https", "Check your default browser."),
        ("Studio login", "roblox-studio-auth", "Check Vinegar’s desktop integration."),
    ):
        handler = probe("xdg-mime", "query", "default", f"x-scheme-handler/{scheme}")
        if (
            scheme == "roblox-studio-auth"
            and handler.endswith(".desktop")
            and "vinegar" not in handler.lower()
        ):
            yield "Check", name, "A different app may handle Studio sign-in. Check your link settings."
        elif handler.endswith(".desktop"):
            yield "Found", name, f"Handler registered for {scheme} links."
        else:
            yield "Unknown", name, f"Could not confirm a {scheme} handler. {hint}"


def diagnostics():
    arch = platform.machine()
    yield "OK" if arch == "x86_64" else "Check", "System", f"{distribution()} · {arch}"
    yield "Info", "Runix package", f"{package()} · Linux {platform.release()}"
    wayland = os.getenv("WAYLAND_DISPLAY") or os.getenv("XDG_SESSION_TYPE") == "wayland"
    if os.getenv("DISPLAY"):
        yield "Info", "Display", "XWayland" if wayland else "X11"
    elif wayland:
        yield "Check", "Display", "Wayland without an X display. Enable XWayland."
    else:
        yield "Check", "Display", "No X display. Enable X11 or XWayland."
    drivers = set()
    for driver in Path("/sys/class/drm").glob("card[0-9]*/device/driver"):
        try:
            drivers.add(driver.readlink().name)
        except OSError:
            continue
    if drivers:
        yield "Found", "GPU drivers", ", ".join(sorted(drivers))
    free = shutil.disk_usage(r.HOME).free / 2**30
    yield "Info", "Home storage", f"{free:.1f} GiB free. Setup can download several GiB."
    backend = r.detect()
    flatpak = probe("flatpak", "--version") if r.flatpak() else ""
    if backend:
        yield "Found", "Vinegar", "Flatpak" if backend[-1] == r.VINEGAR_ID else "Native executable"
    else:
        yield "Check", "Vinegar", "Use the Studio tab to finish setup."
    if flatpak:
        yield "Found", "Flatpak", flatpak
    elif r.SANDBOX:
        yield "Check", "Flatpak", "Host service unavailable. Check the Flatpak session helper."
    else:
        yield "Optional" if backend else "Check", "Flatpak", "Missing. Needed for guided installation."
    yield from sign_in()
    yield from graphics()
    for tool in ("rojo", "selene", "stylua"):
        found = bool(r.executable(tool))
        yield (
            "Found" if found else "Optional",
            tool,
            "Executable detected" if found else "Not installed",
        )


def format_report(report):
    lines = [f"Runix {r.VERSION}"] + [
        f"{name} • {status} • {detail}" for status, name, detail in report
    ]
    return "\n".join(lines)
