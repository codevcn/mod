# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir spec cho Mod CLI (build song song mod.exe + modw.exe dung chung _internal)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

REPO_ROOT = Path(SPECPATH).resolve().parent
SRC_DIR = REPO_ROOT / "src"
DATA_DIR = REPO_ROOT / "data"
ICON_PATH = REPO_ROOT / "packaging" / "assets" / "modcli.ico"
EXE_ICON = str(ICON_PATH) if ICON_PATH.is_file() else None

datas = []

# 1. Noi dung tinh va catalog lệnh (Read-Only -> _internal/src/contents)
for item in sorted((SRC_DIR / "contents").iterdir()):
    if item.is_file():
        datas.append((str(item), "src/contents"))

# 2. Tài liệu tham chiếu raw_file trong app_features.yml (tự động phát hiện khi thêm/sửa/xóa)
_seen_datas = set()
_app_features_yml = SRC_DIR / "contents" / "app_features.yml"
_found_raw_files = False
if _app_features_yml.is_file():
    try:
        import yaml

        _catalog = yaml.safe_load(_app_features_yml.read_text(encoding="utf-8", errors="replace")) or {}
        for _t in _catalog.get("mod_tool", {}).get("types", []) or []:
            if not isinstance(_t, dict):
                continue
            for _a in _t.get("actions", []) or []:
                if not isinstance(_a, dict):
                    continue
                _raw_rel = str(_a.get("raw_file") or "").strip()
                if not _raw_rel:
                    continue
                _candidate = (SRC_DIR / _raw_rel).resolve()
                if _candidate.is_file():
                    _found_raw_files = True
                    _rel_parent = _candidate.parent.relative_to(SRC_DIR.resolve())
                    _dest_dir = "src" if str(_rel_parent) == "." else f"src/{_rel_parent.as_posix()}"
                    _entry = (str(_candidate), _dest_dir)
                    if _entry not in _seen_datas:
                        _seen_datas.add(_entry)
                        datas.append(_entry)
    except Exception:
        _found_raw_files = False

if not _found_raw_files:
    gist_readme = SRC_DIR / "features" / "gist" / "README.md"
    if gist_readme.is_file():
        datas.append((str(gist_readme), "src/features/gist"))

# 3. Tài liệu & launcher đi kèm feature cụ thể
auth_guide = SRC_DIR / "features" / "sync_to_gdrive" / "AUTH_GUIDE.txt"
if auth_guide.is_file():
    datas.append((str(auth_guide), "features/sync_to_gdrive"))

for bat_file in sorted((SRC_DIR / "features" / "lock_keyboard" / "launchers").glob("*.bat")):
    datas.append((str(bat_file), "features/lock_keyboard/launchers"))

# 4. Âm thanh Toast notification
toast_mp3 = DATA_DIR / "media" / "audio" / "burnttoast-notification-sound.mp3"
if toast_mp3.is_file():
    datas.append((str(toast_mp3), "data/media/audio"))

# 5. Chứng chỉ SSL cho requests/gdown
datas += collect_data_files("certifi")

hiddenimports = sorted(
    set(
        collect_submodules("configs")
        + collect_submodules("utils")
        + collect_submodules("features")
        + collect_submodules("rich._unicode_data")
        + [
            "yaml",
            "dotenv",
            "colorama",
            "requests",
            "rich",
            "qrcode",
            "qrcode.image.pil",
            "PIL",
            "PIL.Image",
            "PIL.ImageDraw",
            "gdown",
            "bs4",
            "soupsieve",
            "tqdm",
            "filelock",
            "msvcrt",
            "ctypes.wintypes",
        ]
    )
)

a = Analysis(
    [str(SRC_DIR / "main.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "_tkinter",
        "numpy",
        "scipy",
        "pandas",
        "matplotlib",
        "PySide6",
        "shiboken6",
        "PyQt5",
        "PyQt6",
        "wx",
        "gi",
        "sqlalchemy",
        "pytest",
        "py",
        "IPython",
        "jupyter",
        "notebook",
        "ipywidgets",
        "openpyxl",
        "lxml",
        "opentelemetry",
        "anyio",
        "setuptools",
        "pkg_resources",
        "distutils",
        "win32com",
        "pythoncom",
        "pywintypes",
        "psutil",
        "bcrypt",
        "cryptography",
        "torch",
        "cv2",
        "tensorflow",
        "playwright",
        "selenium",
        "pydantic",
        "fastapi",
        "starlette",
        "uvicorn",
        "jinja2",
        "markdown",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="mod",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=EXE_ICON,
)

exe_worker = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="modw",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=EXE_ICON,
)

coll = COLLECT(
    exe_cli,
    exe_worker,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ModCLI",
)
