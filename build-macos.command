#!/bin/bash
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python -m pip check
export PYINSTALLER_CONFIG_DIR="$PWD/build/pyinstaller-cache"
export MPLCONFIGDIR="$PWD/build/matplotlib-cache"
.venv/bin/python -m PyInstaller --noconfirm LumiLeaf.spec
/usr/bin/codesign --verify --deep --strict dist/LumiLeaf.app
/usr/bin/ditto -c -k --sequesterRsrc --keepParent dist/LumiLeaf.app dist/LumiLeaf-macOS-arm64.zip
printf '\n构建完成：dist/LumiLeaf.app 和 dist/LumiLeaf-macOS-arm64.zip\n'
