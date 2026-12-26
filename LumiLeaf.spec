# Build on macOS using: python -m PyInstaller --noconfirm LumiLeaf.spec
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
from runpy import run_path
root = Path(SPECPATH)
tool_data = (copy_metadata("trafilatura") + collect_data_files("trafilatura")
             + collect_data_files("justext"))
version = run_path(str(root / "lumileaf" / "__init__.py"))["__version__"]
a = Analysis([str(root / 'lumileaf' / '__main__.py')], pathex=[str(root)],
    binaries=[], datas=tool_data + [(str(root/'lumileaf'/'assets'), 'lumileaf/assets'),
                        (str(root/'lumileaf'/'themes'), 'lumileaf/themes'),
                        (str(root/'lumileaf'/'research_agent'/'bundled_skills'),
                         'lumileaf/research_agent/bundled_skills'),
                        (str(root/'lumileaf'/'research_agent'/'domain_skills'),
                         'lumileaf/research_agent/domain_skills')],
    hiddenimports=collect_submodules('rapidfuzz') + ['keyring', 'keyring.backends.macOS', 'fitz', 'httpx', 'PySide6.QtWebEngineWidgets'],
    excludes=['PySide6.QtWebEngineQuick', 'tkinter'],
    hookspath=[], hooksconfig={'matplotlib': {'backends': ['Agg']}}, runtime_hooks=[], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='LumiLeaf', debug=False,
    bootloader_ignore_signals=False, strip=False, upx=False, console=False,
    target_arch='arm64', codesign_identity=None, entitlements_file=None)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='LumiLeaf')
app = BUNDLE(coll, name='LumiLeaf.app', icon=str(root/'lumileaf/assets/LumiLeaf.icns'),
    bundle_identifier='com.lumileaf.desktop', info_plist={
        'CFBundleDisplayName':'LumiLeaf', 'CFBundleShortVersionString':version,
        'CFBundleVersion':version, 'NSHighResolutionCapable':True,
        'LSMinimumSystemVersion':'13.0', 'NSPrincipalClass':'NSApplication'})
