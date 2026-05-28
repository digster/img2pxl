# Packaging

Build standalone img2pxl bundles with PyInstaller. One cross-platform
[`img2pxl.spec`](img2pxl.spec) drives all three targets; the per-platform
scripts in this directory just wrap PyInstaller with the format-specific
post-processing (DMG / ZIP / AppImage).

## Order of operations

```bash
# 1. Install the build-only dependencies. `uv sync` alone — and even
#    `uv sync --extra dev` — does NOT pull these in.
uv sync --extra packaging

# 2. Run the script for your platform.
./packaging/build_macos.sh        # macOS  →  dist/img2pxl.app  +  dist/img2pxl-<version>.dmg
./packaging/build_linux.sh        # Linux  →  dist/img2pxl-<version>-x86_64.AppImage
packaging\build_windows.ps1       # Windows → dist\img2pxl\ + dist\img2pxl-<version>-windows.zip
```

Each script reads the version straight from `img2pxl.__version__`
([src/img2pxl/\_\_init\_\_.py](../src/img2pxl/__init__.py)), so bumping
that constant (and the matching one in [pyproject.toml](../pyproject.toml))
propagates through every artifact name.

## Adding an app icon

Drop the file at the expected name and the spec picks it up automatically
— no spec edits needed:

| Platform | Path                            |
| -------- | ------------------------------- |
| macOS    | `packaging/icons/img2pxl.icns`  |
| Windows  | `packaging/icons/img2pxl.ico`   |
| Linux    | `packaging/icons/img2pxl.png`   |

Recommended source size: 1024×1024 PNG → convert to `.icns` with
`iconutil` and to `.ico` with ImageMagick.

## Optional environment variables

| Variable                   | Effect                                                      |
| -------------------------- | ----------------------------------------------------------- |
| `IMG2PXL_UNIVERSAL=1`      | macOS: build a universal2 (arm64 + x86_64) bundle.          |
| `IMG2PXL_SKIP_ZIP=1`       | Windows: skip the `dist\img2pxl-*-windows.zip` step.        |

## Where deeper rationale lives

- [ARCHITECTURE.md § Packaging](../ARCHITECTURE.md) — why one cross-platform
  spec, the scipy hidden-imports list, the Qt module exclude list and the
  rule for editing it, and the one-folder vs one-file decision.
- [README.md § Build a standalone app](../README.md) — the user-facing
  quick start.
