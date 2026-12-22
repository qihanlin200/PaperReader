# Build on 64-bit Windows using: py -m PyInstaller --noconfirm PaperReader-windows.spec
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
from runpy import run_path
from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct,
    VarFileInfo, VarStruct,
)

root = Path(SPECPATH)
tool_data = (copy_metadata("trafilatura") + collect_data_files("trafilatura")
             + collect_data_files("justext"))
assets = root / 'paperreader' / 'assets'
version = run_path(str(root / "paperreader" / "__init__.py"))["__version__"]
version_tuple = tuple(int(part) for part in version.split(".")) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version_tuple, prodvers=version_tuple,
                      mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "PaperReader"),
            StringStruct("FileVersion", version),
            StringStruct("ProductName", "PaperReader"),
            StringStruct("ProductVersion", version),
            StringStruct("OriginalFilename", "PaperReader.exe"),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

a = Analysis(
    [str(root / 'paperreader' / '__main__.py')],
    pathex=[str(root)],
    binaries=[],
    datas=tool_data + [
        (str(assets), 'paperreader/assets'),
        (str(root / 'paperreader' / 'themes'), 'paperreader/themes'),
        (str(root / 'paperreader' / 'research_agent' / 'bundled_skills'),
         'paperreader/research_agent/bundled_skills'),
        (str(root / 'paperreader' / 'research_agent' / 'domain_skills'),
         'paperreader/research_agent/domain_skills'),
    ],
    hiddenimports=collect_submodules('rapidfuzz') + ['keyring', 'keyring.backends.Windows', 'fitz', 'httpx', 'PySide6.QtWebEngineWidgets'],
    excludes=['PySide6.QtWebEngineQuick', 'tkinter'],
    hookspath=[],
    hooksconfig={'matplotlib': {'backends': ['Agg']}},
    runtime_hooks=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name='PaperReader',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, icon=str(assets / 'PaperReader.ico'), version=version_info,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='PaperReader')
