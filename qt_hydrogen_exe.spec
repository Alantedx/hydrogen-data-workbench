# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for HYDROGEN_EXE —— PySide6/Qt 版（tkinter → Qt 迁移）。

入口 qt_workbench.py；依赖 PySide6-Essentials（QtWidgets/Core/Gui，无需 Addons）。
excludes 沿用 tkinter 版瘦身清单（PIL/lxml/fsspec/可选大依赖），本工程业务代码
（parser/data_filter/excel_writer/origin_plotter/workspace）均不依赖被排除项。
"""

from pathlib import Path

block_cipher = None
science_files = [(str(f),str(f.parent)) for f in Path("hdw_science").rglob("*")
                 if f.is_file() and (f.suffix == ".py" or f.name in {
                 "phase_library.yaml", "xps_library.yaml", "CuKa12_start.instprm",
                 "TEMPLATE_sample.yaml"} or f.match("*_COD*.cif"))]

a = Analysis(
    ['qt_workbench.py'],
    pathex=[],
    binaries=[],
    datas=[('assets/hydrogen', 'assets/hydrogen'), *science_files],
    hooksconfig={'matplotlib': {'backends': ['QtAgg', 'Agg']}},
    hiddenimports=[
        'pythoncom',
        'win32com',
        'win32com.client',
        'win32com.client.dynamic',
        'win32com.client.gencache',
        'pywintypes',
        'pandas',
        'numpy',
        'openpyxl',
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        # Optional Excel image/XML accelerators. The application writes tabular
        # workbooks only; openpyxl has standard-library fallbacks for both.
        'GSASII', 'GSASIIscriptable', 'mgxrd',
        'lxml',
        'fsspec',
        'aiohttp',
        'google',
        'googleapiclient',
        'google_auth_oauthlib',
        'requests',
        'urllib3',
        'certifi',
        'charset_normalizer',
        'idna',
        'brotli',
        '_brotli',
        'cryptography',
        'cffi',
        '_cffi_backend',
        'pydantic',
        'pydantic_core',
        'annotated_types',
        'typing_inspection',
        'dotenv',
        'tqdm',
        'rich',
        'traitlets',
        'pygments',
        'pytest',
        'torch',
        'torchvision',
        'transformers',
        'tensorflow',
        'onnxruntime',
        'boto3',
        'botocore',
        'cv2',
        'av',
        'PIL.ImageQt',
        # tkinter 版入口不再参与 Qt 构建
        'tkinter',
        'main',
        'views',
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
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='HYDROGEN_EXE',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # --noconsole: no terminal window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/hydrogen/hydrogen.ico',
)
