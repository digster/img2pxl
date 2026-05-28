#!/usr/bin/env bash
# Build a self-contained AppImage for img2pxl.
#
# Prereq (build-time): `uv sync --extra packaging` for PyInstaller.
#
# Prereq (runtime, on the *user's* machine) — Qt's xcb platform plugin
# needs these system libs present. Modern desktop distros ship them by
# default, but headless / minimal installs may not:
#
#   libxcb-cursor0  libegl1  libgl1  libxkbcommon-x11-0  libdbus-1-3
#   libfontconfig1  libxcb-icccm4  libxcb-image0  libxcb-keysyms1
#   libxcb-randr0  libxcb-render-util0  libxcb-shape0  libxcb-sync1
#   libxcb-xfixes0  libxcb-xinerama0  libxcb-xkb1
#
# If the AppImage fails with "could not load the Qt platform plugin xcb",
# the user is missing one of the above.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TOOLS_DIR="$SCRIPT_DIR/.tools"
cd "$REPO_ROOT"

# ---- Sanity check: PyInstaller must be importable inside the uv env ----
if ! uv run python -c "import PyInstaller" >/dev/null 2>&1; then
    cat >&2 <<'EOF'
error: PyInstaller is not installed in the uv environment.

Run this first, then re-invoke the build script:

    uv sync --extra packaging
EOF
    exit 1
fi

# ---- Read version from the package's single source of truth ----
VERSION="$(uv run python -c 'from img2pxl import __version__; print(__version__)')"
echo "==> Building img2pxl ${VERSION} for Linux"

# ---- Clean previous output ----
rm -rf build/ dist/img2pxl dist/img2pxl.AppDir

# ---- Freeze ----
uv run pyinstaller --noconfirm packaging/img2pxl.spec

if [[ ! -x dist/img2pxl/img2pxl ]]; then
    echo "error: PyInstaller did not produce dist/img2pxl/img2pxl" >&2
    exit 1
fi

# ---- Assemble the AppDir ----
APPDIR="dist/img2pxl.AppDir"
mkdir -p "$APPDIR/usr/bin"
cp -a dist/img2pxl/. "$APPDIR/usr/bin/"

# AppRun: invoked by the AppImage runtime on launch.
cat > "$APPDIR/AppRun" <<'APPRUN_EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/img2pxl" "$@"
APPRUN_EOF
chmod +x "$APPDIR/AppRun"

# Desktop entry. appimagetool requires this at the AppDir root.
cat > "$APPDIR/img2pxl.desktop" <<'DESKTOP_EOF'
[Desktop Entry]
Type=Application
Name=img2pxl
GenericName=Pixel Art Converter
Comment=Convert images into pixel art
Exec=img2pxl
Icon=img2pxl
Categories=Graphics;2DGraphics;RasterGraphics;
Terminal=false
DESKTOP_EOF

# Icon — optional. If packaging/icons/img2pxl.png exists, use it; otherwise
# emit a minimal 1×1 PNG placeholder (appimagetool requires *some* icon).
ICON_SRC="$SCRIPT_DIR/icons/img2pxl.png"
ICON_DEST="$APPDIR/img2pxl.png"
if [[ -f "$ICON_SRC" ]]; then
    cp "$ICON_SRC" "$ICON_DEST"
else
    echo "==> No packaging/icons/img2pxl.png found; emitting placeholder"
    # 1×1 transparent PNG (base64-encoded). Drop a real icon at the path
    # above to override.
    base64 -d > "$ICON_DEST" <<'PNG_EOF'
iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=
PNG_EOF
fi

# ---- Fetch appimagetool if it's not already available ----
APPIMAGETOOL="$(command -v appimagetool || true)"
if [[ -z "$APPIMAGETOOL" ]]; then
    mkdir -p "$TOOLS_DIR"
    APPIMAGETOOL="$TOOLS_DIR/appimagetool-x86_64.AppImage"
    if [[ ! -x "$APPIMAGETOOL" ]]; then
        echo "==> Downloading appimagetool from AppImageKit/continuous"
        # Pinned to the continuous release — same channel the official
        # AppImage docs recommend. URL:
        #   https://github.com/AppImage/AppImageKit/releases/tag/continuous
        curl -L --fail \
            -o "$APPIMAGETOOL" \
            "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage"
        chmod +x "$APPIMAGETOOL"
    fi
fi

# ---- Build the AppImage ----
APPIMAGE_PATH="dist/img2pxl-${VERSION}-x86_64.AppImage"
rm -f "$APPIMAGE_PATH"

# ARCH must be exported for appimagetool to embed it correctly.
ARCH="${ARCH:-x86_64}" "$APPIMAGETOOL" "$APPDIR" "$APPIMAGE_PATH"

cat <<EOF

==> Done.
    AppDir:   $APPDIR
    AppImage: $APPIMAGE_PATH

Run with:
    chmod +x $APPIMAGE_PATH
    ./$APPIMAGE_PATH

If launch fails with "could not load the Qt platform plugin xcb", the
target machine is missing one of the xcb / xkbcommon / dbus / fontconfig
system libs. See the comment at the top of this script for the full
package list.
EOF
