# asset_library_tool.spec
# PyInstaller 빌드 명세 — Asset Library Tool
# 실행: pyinstaller asset_library_tool.spec

import runpy
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable,
    VarFileInfo, VarStruct, VSVersionInfo,
)

block_cipher = None

# exe 파일 속성의 버전 정보 (core/version.py 기준)
APP_VERSION = runpy.run_path(str(Path(SPECPATH) / 'core' / 'version.py'))['APP_VERSION']
_numbers = (tuple(int(n) for n in APP_VERSION.split('.')) + (0, 0, 0, 0))[:4]
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_numbers, prodvers=_numbers),
    kids=[
        StringFileInfo([StringTable('041204B0', [
            StringStruct('FileDescription', 'Asset Library Tool'),
            StringStruct('ProductName', 'Asset Library Tool'),
            StringStruct('FileVersion', APP_VERSION),
            StringStruct('ProductVersion', APP_VERSION),
        ])]),
        VarFileInfo([VarStruct('Translation', [0x0412, 1200])]),
    ],
)

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        # 번들 에셋 (sphere.obj, default.hdr)
        ('assets', 'assets'),
        # Blender 스크립트/씬 파일 — 외부 프로세스에 .py 파일 자체를 넘겨야 함
        ('Blender/Render_Sphere.blend',     'Blender'),
        ('Blender/render_sphere_script.py', 'Blender'),
        ('Blender/blend_thumb_script.py',   'Blender'),
        ('Blender/fbx_render_script.py',    'Blender'),
        ('Blender/fbx_thumb_script.py',     'Blender'),
        # Houdini 시작 스크립트 (외부 프로세스용)
        ('Houdini/hip_thumb_script.py',     'Houdini'),
        # SD Python API 내보내기 스크립트 (외부 프로세스용)
        ('sd_export_textures.py', '.'),
    ],
    hiddenimports=[
        # PySide6 플러그인
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
        'PySide6.QtSvg',
        'PySide6.QtOpenGL',
        # Win32
        'win32api',
        'win32con',
        'win32gui',
        'win32process',
        'pywintypes',
        # Pillow
        'PIL',
        'PIL.Image',
        'PIL.ImageGrab',
        'PIL.ImageFilter',
        # 기타
        'numpy',
        'psd_tools',
        'psd_tools.composite',
        'psd_tools.compression',
        'dotenv',
        'multiprocessing',
        'multiprocessing.spawn',
        'multiprocessing.forkserver',
        'ctypes',
        'ctypes.wintypes',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pytest',
        'pytest_mock',
        '_pytest',
        'tkinter',
        'unittest',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='AssetLibraryTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,       # 콘솔 창 없음
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=version_info,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='AssetLibraryTool',
)
