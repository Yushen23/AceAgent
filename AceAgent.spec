# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import copy_metadata
a=Analysis(
    ["main.py"],pathex=[],binaries=[],datas=copy_metadata("scipy")+copy_metadata("numpy"),
    hiddenimports=["matplotlib.backends.backend_qtagg","anyio._backends._asyncio"],
    hooksconfig={"matplotlib":{"backends":["QtAgg"]}},
    excludes=["tkinter","pytest","pytestqt","_pytest","IPython","PyQt6","PyQt5"],
    noarchive=False
)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name="AceAgent",console=False,upx=False)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,strip_binaries=False,upx=False,name="AceAgent")
