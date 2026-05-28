#!/usr/bin/env bash
# Build the macOS .app bundle and wrap it in a .dmg for distribution.
#
# Prereq: `uv sync --extra packaging` (the `packaging` extra pulls in
# PyInstaller; `uv sync` alone — or even `uv sync --extra dev` — skips it).
#
# Optional env vars:
#   IMG2PXL_UNIVERSAL=1   Build a universal2 (arm64 + x86_64) binary.
#                         Requires the local Python interpreter to itself
#                         be a universal2 build (python.org installer, or
#                         a Homebrew formula installed with the
#                         --universal-binary flag). uv's own managed
#                         Pythons are arch-specific, so this will fail
#                         with a stock `uv python install`.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

# ---- Sanity check: PyInstaller must be importable inside the uv env ----
if ! uv run python -c "import PyInstaller" >/dev/null 2>&1; then
    cat >&2 <<'EOF'
error: PyInstaller is not installed in the uv environment.

Run this first, then re-invoke the build script:

    uv sync --extra packaging

(`uv sync` and `uv sync --extra dev` both skip the `packaging` extra
by design — see the project memory note about uv extras.)
EOF
    exit 1
fi

# ---- Read version from the package's single source of truth ----
VERSION="$(uv run python -c 'from img2pxl import __version__; print(__version__)')"
echo "==> Building img2pxl ${VERSION} for macOS"

# ---- Clean previous .app output (keep prior .dmg files around) ----
rm -rf build/ dist/img2pxl.app dist/img2pxl

# ---- Optional universal2 flag ----
PYI_EXTRA=()
if [[ "${IMG2PXL_UNIVERSAL:-0}" == "1" ]]; then
    echo "==> Universal2 build requested (arm64 + x86_64)"
    PYI_EXTRA+=(--target-arch universal2)
fi

# ---- Freeze ----
# The `${arr[@]+"${arr[@]}"}` dance expands to the array's elements when set
# and to nothing when empty. Necessary because Apple ships bash 3.2, which
# under `set -u` treats `"${arr[@]}"` on an empty array as unbound. Do not
# "simplify" this back to a plain `"${PYI_EXTRA[@]}"` — it breaks on stock
# macOS bash.
uv run pyinstaller --noconfirm ${PYI_EXTRA[@]+"${PYI_EXTRA[@]}"} packaging/img2pxl.spec

if [[ ! -d dist/img2pxl.app ]]; then
    echo "error: PyInstaller did not produce dist/img2pxl.app" >&2
    exit 1
fi

# ---- Wrap in a .dmg ----
DMG_PATH="dist/img2pxl-${VERSION}.dmg"
rm -f "$DMG_PATH"

if command -v create-dmg >/dev/null 2>&1; then
    echo "==> Building DMG with create-dmg"
    # create-dmg returns non-zero on success in some versions; ignore.
    create-dmg \
        --volname "img2pxl" \
        --window-size 540 360 \
        --icon "img2pxl.app" 140 180 \
        --app-drop-link 400 180 \
        --hdiutil-quiet \
        "$DMG_PATH" \
        "dist/img2pxl.app" || true
else
    echo "==> create-dmg not found; falling back to hdiutil"
    echo "    (install with: brew install create-dmg, for a nicer layout)"
    hdiutil create \
        -volname "img2pxl" \
        -srcfolder "dist/img2pxl.app" \
        -ov -format UDZO \
        "$DMG_PATH"
fi

cat <<EOF

==> Done.
    App:  dist/img2pxl.app
    DMG:  $DMG_PATH

Notes for unsigned distribution
-------------------------------
* First launch after download will be slow (10-30s) because Gatekeeper
  scans the entire unsigned bundle.
* If you redistribute the DMG, recipients can clear the quarantine flag
  with:

      xattr -d com.apple.quarantine $DMG_PATH

  or, after extracting:

      xattr -dr com.apple.quarantine /Applications/img2pxl.app

* For a signed + notarized build, see ARCHITECTURE.md § Packaging
  follow-ups.
EOF
