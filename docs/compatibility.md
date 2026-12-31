# Runix desktop compatibility checks

Use the 0.3.0 development build for this procedure. The 0.2.0 preview predates **Studio test**.

## What automation covers

GitHub Actions tests the same AppImage on Ubuntu 24.04, Fedora 44 and Arch Linux base containers. Each run uses an empty home directory, a non-root user, host fonts and a virtual X11 display. It verifies checksums, runs diagnostics, opens the launcher and checks the application shortcut and icon. The containers have no network access during these checks. They use AppImage extraction, so FUSE mounting still needs a desktop check.

The Rojo test uses the real CLI and a local WebSocket client. It checks that the initial blue block has the same identity when it changes to green and back. Studio, authentication, driver rendering, Wine and the Studio plugin need separate desktop tests.

## Test a desktop

Aim to cover Ubuntu, Fedora, Arch and NixOS, including NVIDIA, AMD and Intel graphics and both X11 and Wayland with XWayland. Record one report per setup. For a fresh installation, use a new desktop user or a test machine. Keep your existing profiles and projects intact.

1. Follow [Get started](../README.md#get-started) with the build being tested. On NixOS, try the [Nix package](../README.md#nix). Record whether the launcher opened directly, required extraction or failed to start. Check the application menu shortcut where available.
2. Finish Vinegar setup on the **Studio** tab. Record any extra installation steps. Open **Diagnostics**, choose **Refresh**, and check the distribution, GPU and display. If the launcher cannot open, run it with `--diagnostics` in a terminal.
3. Open **Studio test → Launch Studio**. Complete sign-in in Studio or the browser and verify you return to the editor. Leave sign-in untested if the session was already signed in.
4. Create a blank place. Insert a part, orbit and zoom the camera, then move the part. Check for a black viewport, flickering, missing objects or a crash.
5. Save the place to a new local file in a folder you control. Close the place, reopen that file and confirm the part is where you left it.
6. For the optional [Rojo test](#test-rojo-sync), use only the disposable sample.
7. In **Studio test**, mark each observation **Passed**, **Failed** or **Untested**. **Copy report** includes only the observations you marked passed or failed. These are labeled as tester reports. Review and redact the text before submitting a [public compatibility report](https://github.com/Cephalode/Runix/issues/new?template=compatibility.yml). Include any workarounds. Never share login links, credentials or private project files.

## Test Rojo sync

Install the [Rojo CLI and matching Studio plugin](https://rojo.space/docs/v7/getting-started/installation/). Save your work, disconnect any plugin sessions and close other places. Stop your existing Rojo server in the tool that started it if it uses port 34872.

When the CLI points to the Rokit shim, the sample uses the newest stable Rojo 7 binary already installed by Rokit. The sample has no project manifest. Your own projects continue to use their configured CLI.

1. In **Diagnostics → Studio test**, choose **Open sample**. Runix builds a temporary place and starts a local server.
2. In **Runix Test** only, connect the plugin to `127.0.0.1:34872`. In Explorer, select **Workspace → RunixBlock** and press **F** to focus the camera. Check that you see a blue block.
3. In Runix, choose **Turn green**. Verify that the same block turns green in Studio without reopening the place. Choose **Turn blue** and verify the reverse change.
4. Disconnect the plugin, close the sample without saving and choose **Stop test**. Stopping the test or quitting Runix removes the sample and stops its server. Keep any files you want to save outside the temporary folder.

## Reproduce the container checks

After [building the AppImage](../README.md#development-and-releases), use an x86-64 Linux host with Docker, Xvfb, xauth, fontconfig and desktop fonts installed.

```sh
packaging/test-appimage.sh ubuntu:24.04
packaging/test-appimage.sh fedora:44
packaging/test-appimage.sh archlinux:base
```
