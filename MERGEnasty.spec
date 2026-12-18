# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['src/run_mergenasty.py'],
    pathex=['src'],
    binaries=[],
    datas=[('assets', 'assets'), ('schemas', 'schemas'), ('src/mergenasty/esp/fo4_formid_schema.json', 'mergenasty/esp'), ('src/mergenasty/esp/fo4_ctda_functions.json', 'mergenasty/esp'), ('src/mergenasty/esp/fo4_xedit_layouts.json', 'mergenasty/esp')],
    hiddenimports=[],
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
    a.binaries,
    a.datas,
    [],
    name='MERGEnasty',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/mergenasty.ico'],
    version='tools/version_info.txt',
    manifest='app.manifest',
    uac_admin=False,
)
