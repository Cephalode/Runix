#!/usr/bin/env bash
# Run from a source checkout on x86-64 Linux. Requires curl, tar, zstd and squashfs-tools.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(uname -m) == x86_64 ]]
mkdir -p build dist
download() {
    if ! echo "$2  build/$1" | sha256sum -c --status 2>/dev/null; then
        curl --fail --location --retry 3 --silent --show-error "$3" -o "build/$1"
    fi
    echo "$2  build/$1" | sha256sum -c -
}
base=https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-unknown-linux-gnu
download python.tar.gz ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7 "$base-install_only_stripped.tar.gz"
download full.tar.zst c7446c04b81330391f2c1da0a72bc83fef5ecb125f66e3de584d0955ce11143a "$base-pgo%2Blto-full.tar.zst"
download runtime-20251108 2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d \
    https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64
id=io.github.Cephalode.Runix
stage=$(mktemp -d build/stage.XXXXXX)
trap 'rm -rf "$stage"' EXIT
app=$stage/AppDir
mkdir -p "$app"
tar -xzf build/python.tar.gz --exclude='*/site-packages/*' --exclude='*/ensurepip/*' \
    --exclude='*/include/*' --exclude='*/__pycache__/*' -C "$app"
tar --zstd -xf build/full.tar.zst -C "$app" python/licenses
cp launcher.py runix.py checks.py icon.png runix.desktop "$app/"
cp LICENSE "$app/"
cp icon.png "$app/$id.png"
ln -s "$id.png" "$app/.DirIcon"
cp packaging/AppRun "$app/"
image=dist/Runix-x86_64.AppImage
mksquashfs "$app" "$stage/files.squashfs" -comp zstd -noappend -all-root -no-progress -quiet
cat build/runtime-20251108 "$stage/files.squashfs" > "$stage/Runix.AppImage"
chmod +x "$stage/Runix.AppImage"
"$stage/Runix.AppImage" --appimage-extract-and-run --version
mv "$stage/Runix.AppImage" "$image"
files=("$image")
if [[ ${1:-} == --flatpak ]]; then
    dir=$stage/flatpak
    mkdir -p "$dir/files/bin" "$dir/files/share/applications" "$dir/files/share/icons/hicolor/256x256/apps"
    mv "$app" "$dir/files/runix"
    printf '%s\n' '#!/bin/sh' 'exec /app/runix/AppRun "$@"' > "$dir/files/bin/runix"
    chmod +x "$dir/files/bin/runix"
    cp runix.desktop "$dir/files/share/applications/$id.desktop"
    cp icon.png "$dir/files/share/icons/hicolor/256x256/apps/$id.png"
    printf '[Application]\nname=%s\nruntime=org.freedesktop.Platform/x86_64/25.08\nsdk=org.freedesktop.Sdk/x86_64/25.08\n' "$id" > "$dir/metadata"
    flatpak build-finish --command=runix --share=ipc --socket=x11 --filesystem=home:ro '--filesystem=~/Runix/Places:create' \
        --share=network --talk-name=org.freedesktop.Flatpak "$dir"
    flatpak build-export "$stage/repo" "$dir" stable
    bundle=dist/Runix-x86_64.flatpak
    flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo \
        "$stage/repo" "$stage/app.flatpak" "$id" stable
    mv "$stage/app.flatpak" "$bundle"
    files+=("$bundle")
fi
(cd dist && sha256sum "${files[@]#dist/}" > SHA256SUMS)
