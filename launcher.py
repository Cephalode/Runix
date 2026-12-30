#!/usr/bin/env python3
"""Rojo Studio Launcher.

Runs `rojo serve` for a Rojo project, opens its place file in Roblox Studio
through Vinegar, and shows what both are doing. Python stdlib only.

Projects are discovered from the folders in ~/.config/rojo-studio-launcher/projects.json
(default: ~/dev/roblox). Any subfolder with a default.project.json is a project.

    launcher.py                         open the window (last used project)
    launcher.py --project ~/dev/roblox/my-game
    launcher.py --install-desktop       write a launcher entry and exit
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_NAME = "Rojo Studio Launcher"
APP_CLASS = "rojo-studio-launcher"
HERE = Path(__file__).resolve().parent
CACHE_ROOT = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / APP_CLASS
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / APP_CLASS
REGISTRY_FILE = CONFIG_DIR / "projects.json"
PROJECT_FILE = "default.project.json"
SKIP_DIRS = {"node_modules", ".git", "build", "dist", "target"}
DISCOVER_DEPTH = 3

UI_PORT = 47322
ROJO_PORT = 34872
ROJO_URL = f"http://127.0.0.1:{ROJO_PORT}"
IDLE_EXIT_SECONDS = 45
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

DEFAULT_SETTINGS = {"auto_studio": True}
PROJECT_DIR = None
PROJECT_NAME = ""
PLACE_FILE = Path("place.rbxlx")
STATE_DIR = CACHE_ROOT / "none"
LOGS = {}
SOURCE_ENTRIES = []

HOME = Path.home()
PREFIX_REGISTRY = HOME / ".local/share/vinegar/prefixes/studio/user.reg"
COOKIE_KEY_PREFIX = "[Software\\\\Wine\\\\Credential Manager\\\\Generic: https://www.roblox.com:RobloxStudioAuth.ROBLOSECURITY"
LOCK = threading.RLock()
ACTIVITY = []
CHILDREN = []
LAST_POLL = [None]
SETTINGS = dict(DEFAULT_SETTINGS)
REGISTRY = {"roots": [], "extra": [], "last": None}
DISCOVERY = {"at": 0.0, "items": []}


def tool(name, *candidates):
    for c in candidates:
        p = HOME / c
        if os.access(p, os.X_OK):
            return str(p)
    return shutil.which(name)


ROJO = tool("rojo", ".local/bin/rojo", ".rokit/bin/rojo")
SELENE = tool("selene", ".rokit/bin/selene")
STYLUA = tool("stylua", ".rokit/bin/stylua")
VINEGAR = tool("vinegar", ".nix-profile/bin/vinegar")


def configure(project_dir):
    global PROJECT_DIR, PROJECT_NAME, PLACE_FILE, STATE_DIR, LOGS, SOURCE_ENTRIES
    p = Path(str(project_dir)).expanduser().resolve()
    if not (p / PROJECT_FILE).is_file():
        return False
    try:
        PROJECT_NAME = str(json.loads((p / PROJECT_FILE).read_text()).get("name") or p.name)
    except (OSError, ValueError):
        PROJECT_NAME = p.name
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", PROJECT_NAME) or "project"
    PROJECT_DIR = p
    PLACE_FILE = p / f"{safe}.rbxlx"
    STATE_DIR = CACHE_ROOT / safe
    LOGS = {"rojo": STATE_DIR / "rojo.log", "vinegar": STATE_DIR / "vinegar.log", "task": STATE_DIR / "task.log"}
    SOURCE_ENTRIES = [p / PROJECT_FILE, p / "rokit.toml", p / "src"]
    return True


def clear_active():
    global PROJECT_DIR, PROJECT_NAME, LOGS, SOURCE_ENTRIES
    PROJECT_DIR = None
    PROJECT_NAME = ""
    LOGS = {}
    SOURCE_ENTRIES = []


def load_settings():
    SETTINGS.clear()
    SETTINGS.update(DEFAULT_SETTINGS)
    try:
        SETTINGS.update(json.loads((STATE_DIR / "settings.json").read_text()))
    except (OSError, ValueError):
        pass


def save_settings():
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        (STATE_DIR / "settings.json").write_text(json.dumps(SETTINGS))
    except OSError:
        pass


def load_registry():
    global REGISTRY
    try:
        data = json.loads(REGISTRY_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    expand = lambda items: [str(Path(i).expanduser()) for i in items or []]
    roots = data.get("roots")
    if roots is None:
        roots = [str(HOME / "dev" / "roblox")]
    REGISTRY = {"roots": expand(roots), "extra": expand(data.get("extra")), "last": data.get("last")}


def save_registry():
    try:
        REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
        REGISTRY_FILE.write_text(json.dumps(REGISTRY, indent=2) + "\n")
    except OSError:
        pass


def project_info(path):
    p = Path(path)
    info = {"path": str(p), "name": p.name, "valid": False}
    try:
        data = json.loads((p / PROJECT_FILE).read_text())
        info["name"] = str(data.get("name") or p.name)
        info["valid"] = True
    except (OSError, ValueError):
        pass
    return info


def list_projects(force=False):
    if not force and time.time() - DISCOVERY["at"] < 3:
        return DISCOVERY["items"]
    found, seen = [], set()

    def visit(folder, depth):
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            return
        for e in entries:
            try:
                if not e.is_dir(follow_symlinks=False) or e.name.startswith(".") or e.name in SKIP_DIRS:
                    continue
            except OSError:
                continue
            if (Path(e.path) / PROJECT_FILE).is_file():
                seen.add(str(Path(e.path)))
                found.append(str(Path(e.path)))
            elif depth > 1:
                visit(e.path, depth - 1)

    for root in REGISTRY["roots"]:
        if (Path(root) / PROJECT_FILE).is_file():
            seen.add(root)
            found.append(root)
        else:
            visit(root, DISCOVER_DEPTH)
    for extra in REGISTRY["extra"]:
        if extra not in seen:
            seen.add(extra)
            found.append(extra)
    DISCOVERY["items"] = [project_info(p) for p in found]
    DISCOVERY["at"] = time.time()
    return DISCOVERY["items"]


def set_active(path):
    if not configure(path):
        return {"ok": False, "error": f"No {PROJECT_FILE} in {path}"}
    load_settings()
    REGISTRY["last"] = str(PROJECT_DIR)
    save_registry()
    note(f"Project set to {PROJECT_NAME}")
    return {"ok": True}


def resolve_active(preferred=None):
    candidates = [str(Path(p).expanduser().resolve()) for p in ([preferred] if preferred else [])]
    candidates += [REGISTRY["last"]] if REGISTRY.get("last") else []
    projects = list_projects(force=True)
    paths = [p["path"] for p in projects if p["valid"]]
    for candidate in candidates:
        if candidate in paths:
            return set_active(candidate)
    for path in paths:
        return set_active(path)
    clear_active()
    return {"ok": False, "error": "no projects found"}


def registry_add(path):
    p = Path(str(path)).expanduser()
    if not p.is_dir():
        return {"ok": False, "error": f"Not a folder: {p}"}
    p = p.resolve()
    s = str(p)
    if (p / PROJECT_FILE).is_file():
        discovered = {i["path"] for i in list_projects(force=True)}
        if s not in discovered and s not in REGISTRY["extra"]:
            REGISTRY["extra"].append(s)
            save_registry()
            list_projects(force=True)
        note(f"Added project {project_info(s)['name']}")
        return set_active(s)
    if s not in REGISTRY["roots"]:
        REGISTRY["roots"].append(s)
        save_registry()
        found = [i for i in list_projects(force=True) if i["valid"]]
        note(f"Added folder {s} ({len(found)} project{'s' if len(found) != 1 else ''} found)")
    return {"ok": True}


def registry_remove(path):
    s = str(Path(str(path)).expanduser().resolve())
    changed = False
    for key in ("roots", "extra"):
        if s in REGISTRY[key]:
            REGISTRY[key].remove(s)
            changed = True
    if not changed:
        return {"ok": False, "error": "not listed"}
    save_registry()
    list_projects(force=True)
    if PROJECT_DIR is not None and str(PROJECT_DIR) == s and not any(
        str(Path(root)) == s or str(Path(root)) in s for root in REGISTRY["roots"]
    ):
        resolve_active()
    return {"ok": True}


def note(msg, ok=True):
    ACTIVITY.append({"at": time.time(), "msg": msg, "ok": ok})
    del ACTIVITY[:-8]


def task_log(text):
    try:
        with open(LOGS["task"], "ab") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {text.strip()}\n".encode())
    except (OSError, KeyError):
        pass


def append_log(name, text):
    try:
        with open(LOGS[name], "ab") as f:
            f.write(text.encode())
    except (OSError, KeyError):
        pass


def read_log(name, offset):
    try:
        with open(LOGS[name], "rb") as f:
            f.seek(max(0, offset))
            data = f.read(65536)
        return data.decode("utf-8", "replace"), max(0, offset) + len(data)
    except (OSError, KeyError):
        return "", 0


def proc_argv(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            parts = f.read().split(b"\0")
        return [p.decode("utf-8", "replace") for p in parts if p]
    except OSError:
        return []


def proc_cwd(pid):
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return None


def proc_comm(pid):
    try:
        with open(f"/proc/{pid}/comm") as f:
            return f.read().strip()
    except OSError:
        return ""


def all_pids():
    me = os.getpid()
    try:
        return [int(e) for e in os.listdir("/proc") if e.isdigit() and int(e) != me]
    except OSError:
        return []


def rojo_servers():
    servers = []
    for pid in all_pids():
        argv = proc_argv(pid)
        if argv and os.path.basename(argv[0]) == "rojo" and "serve" in argv[1:]:
            servers.append({"pid": pid, "cwd": proc_cwd(pid)})
    return servers


def rojo_pids():
    if PROJECT_DIR is None:
        return []
    return [s["pid"] for s in rojo_servers() if s["cwd"] == str(PROJECT_DIR)]


def mp_str(buf, key):
    i = buf.find(key)
    if i < 0:
        return None
    i += len(key)
    h = buf[i]
    if 0xA0 <= h <= 0xBF:
        n, start = h & 0x1F, i + 1
    elif h == 0xD9:
        n, start = buf[i + 1], i + 2
    elif h == 0xDA:
        n, start = int.from_bytes(buf[i + 1 : i + 3], "big"), i + 3
    else:
        return None
    return buf[start : start + n].decode("utf-8", "replace")


def rojo_info():
    try:
        with urllib.request.urlopen(f"{ROJO_URL}/api/rojo", timeout=1) as r:
            body = r.read()
    except (urllib.error.URLError, OSError, TimeoutError):
        return None
    return {
        "projectName": mp_str(body, b"projectName"),
        "serverVersion": mp_str(body, b"serverVersion"),
    }


def vinegar_error():
    if not LOGS:
        return None
    text, _ = read_log("vinegar", 0)
    text = ANSI.sub("", text)
    errs = re.findall(r'Error!\s+err="(.*?)"\s*$', text, re.S | re.M)
    return errs[-1].strip() if errs else None


def studio_pids():
    pids = []
    for pid in all_pids():
        if proc_comm(pid).startswith("RobloxStudioBeta"):
            pids.append(pid)
            continue
        if any(t.endswith("RobloxStudioBeta.exe") or "RobloxStudioBeta.exe " in t for t in proc_argv(pid)):
            pids.append(pid)
    return pids


def wineserver_running():
    return any(proc_comm(pid) == "wineserver" for pid in all_pids())


def stale_session(err):
    return bool(err) and "moderated" in err.lower() and "fetch: user" in err.lower()


def reset_session():
    if studio_pids():
        return {"ok": False, "error": "Close Roblox Studio before resetting its session."}
    deadline = time.time() + 15
    while wineserver_running() and time.time() < deadline:
        time.sleep(1)
    if wineserver_running():
        return {"ok": False, "error": "Wine is still running; try again in a moment."}
    if not PREFIX_REGISTRY.is_file():
        return {"ok": False, "error": f"Wine registry not found: {PREFIX_REGISTRY}"}
    lines = PREFIX_REGISTRY.read_text().split("\n")
    out, skip, removed = [], False, 0
    for line in lines:
        if line.startswith(COOKIE_KEY_PREFIX):
            skip = True
            removed += 1
            continue
        if skip:
            if line.startswith("["):
                skip = False
            else:
                removed += 1
                continue
        out.append(line)
    if not removed:
        return {"ok": True, "message": "No saved Studio login found."}
    backup = PREFIX_REGISTRY.with_name(f"user.reg.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        shutil.copy2(PREFIX_REGISTRY, backup)
        PREFIX_REGISTRY.write_text("\n".join(out))
    except OSError as e:
        return {"ok": False, "error": str(e)}
    try:
        LOGS["vinegar"].write_bytes(b"")
    except (OSError, KeyError):
        pass
    note(f"Cleared Studio's stale login (backup: {backup.name}); Studio will ask you to sign in")
    return {"ok": True}


def terminate(pids, grace=5):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + grace
    while time.time() < deadline:
        if not [p for p in pids if Path(f"/proc/{p}").exists()]:
            return
        time.sleep(0.2)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def spawn(cmd, log_name, env=None):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOGS[log_name], "ab") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=PROJECT_DIR,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env={**os.environ, **(env or {})},
        )
    CHILDREN[:] = [p for p in CHILDREN if p.poll() is None] + [proc]
    return proc


def need_project():
    if PROJECT_DIR is None:
        return {"ok": False, "error": "No project selected. Pick one in the Project menu or add a folder."}
    return None


def start_rojo(wait_seconds=15):
    fail = need_project()
    if fail:
        return fail
    if not ROJO:
        msg = "rojo not found (expected ~/.local/bin/rojo)"
        note(msg, ok=False)
        return {"ok": False, "error": msg}
    servers = rojo_servers()
    if rojo_info() and any(s["cwd"] == str(PROJECT_DIR) for s in servers):
        note(f"Rojo already serving {PROJECT_NAME}, adopting it")
        return {"ok": True, "adopted": True}
    others = [s for s in servers if s["cwd"] != str(PROJECT_DIR)]
    if others:
        names = ", ".join(sorted({Path(s["cwd"]).name for s in others}))
        terminate([s["pid"] for s in others])
        note(f"Stopped Rojo server for {names} to free port {ROJO_PORT}")
    info = rojo_info()
    if info:
        msg = f"Port {ROJO_PORT} is used by another Rojo server ({info['projectName']}) that this launcher cannot stop"
        note(msg, ok=False)
        return {"ok": False, "error": msg}
    append_log("rojo", f"\n===== rojo serve  {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    proc = spawn([ROJO, "serve"], "rojo", env={"NO_COLOR": "1"})
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if rojo_info():
            note(f"Rojo serving {PROJECT_NAME} on localhost:{ROJO_PORT}")
            return {"ok": True}
        if proc.poll() is not None:
            msg = f"rojo serve exited with code {proc.returncode}"
            note(msg, ok=False)
            return {"ok": False, "error": msg}
        time.sleep(0.25)
    note("rojo serve did not become ready in time", ok=False)
    return {"ok": False, "error": "timeout waiting for rojo serve"}


def stop_rojo():
    servers = rojo_servers()
    if not servers:
        return {"ok": True, "message": "rojo serve is not running"}
    terminate([s["pid"] for s in servers])
    note("Rojo server stopped")
    return {"ok": True}


def restart_rojo():
    stop_rojo()
    time.sleep(0.5)
    return start_rojo()


def place_is_stale():
    if not PLACE_FILE.exists():
        return True
    place_mtime = PLACE_FILE.stat().st_mtime
    for entry in SOURCE_ENTRIES:
        if entry.is_file() and entry.stat().st_mtime > place_mtime:
            return True
        if entry.is_dir():
            for child in entry.rglob("*"):
                if child.is_file() and child.stat().st_mtime > place_mtime:
                    return True
    return False


def run_tool(cmd, timeout=120):
    try:
        r = subprocess.run(cmd, cwd=PROJECT_DIR, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"
    except OSError as e:
        return 127, str(e)
    return r.returncode, (r.stdout + r.stderr).strip()


def build():
    fail = need_project()
    if fail:
        return fail
    if not ROJO:
        return {"ok": False, "error": "rojo not found"}
    code, out = run_tool([ROJO, "build", "-o", PLACE_FILE.name])
    ok = code == 0
    task_log(f"$ rojo build -o {PLACE_FILE.name}\n{out or '(no output)'}\nexit {code}\n")
    note(f"Build of {PROJECT_NAME} {'succeeded' if ok else 'failed'}", ok=ok)
    return {"ok": ok, "output": out, "code": code}


def lint():
    fail = need_project()
    if fail:
        return fail
    results = []
    ok = True
    for exe, args in ((SELENE, ["src"]), (STYLUA, ["--check", "src"])):
        if not exe:
            results.append(f"{args[0]}: tool not installed")
            continue
        code, out = run_tool([exe, *args])
        ok = ok and code == 0
        results.append(f"$ {os.path.basename(exe)} {' '.join(args)}\n{out or '(no output)'}\nexit {code}")
    out = "\n\n".join(results)
    task_log(out + "\n")
    note(f"Lint of {PROJECT_NAME}: {'passed' if ok else 'problems found'}", ok=ok)
    return {"ok": ok, "output": out}


def prepare_place():
    if place_is_stale():
        r = build()
        if not r["ok"]:
            return r
    return {"ok": True}


def open_studio():
    fail = need_project()
    if fail:
        return fail
    if not VINEGAR:
        msg = "vinegar not found (expected ~/.nix-profile/bin/vinegar)"
        note(msg, ok=False)
        return {"ok": False, "error": msg}
    r = prepare_place()
    if not r["ok"]:
        return r
    if stale_session(vinegar_error()):
        r = reset_session()
        if not r["ok"]:
            return r
    win_path = "Z:\\" + str(PLACE_FILE).replace("/", "\\")
    try:
        LOGS["vinegar"].write_bytes(b"")
    except OSError:
        pass
    append_log("vinegar", f"===== vinegar run {win_path}  {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    spawn([VINEGAR, "run", win_path], "vinegar")
    note(f"Launching Roblox Studio with {PLACE_FILE.name}")
    return {"ok": True}


def quit_studio():
    pids = studio_pids()
    if not pids:
        return {"ok": True, "message": "Studio is not running"}
    terminate(pids)
    note("Roblox Studio closed")
    return {"ok": True}


def start_all():
    r = start_rojo()
    if not r["ok"]:
        return r
    if studio_pids():
        note("Studio is already running; use Open in Studio to load the place")
        return {"ok": True, "studio": "already-running"}
    return open_studio()


ACTIONS = {
    "start_all": start_all,
    "start_rojo": start_rojo,
    "stop_rojo": stop_rojo,
    "restart_rojo": restart_rojo,
    "open_studio": open_studio,
    "quit_studio": quit_studio,
    "reset_session": reset_session,
    "build": build,
    "lint": lint,
}


def moderation_hint(err):
    if stale_session(err):
        return (
            "Roblox rejected Studio's saved login cookie; it reports expired sessions as 'User is moderated'. "
            "The launcher clears that stale cookie (registry backed up first) and relaunches Studio on its login page. "
            "Sign in there once; it opens your browser and returns to Studio."
        )
    if err and "moderated" in err.lower():
        return (
            "Vinegar's Roblox session was rejected. Sign in again from Studio's login page. "
            "If sign-in fails, check the account at roblox.com for a moderation notice."
        )
    return None


def status():
    projects = list_projects()
    info = rojo_info()
    servers = rojo_servers()
    mine = [s["pid"] for s in servers if PROJECT_DIR is not None and s["cwd"] == str(PROJECT_DIR)]
    other = None
    if info and not mine:
        other = {"projectName": info["projectName"], "dir": next((s["cwd"] for s in servers), None)}
    spids = studio_pids()
    err = vinegar_error()
    active = PROJECT_DIR is not None
    stale = stale_session(err)
    return {
        "appName": APP_NAME,
        "projects": projects,
        "active": str(PROJECT_DIR) if active else None,
        "projectName": PROJECT_NAME if active else None,
        "projectDir": str(PROJECT_DIR) if active else None,
        "placeFile": str(PLACE_FILE) if active else None,
        "placeExists": active and PLACE_FILE.exists(),
        "roots": REGISTRY["roots"],
        "extra": REGISTRY["extra"],
        "rojo": {
            "running": bool(servers) or bool(info),
            "ready": bool(mine) and bool(info),
            "pids": mine,
            "serving": info and info["projectName"],
            "serverVersion": info and info["serverVersion"],
            "url": f"localhost:{ROJO_PORT}",
        },
        "otherServing": other,
        "studio": {"running": bool(spids), "pids": spids},
        "tools": {"rojo": bool(ROJO), "vinegar": bool(VINEGAR), "selene": bool(SELENE), "stylua": bool(STYLUA)},
        "vinegarError": err,
        "hint": moderation_hint(err),
        "staleSession": stale,
        "autoPaused": active and bool(err) and not stale and SETTINGS["auto_studio"] and not spids,
        "activity": list(ACTIVITY),
        "settings": dict(SETTINGS),
    }


def do_action(name):
    fn = ACTIONS.get(name)
    if not fn:
        return {"ok": False, "error": f"unknown action {name!r}"}
    try:
        with LOCK:
            return fn()
    except Exception as e:
        note(f"{name} failed: {e}", ok=False)
        return {"ok": False, "error": str(e)}


def auto_start():
    time.sleep(0.3)
    if os.environ.get("RSL_NO_AUTO") == "1":
        return
    if PROJECT_DIR is None:
        note("No project selected. Pick one in the Project menu.", ok=False)
        return
    note(f"Starting Rojo server for {PROJECT_NAME}")
    r = start_rojo()
    if not r["ok"]:
        return
    if not SETTINGS["auto_studio"]:
        return
    if studio_pids():
        note("Studio is already running; use Open in Studio to load the place")
        return
    err = vinegar_error()
    if err and not stale_session(err):
        note("Skipped launching Studio: the last attempt failed. Fix it, then click Open in Studio.", ok=False)
        return
    open_studio()


def watchdog(server):
    started = time.time()
    while True:
        time.sleep(5)
        CHILDREN[:] = [p for p in CHILDREN if p.poll() is None]
        last = LAST_POLL[0]
        idle_for = (time.time() - last) if last else (time.time() - started)
        if idle_for > IDLE_EXIT_SECONDS:
            server.shutdown()
            return


def browser_cmd(url):
    chrome_flags = ["--app=" + url, "--window-size=800,900", f"--class={APP_CLASS}", f"--name={APP_NAME}"]
    for name, flags in (
        ("google-chrome", chrome_flags),
        ("chromium", chrome_flags),
        ("brave-browser", chrome_flags),
        ("microsoft-edge", chrome_flags),
        ("firefox", ["--new-window", url]),
        ("xdg-open", [url]),
    ):
        path = shutil.which(name) or (
            str(HOME / ".nix-profile/bin" / name) if os.access(HOME / ".nix-profile/bin" / name, os.X_OK) else None
        )
        if path:
            return [path, *flags]
    return None


def open_window(url):
    cmd = browser_cmd(url)
    if not cmd:
        return False
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def ping(url):
    try:
        with urllib.request.urlopen(url, timeout=1) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


INDEX = HERE / "index.html"
ICON = HERE / "icon.svg"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/ping":
            return self.send(200, "pong", "text/plain")
        LAST_POLL[0] = time.time()
        if path == "/":
            return self.send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        if path == "/icon.svg":
            return self.send(200, ICON.read_bytes(), "image/svg+xml")
        if path == "/api/status":
            return self.send(200, json.dumps(status()))
        if path.startswith("/api/logs/"):
            name = path.rsplit("/", 1)[1]
            if name not in LOGS:
                return self.send(200, json.dumps({"text": "", "next": 0}))
            params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            offset = int(params.get("offset", 0))
            text, nxt = read_log(name, offset)
            return self.send(200, json.dumps({"text": text, "next": nxt}))
        self.send(404, "not found", "text/plain")

    def do_POST(self):
        if self.path != "/api/action":
            return self.send(404, "not found", "text/plain")
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.send(400, json.dumps({"error": "bad json"}))
        with LOCK:
            if "auto_studio" in body:
                SETTINGS["auto_studio"] = bool(body["auto_studio"])
                save_settings()
                return self.send(200, json.dumps({"ok": True, "settings": SETTINGS}))
            if "select" in body:
                return self.send(200, json.dumps(set_active(body["select"])))
            if "add" in body:
                return self.send(200, json.dumps(registry_add(body["add"])))
            if "remove" in body:
                return self.send(200, json.dumps(registry_remove(body["remove"])))
            return self.send(200, json.dumps(do_action(body.get("action", ""))))


DESKTOP_TEMPLATE = """[Desktop Entry]
Type=Application
Name={app}
GenericName=Roblox Studio Launcher
Comment=Run Rojo sync and open your Roblox projects in Roblox Studio
Exec={python} {script}
Icon={icon}
Terminal=false
Categories=Development;Utility;
StartupWMClass={wmclass}
StartupNotify=false
"""


def install_desktop():
    data_home = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    target = data_home / "applications" / f"{APP_CLASS}.desktop"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        DESKTOP_TEMPLATE.format(
            app=APP_NAME,
            python=shutil.which("python3") or sys.executable,
            script=HERE / "launcher.py",
            icon=HERE / "icon.png",
            wmclass=APP_CLASS,
        )
    )
    print(f"Installed {target}")


def main():
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--project", help="select this project at startup")
    parser.add_argument("--install-desktop", action="store_true", help="write a launcher entry and exit")
    args = parser.parse_args()
    if args.install_desktop:
        install_desktop()
        return
    load_registry()
    with LOCK:
        resolve_active(args.project)
    url = f"http://127.0.0.1:{UI_PORT}"
    if ping(f"{url}/ping"):
        open_window(url)
        return
    server = ThreadingHTTPServer(("127.0.0.1", UI_PORT), Handler)
    server.daemon_threads = True
    threading.Thread(target=auto_start, daemon=True).start()
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    if os.environ.get("RSL_NO_WINDOW") != "1":
        if not open_window(url):
            print(f"No browser found. Open {url} manually.", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
