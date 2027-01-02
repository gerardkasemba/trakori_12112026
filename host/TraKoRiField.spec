# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['zeroconf', 'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on', 'multipart', 'jinja2']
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
    upx=True,
    console=False,
    icon='trakori/static/trakori.ico',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='TraKoRiField',
)
