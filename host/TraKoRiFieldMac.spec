# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['zeroconf', 'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on', 'multipart', 'jinja2']
hiddenimports += collect_submodules('trakori')

a = Analysis(
    ['installer/field_launch.py'],
    pathex=['.'],
    binaries=[],
    datas=[('trakori/templates', 'trakori/templates'), ('trakori/static', 'trakori/static'), ('trakori/field_eula.txt', 'trakori')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    target_arch='arm64',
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
    icon=None,
    bundle_identifier='com.trakori.field',
    info_plist={
        'CFBundleName': 'TraKoRi Field',
        'CFBundleDisplayName': 'TraKoRi Field',
        'NSHighResolutionCapable': True,
        'LSMinimumSystemVersion': '12.0',
    },
)
