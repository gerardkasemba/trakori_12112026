# -*- mode: python ; coding: utf-8 -*-
import os
import platform
from PyInstaller.utils.hooks import collect_submodules

_MAC_ARCH = os.environ.get("TRAKORI_MAC_ARCH") or ("arm64" if platform.machine() == "arm64" else "x86_64")
_MAC_ICON = os.environ.get("TRAKORI_MAC_ICON") or "trakori/static/trakori.icns"

hiddenimports = ['zeroconf', 'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on', 'multipart', 'jinja2', 'tkinter']
hiddenimports += collect_submodules('trakori')
excludes = ['trakori.copierbook', 'trakori.copiersmtp', 'trakori.copiersync', 'trakori.brandsvc', 'trakori.fieldjobs']

a = Analysis(
    ['installer/field_launch.py'],
    pathex=['.'],
    binaries=[],
    datas=[('trakori/templates', 'trakori/templates'), ('trakori/static', 'trakori/static'), ('trakori/field_eula.txt', 'trakori')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TraKoRiField',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=True,
    target_arch=_MAC_ARCH,
    codesign_identity=None,
    entitlements_file='installer/macos-entitlements.plist',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='TraKoRiField',
)
app = BUNDLE(
    coll,
    name='TraKoRi Field.app',
    icon=_MAC_ICON,
    bundle_identifier='com.trakori.field',
    info_plist={
        'CFBundleName': 'TraKoRi Field',
        'CFBundleDisplayName': 'TraKoRi Field',
        'NSHighResolutionCapable': True,
        'LSMinimumSystemVersion': '12.0',
    },
)
