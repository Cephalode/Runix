# Runix

A desktop launcher for **Roblox Studio on x86-64 Linux**. Open Studio directly through [Vinegar](https://vinegarhq.org/), or use the optional Projects tab to work with Rojo.

![Runix showing the Launch Studio button and setup options](docs/studio.png)

**Preview release.** This independent community project is unaffiliated with Roblox, VinegarHQ and Rojo. [Roblox lists Windows and macOS as supported Studio platforms](https://create.roblox.com/docs/studio/setup). Linux compatibility depends on Vinegar, Wine, your graphics drivers and the current Studio release. This launcher is for Studio development. It does not run Roblox Player.

## Get started

Use an x86-64 Linux desktop with X11 or XWayland, working graphics drivers and internet access. Check [Vinegar’s system requirements](https://vinegarhq.org/Vinegar/Installation.html) before downloading. Have a Roblox account ready for sign-in.

1. Download **Runix-x86_64.AppImage** from [GitHub Releases](https://github.com/Cephalode/Runix/releases). Save it somewhere permanent, such as an Applications folder.
2. In file properties, enable **Allow executing file as program**. Open the AppImage. Python and the desktop interface are included.
3. If Vinegar is already installed, select **Launch Studio**. Otherwise choose **Install Vinegar** to install it and its runtimes from Flathub for your user. This can add the Flathub remote and download several gigabytes. If the launcher shows **Get Flatpak**, follow the [setup guide for your distribution](https://flatpak.org/setup/), then choose **Check again**.
4. Finish any welcome steps in Vinegar. Vinegar downloads Studio separately. Sign in through Studio or the browser it opens. You can now create a place or open an existing one.
5. Optionally choose **Add shortcut** to put Runix in the application menu. Keep the AppImage at the same path. If you move it, add the shortcut again.

The launcher never asks for a Roblox password or edits your saved login. Studio and Vinegar are distributed separately. A browser may be required for sign-in.

If your file manager cannot run the AppImage, use a terminal in the download folder.

```sh
chmod +x Runix-x86_64.AppImage
./Runix-x86_64.AppImage
```

If FUSE is unavailable, run `./Runix-x86_64.AppImage --appimage-extract-and-run`. On NixOS, prefer the Nix build below.

## Setup and recovery

**Activity → Setup** shows the current setup stage, elapsed time and live Flatpak output. The moving bar indicates activity. Flatpak can spend several minutes on one runtime. **Cancel setup** stops the installer and keeps completed components. After cancellation or failure, review the message, then choose **Retry setup**. Runix checks for an existing Vinegar installation before downloading anything again. Vinegar handles the subsequent Studio download in its own window.

## Diagnostics and updates

Open **Diagnostics** for local checks of your display, available storage, GPU drivers, OpenGL, Vulkan, Vinegar, Flatpak and optional developer tools. **Refresh** reruns the checks. **Copy report** copies these results without activity logs. Review your system details before sharing them. The same automatic checks work from a terminal without opening the window.

```sh
./Runix-x86_64.AppImage --diagnostics
```

The graphics checks use the host's `glxinfo -B` and `vulkaninfo --summary`. **Unknown** means Runix could not confirm support. Install Mesa utilities and Vulkan tools for your distribution and retry from a graphical session. A software renderer or an OpenGL version below [Vinegar’s 4.4 minimum](https://vinegarhq.org/Vinegar/Installation.html) deserves a driver check. These probes cannot guarantee Studio will run.

**Check for updates** contacts GitHub only when you click it. It checks published releases including previews and sends no diagnostic report. **Releases** opens the download page in your browser. Runix never downloads or applies its own updates automatically. To upgrade the AppImage, close Runix, replace the old file at the same path and allow execution again.

### Test Studio on your desktop (0.3.0 development builds)

The development build reports the host distribution, package type and desktop registrations for browser and Studio sign-in links. These checks use `xdg-mime` without opening a link or accessing your account. A registered handler alone cannot verify sign-in.

Choose **Diagnostics → Studio test** to check sign-in, graphics, saving and reopening a local file. With Rojo installed, you can also test live changes on a temporary place. **Copy report** includes the results you mark as passed or failed. Runix keeps your observations in memory until you quit. See the [desktop test guide](docs/compatibility.md) for the procedure and coverage.

## Other packages

### Flatpak preview

Download **Runix-x86_64.flatpak** from [GitHub Releases](https://github.com/Cephalode/Runix/releases) and open it in a compatible software center, or run the following commands.

```sh
flatpak install --user --bundle ./Runix-x86_64.flatpak
flatpak run io.github.Cephalode.Runix
```

This is a standalone bundle. Install a new bundle to update. The Flatpak edition uses the Vinegar Flatpak. For native Vinegar use the AppImage, Nix or source build.

### Flatpak permissions

- The home directory is mounted **read-only** for project discovery and local developer tools. The bundle can write its private application data and `~/Runix/Places` for generated places. Tools that need to write into a source folder may require the AppImage or Nix build.
- X11 and IPC support the desktop window. Network access supports the local Rojo server and manual GitHub update checks.
- The Flatpak session helper uses `org.freedesktop.Flatpak` and `flatpak-spawn --host` to manage Vinegar, run host graphics queries and open browser links. **This permission can run commands outside the sandbox.** The read-only home mount limits direct writes inside the sandbox, while host commands retain your account’s access. Install only a bundle you trust.

### Nix

In the source directory with nixpkgs available, run the following commands.

```sh
nix-build
./result/bin/runix
```

The default package includes Vinegar as a dependency. Use `nix-build --arg withVinegar false` to use an existing installation instead. You can also use `pkgs.callPackage ./default.nix { }` in your Nix configuration.

## Optional Rojo workflow

1. Install the [Rojo CLI and matching Studio plugin](https://rojo.space/docs/v7/getting-started/installation/). Put the CLI on PATH or in `~/.local/bin`. The launcher also checks Rokit and Nix profile executables. The Flatpak edition needs a CLI it can run inside the sandbox, such as a standalone Linux binary in `~/.local/bin`.
2. Choose **Projects → Add folder**. Select a trusted project containing a valid `default.project.json` or a parent folder. Discovery searches up to three levels.
3. Choose **Open with Rojo**, then **Connect** in the Studio plugin. The launcher builds a temporary copy and serves the project on `127.0.0.1:34872`. Save your Studio edits separately using **Save As**. The next build replaces the generated copy.
4. Use **Stop** before changing projects. Closing the launcher stops its own server and leaves Studio open. If another server owns the port, stop that server in the tool that started it.

**Build** works without Vinegar. **Lint** checks the project's `src` folder with Selene and StyLua. Automatic project launch is opt-in. It runs when returning to the Projects tab on startup with the saved project available. Switching projects clears that preference.

## Troubleshooting and local data

- **Studio fails to open** — See **Activity → Studio**, open Vinegar settings, and check [Vinegar troubleshooting](https://vinegarhq.org/Vinegar/Troubleshooting.html). A first launch can open the Vinegar welcome screen. Finish setup there before retrying.
- **Flatpak installation failed** — Check **Activity → Setup**, confirm Flathub and the Flatpak session service are configured, or install Vinegar separately.
- **Local files missing in Studio** — Vinegar's Flatpak has restricted filesystem access. The launcher requests access to the generated place directory for that launch. Close existing Vinegar windows before opening a different project if access has not refreshed.
- **Settings and logs** — Native builds use `~/.config/runix` and `~/.cache/runix`, respecting XDG overrides. The Flatpak stores these under `~/.var/app/io.github.Cephalode.Runix/`. Generated places live under the cache in native builds and `~/Runix/Places` in the Flatpak. The launcher imports an existing Rojo Studio Launcher folder list on first use. Review logs for personal information before sharing.
- **Uninstall** — Remove the AppImage, its optional `io.github.Cephalode.Runix.desktop` entry and corresponding icon from your user data directory, or run `flatpak uninstall --user io.github.Cephalode.Runix` for the bundle. Vinegar, Studio and local projects stay installed.

## Development and releases

Run from source with Python 3.10+ and Tk. No pip packages are required.

```sh
python3 launcher.py
python3 launcher.py --project ~/Projects/my-game
python3 -m unittest -v
TEST_WINDOW=1 xvfb-run -a python3 -m unittest -v test_window
TEST_ROJO=/absolute/path/to/rojo python3 -m unittest -v test_runix
```

To exercise live sync, install the test-only Python packages `msgpack` and `websocket-client`, then set `TEST_ROJO_SYNC=1` alongside `TEST_ROJO` using Rojo 7.7.1. The test builds a sample, reads the initial block color and checks two color changes over the local Rojo WebSocket. It substitutes a harmless executable for Vinegar.

Build on x86-64 Linux with Bash, curl, GNU tar, zstd, squashfs-tools and Flatpak. The build verifies pinned SHA-256 hashes for [Python Build Standalone](https://github.com/astral-sh/python-build-standalone) and the [AppImage runtime](https://github.com/AppImage/type2-runtime). Bundled Python dependency notices are in `python/licenses` inside the packages.

```sh
packaging/build.sh --flatpak
(cd dist && sha256sum -c SHA256SUMS)
```

Omit `--flatpak` to build only the AppImage. GitHub Actions tests the code, builds both packages and checks the AppImage in Ubuntu, Fedora and Arch containers on pushes to main and pull requests. For releases, set the numeric version in both `runix.py` and `default.nix`. Pushing a matching annotated version tag, such as `v0.2.0`, publishes a GitHub prerelease after these checks pass. The release includes both packages, checksums and the tag annotation as release notes.

Before promoting a stable release, verify first-time sign-in, place opening, graphics and plugin sync on multiple Linux distributions with real desktop sessions.

## License

Runix is available under the [MIT License](LICENSE). Bundled dependencies retain their own licenses. Vinegar and Roblox Studio are installed separately and are covered by their own terms.
