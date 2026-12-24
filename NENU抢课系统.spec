# -*- mode: python ; coding: utf-8 -*-
import os
import re
from pathlib import Path

import playwright

# Playwright 通过 inspect.getfile(playwright) 推导 driver 路径（内含 node 运行时），
# 没有官方 hook，需按相同相对路径手动打入，否则打包后内置浏览器无法启动。
_pw_driver = os.path.join(os.path.dirname(playwright.__file__), 'driver')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('LICENSE', '.'),
        ('app/templates', 'app/templates'),
        ('app/static', 'app/static'),
        (_pw_driver, 'playwright/driver'),
    ],
    hiddenimports=[
        'playwright',
        'playwright.sync_api',
        'playwright._impl._driver',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'playwright.async_api',
    ],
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
    name='NENU选课辅助v' + re.search(r'^version = "([^"]+)"', Path('pyproject.toml').read_text(encoding='utf8'), re.M)[1],
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=['node.exe'],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
