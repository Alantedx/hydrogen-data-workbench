"""File-based worker protocol; GSAS logs never mix with JSON."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from .gsas import BackendUnavailable
from ..resources import temporary


def default_python():
    managed = Path.home() / ".hdw-gsas" / "env" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if managed.is_file():
        return str(managed)
    if not getattr(sys, "frozen", False):
        return sys.executable
    commands = ("python", "python3") if sys.platform == "win32" else ("python3", "python")
    for command in commands:
        path = shutil.which(command)
        if path and not (sys.platform == "win32" and Path(path).parent.name.lower() == "windowsapps"):
            return path
    return None


def run(request, python="", configured="", timeout=3600):
    interpreter = python or default_python()
    if not interpreter or not Path(interpreter).is_file():
        raise BackendUnavailable("请在全局配置中选择 GSAS-II 环境的 Python 解释器。")
    with temporary() as tmp:
        work = Path(tmp)
        job = work / "request.json"
        job.write_text(json.dumps(dict(request, configured=configured),default=str),encoding="utf8")
        root = Path(__file__).resolve().parents[2]
        env = {**os.environ,"PYTHONUTF8":"1","TMP":tmp,"TEMP":tmp,"TMPDIR":tmp}
        for k in ("PYTHONHOME","PYTHONPATH"):
            env.pop(k,None)
        cmd = [interpreter,"-B","-c",
               "import sys; sys.path.insert(0,sys.argv[1]); from hdw_science.xrd.backend_runner import main; main()",
               str(root)]
        try:
            proc = subprocess.run(cmd,cwd=work,env=env,capture_output=True,timeout=timeout,
                                  creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise BackendUnavailable(f"GSAS-II 子进程未能启动或超时：{exc}") from exc
        response = work / "response.json"
        if proc.returncode or not response.is_file():
            raise BackendUnavailable("GSAS-II 后端异常退出，请核对 Python 与依赖。\n" +
                                     proc.stderr.decode("utf8","replace")[-700:])
        reply = json.loads(response.read_text(encoding="utf8"))
        if reply.get("missing"):
            raise BackendUnavailable(reply["missing"])
        if reply.get("error"):
            raise RuntimeError(reply["error"])
        return reply["result"]


def main():
    from . import gsas
    request = json.loads(Path("request.json").read_text(encoding="utf8"))
    try:
        g = gsas.load(configured=request.pop("configured"))
        for name in ("pyspg", "pypowder"):
            if name not in sys.modules and "GSASII." + name not in sys.modules:
                raise BackendUnavailable(f"GSAS-II 缺少计算组件：{name}")
        import CifFile
        import yaml
        if request["action"] == "probe":
            result = g.__file__
        else:
            from .tasks import execute
            result = execute(request)
        reply = {"result":result}
    except (BackendUnavailable,ImportError) as exc:
        reply = {"missing":str(exc)}
    except Exception as exc:
        reply = {"error":f"{type(exc).__name__}: {exc}"}
    Path("response.json").write_text(json.dumps(reply,default=str),encoding="utf8")
