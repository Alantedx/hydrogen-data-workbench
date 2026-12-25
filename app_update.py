"""Stable releases for the Windows one-file application."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import URLError
from io import BytesIO
import tempfile
from urllib.request import Request, urlopen

VERSION = "1.1.2"
REPO = "Alantedx/hydrogen-data-workbench"
RELEASES = f"https://github.com/{REPO}/releases"
EXE = "HYDROGEN_EXE.exe"


@dataclass(frozen=True)
class Release:
    tag: str
    url: str
    sha256: str
    size: int


def parse_release(data, current=VERSION):
    tag = data["tag_name"]
    if data["draft"] or data["prerelease"]:
        return None
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("GitHub 版本号格式无效")
    if tuple(map(int, tag[1:].split("."))) <= tuple(map(int, current.split("."))):
        return None
    url = f"{RELEASES}/download/{tag}/{EXE}"
    for asset in data["assets"]:
        if asset["name"] != EXE:
            continue
        digest = asset.get("digest") or ""
        if (asset["browser_download_url"] != url or not re.fullmatch("sha256:[0-9a-f]{64}", digest)
                or not 0 < asset["size"] <= 256 * 1024**2):
            raise ValueError("发布文件地址、大小或 SHA-256 无效")
        return Release(tag, url, digest[7:], asset["size"])
    raise ValueError("该版本缺少 Windows 客户端")


def _open(request, timeout):
    try:
        return urlopen(request, timeout=timeout)
    except URLError:
        if sys.platform != "win32":
            raise
    # WinHTTP uses the Windows certificate-chain engine and system proxy.
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        url = request if isinstance(request, str) else request.full_url
        http = win32com.client.Dispatch("WinHttp.WinHttpRequest.5.1")
        http.SetTimeouts(10000, 10000, 10000, timeout * 1000)
        http.Open("GET", url, False)
        http.SetRequestHeader("User-Agent", "Hydrogen-Workbench/" + VERSION)
        http.Send()
        if http.Status != 200:
            raise OSError(f"GitHub HTTP {http.Status}")
        response = BytesIO(bytes(http.ResponseBody))
        response.geturl = lambda: url
        return response
    finally:
        pythoncom.CoUninitialize()


def check(current=VERSION):
    req = Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                  headers={"User-Agent": "Hydrogen-Workbench/" + VERSION, "Cache-Control": "no-cache"})
    with _open(req, timeout=15) as response:
        return parse_release(json.load(response), current)


def download(release, folder):
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".update", delete=False) as stream:
        path = Path(stream.name)
    try:
        digest = hashlib.sha256()
        with _open(release.url, timeout=45) as response, path.open("wb") as stream:
            if not response.geturl().startswith("https://"):
                raise ValueError("下载连接不安全")
            while chunk := response.read(1024 * 256):
                if stream.tell() + len(chunk) > release.size:
                    raise ValueError("下载文件超过预期大小")
                digest.update(chunk)
                stream.write(chunk)
            if stream.tell() != release.size or digest.hexdigest() != release.sha256:
                raise ValueError("更新文件校验失败")
        return path
    except Exception:
        path.unlink(missing_ok=True)
        raise


# A separate process must outlive both PyInstaller processes. Paths are passed
# as environment data, never interpolated into PowerShell source.
_SWAP = r"""
$ErrorActionPreference='Stop'
try {
    Wait-Process -Id ([int]$env:HDW_PID) -Timeout 40 -ErrorAction SilentlyContinue
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($env:HDW_NEW)
    try { $digest = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
    finally { $stream.Dispose(); $sha.Dispose() }
    if ($digest -ne $env:HDW_HASH) {throw 'SHA256 mismatch'}
    for ($i=0; $i -lt 60; $i++) {
        try {
            [IO.File]::Replace($env:HDW_NEW,$env:HDW_APP,$env:HDW_BACKUP)
            break
        } catch [IO.IOException] {
            if ($i -eq 59) {throw}
            Start-Sleep -Milliseconds 500
        }
    }
    Start-Process -FilePath $env:HDW_APP
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [Windows.Forms.MessageBox]::Show($_.Exception.Message, 'Hydrogen update failed')
    exit 1
}
"""


def install(path, release):
    app = Path(sys.executable)
    env = dict(os.environ, HDW_APP=str(app), HDW_NEW=str(path), HDW_HASH=release.sha256,
               HDW_PID=str(os.getpid()), HDW_BACKUP=str(app.with_suffix(".exe.bak")),
               PYINSTALLER_RESET_ENVIRONMENT="1")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.Popen([str(powershell), "-NoProfile", "-NonInteractive", "-Command", _SWAP],
                            env=env, creationflags=subprocess.CREATE_NO_WINDOW)
