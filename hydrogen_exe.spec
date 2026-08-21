# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for HYDROGEN_EXE."""

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[],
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
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Optional Excel image/XML accelerators. The application writes tabular
        # workbooks only; openpyxl has standard-library fallbacks for both.
        'PIL',
        'lxml',
        # These are pulled in through optional pandas I/O paths. HYDROGEN_EXE
        # only reads local TXT/XLSX files and never uses remote filesystems.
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
        # Unused validation, terminal, and TLS stacks pulled in transitively.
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
        'matplotlib',
        'scipy',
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
    icon=None,
)
