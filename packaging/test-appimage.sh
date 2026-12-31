#!/usr/bin/env bash
# Exercise the packaged launcher in a disposable Linux userspace on an isolated X server.
set -euo pipefail
cd "$(dirname "$0")/.."
image=${1:?Supply a Linux container image}
(cd dist && sha256sum -c SHA256SUMS)
chmod +x dist/Runix-x86_64.AppImage
docker pull "$image"
xvfb-run -a -s "-screen 0 1024x768x24 -nolisten tcp -ac" bash -eu -c '
    socket=/tmp/.X11-unix/X${DISPLAY#:}
    exec docker run --rm -i --network none --user "$(id -u):$(id -g)" \
        -e DISPLAY -e HOME=/tmp/runix-home \
        -v "$socket:$socket:ro" -v "$PWD/dist:/artifacts:ro" \
        -v /usr/share/fonts:/usr/share/fonts:ro -v /etc/fonts:/etc/fonts:ro \
        "$1" /bin/sh -eu
' bash "$image" <<'CONTAINER'
mkdir "$HOME"
cd "$HOME"
app=/artifacts/Runix-x86_64.AppImage
"$app" --appimage-extract-and-run --version
"$app" --appimage-extract-and-run --diagnostics > report.txt
cat report.txt
. /etc/os-release
grep -F "$PRETTY_NAME" report.txt
grep -F "Runix package • Info • AppImage" report.txt
grep -F "Display • Info • X11" report.txt
"$app" --appimage-extract-and-run --smoke-test
"$app" --appimage-extract-and-run --install-desktop
id=io.github.Cephalode.Runix
grep -Fx "Exec=\"$app\"" ".local/share/applications/$id.desktop"
test -s ".local/share/icons/hicolor/256x256/apps/$id.png"
CONTAINER
