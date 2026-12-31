"""Local settings, dependency checks and child processes for Runix."""

import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

VERSION = "0.3.0-dev"
NAME = "Runix"
APP_ID = "io.github.Cephalode.Runix"
VINEGAR_ID = "org.vinegarhq.Vinegar"
FLATHUB = f"https://flathub.org/repo/appstream/{VINEGAR_ID}.flatpakref"
PROJECT = "default.project.json"
PORT = 34872
SANDBOX = os.environ.get("FLATPAK_ID") == APP_ID
HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "runix"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def read_object(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class Library:
    def __init__(self, config=CONFIG):
        self.file = config / "runix/settings.json"
        data = read_object(
            self.file if self.file.exists() else config / "rojo-studio-launcher/projects.json"
        )
        self.folders = []
        for key in ("roots", "extra"):
            items = data.get(key)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, str) and item and "\0" not in item:
                        self.add(Path(item))
        self.last = data.get("last")
        self.developer = data.get("developer") is True
        self.auto = data.get("auto") is True

    def add(self, path):
        path = path.expanduser().resolve()
        if path not in self.folders:
            self.folders.append(path)

    def save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.file.parent, delete=False) as f:
            json.dump(
                {
                    "roots": list(map(str, self.folders)),
                    "last": self.last,
                    "developer": self.developer,
                    "auto": self.auto,
                },
                f,
                indent=2,
            )
        os.replace(f.name, self.file)

    def projects(self):
        result = {}
        skip = {"node_modules", "build", "dist", "target"}
        for root in self.folders:
            for folder, dirs, files in os.walk(root):
                p = Path(folder)
                if PROJECT in files:
                    dirs.clear()
                    data = read_object(p / PROJECT)
                    if isinstance(data.get("tree"), dict):
                        result[p] = str(data.get("name") or p.name)
                elif len(p.relative_to(root).parts) >= 3:
                    dirs.clear()
                else:
                    dirs[:] = sorted(d for d in dirs if d not in skip and not d.startswith("."))
        return result


def executable(name):
    for directory in (".local/bin", ".rokit/bin", ".nix-profile/bin"):
        path = HOME / directory / name
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return shutil.which(name)


def host_command():
    return ["flatpak-spawn", "--host", f"--directory={HOME}"] if SANDBOX else []


def flatpak():
    if SANDBOX:
        return [*host_command(), "flatpak"]
    path = shutil.which("flatpak")
    return [path] if path else []


def detect():
    native = None if SANDBOX else executable("vinegar")
    if native:
        return [native]
    cmd = flatpak()
    if cmd:
        try:
            check = subprocess.run(
                [*cmd, "info", VINEGAR_ID],
                timeout=8,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if check.returncode == 0:
                return [*cmd, "run", VINEGAR_ID]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return []


def studio_command(backend, place=None, settings=False):
    if not backend:
        raise RuntimeError("Install Vinegar first.")
    command = list(backend)
    if settings:
        return [*command, "manage"]
    if place is not None:
        if command[-1] == VINEGAR_ID:
            # Share only the generated place directory for this particular launch.
            command.insert(-1, f"--filesystem={place.parent}")
        return [*command, "run", "Z:" + str(place).replace("/", "\\")]
    return [*command, "run"]


def tail(path):
    try:
        with path.open("rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 24576))
            return ANSI.sub("", f.read().decode("utf-8", "replace")).strip()
    except OSError:
        return ""


def install_hint(output):
    text = output.lower()
    if "no space" in text or "disk full" in text or "free space" in text:
        return "Free up disk space, then retry the installation."
    if "portal call failed" in text or "session helper" in text:
        return "Check the Flatpak session helper. Sign out and back in, then retry."
    if "permission denied" in text or "not authorized" in text:
        return "Check your user’s Flatpak permissions or install Vinegar from your software center."
    if any(word in text for word in ("offline", "network", "resolve", "connection", "timed out")):
        return "Check your connection to Flathub and retry."
    return "Review the setup log, then retry or follow the install guide."


class Session:
    """Only retain handles to processes created by this window."""

    def __init__(self, cache=CACHE):
        self.cache = cache
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.backend = []
        self.server = None
        self.serving = None
        self.sample = None
        self.sample_green = False
        self.studios = []
        self.cancel_install = threading.Event()
        self.install_stage = ""

    def log(self, name):
        return self.cache / (name + ".log")

    def run(self, args, cwd=None, log="task", timeout=120, append=False):
        with self.log(log).open("ab" if append else "wb") as output:
            result = subprocess.run(
                args,
                cwd=cwd,
                stdout=output,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        if result.returncode:
            raise RuntimeError(
                f"{Path(args[0]).name} exited with code {result.returncode}. See the log."
            )

    def install(self):
        cmd = flatpak()
        if not cmd:
            raise RuntimeError("Install Flatpak using your distribution’s setup guide.")
        self.install_stage = "Checking for Vinegar"
        self.log("setup").write_text("")
        self.backend = detect()
        if self.backend:
            return
        if self.cancel_install.is_set():
            raise RuntimeError("Setup cancelled. Retry when ready.")
        self.install_stage = "Installing Vinegar and required runtimes"
        if SANDBOX:
            # Tie the host installer to the lifetime of this flatpak-spawn process.
            cmd.insert(-1, "--watch-bus")
        proc = self.spawn([*cmd, "install", "--user", "--noninteractive", FLATHUB], "setup", HOME)
        deadline = time.monotonic() + 1800
        while proc.poll() is None:
            if self.cancel_install.wait(0.25) or time.monotonic() >= deadline:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                if self.cancel_install.is_set():
                    raise RuntimeError("Setup cancelled. Retry when ready.")
                raise RuntimeError("Setup timed out. Check your connection and retry.")
        self.install_stage = "Verifying installation"
        self.backend = detect()
        if not self.backend:
            raise RuntimeError(install_hint(tail(self.log("setup"))))

    def spawn(self, cmd, log, cwd=None):
        with self.log(log).open("wb") as out:
            return subprocess.Popen(
                cmd,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

    def launch(self, place=None, settings=False):
        cmd = studio_command(self.backend, place, settings)
        self.studios.append(self.spawn(cmd, "settings" if settings else "studio", HOME))

    def running(self):
        return self.server is not None and self.server.poll() is None

    def stop(self):
        if self.running():
            # Rokit can leave the real Rojo process running if only the shim exits.
            # spawn() creates a separate session, so this group belongs to this launch.
            try:
                os.killpg(self.server.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                self.server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.server.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.server.wait()
        self.server = self.serving = None
        if self.sample:
            self.sample.cleanup()
            self.sample = None

    @staticmethod
    def rojo(*, sample=False):
        exe = executable("rojo")
        if not exe:
            raise RuntimeError("Install the Rojo CLI to use project tools.")
        if sample and Path(exe).resolve() == (HOME / ".rokit/bin/rojo").resolve():
            # The disposable project has no Rokit manifest. Never fetch tools or
            # change the version selected by Rokit for the user's own projects.
            storage = HOME / ".rokit/tool-storage/rojo-rbx/rojo"
            installed = {
                tuple(map(int, path.parent.name.split("."))): path
                for path in storage.glob("7.*/rojo")
                if re.fullmatch(r"7\.\d+\.\d+", path.parent.name)
                and path.is_file()
                and os.access(path, os.X_OK)
            }
            if not installed:
                raise RuntimeError("Install Rojo 7 with Rokit or use a standalone CLI for the sample.")
            return str(installed[max(installed)])
        return exe

    def serve(self, project, *, exe=None):
        if self.running():
            if project == self.serving:
                return
            raise RuntimeError("Stop the current Rojo server before switching projects.")
        exe = exe or self.rojo()
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", PORT))
            except OSError as err:
                raise RuntimeError(f"Port {PORT} is busy. Close the other server first.") from err
        self.server = self.spawn(
            [exe, "serve", "--address", "127.0.0.1", "--port", str(PORT)], "rojo", project
        )
        for _ in range(100):
            if not self.running():
                raise RuntimeError("Rojo exited during startup. Check the Rojo log.")
            try:
                with socket.create_connection(("127.0.0.1", PORT), timeout=0.1):
                    self.serving = project
                    return
            except OSError:
                time.sleep(0.1)
        self.stop()
        raise RuntimeError("Rojo did not start within the expected time.")

    def restart(self, project):
        self.stop()
        self.serve(project)

    def build(self, project):
        # Never overwrite a user's original place or trust a project's display name as a path.
        key = hashlib.sha256(os.fsencode(project)).hexdigest()[:16]
        base = HOME / "Runix/Places" if SANDBOX else self.cache / "places"
        folder = base / key
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = folder / "project.rbxlx"
        with tempfile.TemporaryDirectory(dir=folder) as staging:
            temp = Path(staging) / target.name
            self.run([self.rojo(), "build", "-o", str(temp)], project)
            os.replace(temp, target)
        return target

    def start_project(self, project):
        if not self.backend:
            raise RuntimeError("Set up Vinegar on the Studio tab first.")
        if self.running() and self.serving != project:
            raise RuntimeError("Stop the current Rojo server before switching projects.")
        place = self.build(project)
        already_running = self.running()
        self.serve(project)
        try:
            self.launch(place)
        except OSError:
            if not already_running:
                self.stop()
            raise

    @staticmethod
    def write_block(project, green):
        properties = {"Anchored": True, "Size": [16, 4, 16], "Color": [0, 1, 0] if green else [0, 0, 1]}
        model = {"ClassName": "Part", "Properties": properties}
        with tempfile.NamedTemporaryFile("w", dir=project, delete=False) as output:
            json.dump(model, output)
        os.replace(output.name, project / "block.model.json")

    def start_sample(self):
        if self.running():
            raise RuntimeError("Stop the current Rojo server before testing sync.")
        if not self.backend:
            raise RuntimeError("Set up Vinegar on the Studio tab first.")
        rojo = self.rojo(sample=True)
        self.stop()
        base = HOME / "Runix/Places" if SANDBOX else self.cache
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Keep disposable projects out of the user's project discovery scan.
        self.sample = tempfile.TemporaryDirectory(prefix=".runix-test-", dir=base)
        try:
            project = Path(self.sample.name) / "Runix Test"
            project.mkdir()
            workspace = {"$className": "Workspace", "RunixBlock": {"$path": "block.model.json"}}
            tree = {"$className": "DataModel", "Workspace": workspace}
            (project / PROJECT).write_text(json.dumps({"name": "Runix Test", "tree": tree}))
            self.sample_green = False
            self.write_block(project, False)
            place = project.parent / "place" / "Runix Test.rbxlx"
            place.parent.mkdir()
            self.run([rojo, "build", "-o", str(place)], project)
            self.serve(project, exe=rojo)
            self.launch(place)
        except Exception:
            self.stop()
            raise

    def change_sample(self):
        if not self.sample or not self.running():
            raise RuntimeError("Open the test place first.")
        self.write_block(self.serving, not self.sample_green)
        self.sample_green = not self.sample_green

    def lint(self, project):
        self.log("task").write_text("")
        failed = []
        for name, args in (("selene", ["src"]), ("stylua", ["--check", "src"])):
            tool = executable(name)
            if not tool:
                failed.append(name + " missing")
                continue
            try:
                self.run([tool, *args], project, append=True)
            except RuntimeError:
                failed.append(name + " failed")
        if failed:
            raise RuntimeError(", ".join(failed))
