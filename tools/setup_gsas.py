"""Opt-in external GSAS-II scripting environment. Requires Python and Git."""
from pathlib import Path
import os
import subprocess
import venv
import argparse
import shutil


def install(base):
    if not shutil.which("git"):
        raise SystemExit("Install Git for Windows first: https://git-scm.com/download/win")
    base = base.expanduser().resolve()
    if base.exists():
        raise SystemExit(f"Directory exists: {base}. Choose a NEW folder with --dest.")
    base.mkdir(exist_ok=False)
    venv.create(base / "env", with_pip=True)
    python = base / "env" / ("Scripts/python.exe" if os.name=="nt" else "bin/python")
    gsas = base / "GSAS-II"
    subprocess.run([python,"-m","pip","install","numpy>=2.2,<2.3","scipy","matplotlib","PyCifRW",
                    "pyyaml","GitPython","requests","pybaselines","xmltodict"],check=True)
    subprocess.run(["git","clone","--depth","1","https://github.com/AdvancedPhotonSource/GSAS-II.git",gsas],check=True)
    subprocess.run([python,"-c",
                    "import sys; from GSASII import GSASIIpath as g; url=g.getGitBinaryLoc(); "
                    "url or sys.exit('No compatible GSAS-II binaries'); "
                    "g.InstallGitBinary(url, 'GSASII')"],cwd=gsas,check=True)
    subprocess.run([python,"-c","import CifFile, yaml; from GSASII import GSASIIscriptable as g; "
                    "from GSASII import pyspg, pypowder; print('GSAS-II scripting OK', g.G2Project)"],cwd=gsas,check=True)
    print("Python:",python,"\nGSASII_PATH:",gsas)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest",type=Path,default=Path.home()/".hdw-gsas")
    install(parser.parse_args().dest)
